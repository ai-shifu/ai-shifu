"""Authenticated transcription for lesson answers and follow-up drafts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flask import request
from flaskr.api.dictation import get_dictation_model
from flaskr.common.http import make_common_response, sensitive_body
from flaskr.common.shifu_context import with_shifu_context
from flaskr.dao import release_session_classified
from flaskr.i18n import get_current_language, get_i18n_list
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.learn.agent.lesson_entry import require_requested_lesson_access
from flaskr.service.learn.agent.lesson_source import resolve_lesson_source
from flaskr.service.learn.agent.rewind import RewindUnavailableError, pending_answer
from flaskr.service.learn.agent.session_store import (
    StoredSessionUnusable,
    load_agent_session,
)
from flaskr.service.learn.const import CONTEXT_INTERACTION_LESSON_FEEDBACK_SCORE
from flaskr.service.learn.dictation import (
    MAX_MULTIPART_BYTES,
    transcribe_recording,
)
from flaskr.service.learn.elements.history import (
    is_pending_lesson_answer,
    is_teaching_dictation_anchor,
)
from flaskr.service.learn.learn_dtos import ElementType
from flaskr.service.learn.lesson_request import (
    lesson_ask_info,
    load_lesson_anchor,
    request_user_bid,
    require_allowed_origin,
)
from flaskr.service.learn.preview_permissions import require_shifu_preview_permission
from flaskr.service.metering.api import UsageContext
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
)
from flaskr.service.order.consts import LEARN_STATUS_COMPLETED, LEARN_STATUS_IN_PROGRESS
from flaskr.service.shifu.consts import ASK_MODE_DISABLE
from markdownflow import InteractionParser

if TYPE_CHECKING:
    from flask import Flask, Response
    from flaskr.service.learn.models import LearnGeneratedElement


def _require_answer_input(
    app: Flask, anchor: LearnGeneratedElement, element_bid: str
) -> None:
    if anchor.element_type != ElementType.INTERACTION.value or not anchor.is_final:
        raise_param_error("anchor_element_bid")
    control = InteractionParser().parse(anchor.content_text or "")
    if (
        "question" not in control
        or control.get("variable") == CONTEXT_INTERACTION_LESSON_FEEDBACK_SCORE
        or any(
            option["value"].strip().startswith("_sys_")
            for option in control.get("buttons", [])
        )
    ):
        raise_param_error("anchor_element_bid")

    if is_pending_lesson_answer(anchor):
        return

    # A partial answer creates a new block without reissuing the other controls.
    # Validate the original ID against the same session used for submission.
    try:
        target = pending_answer(
            user_bid=anchor.user_bid,
            shifu_bid=anchor.shifu_bid,
            outline_bid=anchor.outline_item_bid,
            progress_record_bid=anchor.progress_record_bid,
            element_bid=element_bid,
        )
        target.validate(
            load_agent_session(app, anchor.user_bid, anchor.outline_item_bid)
        )
    except (RewindUnavailableError, StoredSessionUnusable):
        raise_param_error("anchor_element_bid")


def register_dictation_routes(app: Flask, path_prefix: str = "/api/learn") -> None:
    """Register the shared lesson transcription endpoint."""

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/follow-up/<outline_bid>/transcription",
        methods=["POST"],
    )
    @sensitive_body(max_bytes=MAX_MULTIPART_BYTES)
    @with_shifu_context()
    def transcribe_lesson_input(shifu_bid: str, outline_bid: str) -> Response:
        """Check the active input and transcribe using current course settings."""
        user_bid = request_user_bid()
        if not user_bid:
            raise_error("server.user.userNotLogin")
        # Callback URL discovery can fall back to the request's Origin header.
        require_allowed_origin(app, allow_oauth_origins=False)
        if request.mimetype != "multipart/form-data":
            raise_param_error("file")
        input_kind = request.form.get("input_kind", "follow_up")
        if input_kind not in {"follow_up", "interaction"}:
            raise_param_error("input_kind")
        preview = request.form.get("preview_mode", "false")
        element = request.form.get("anchor_element_bid", "").strip()
        if preview not in {"true", "false"} or not element or len(element) > 64:
            raise_param_error("anchor_element_bid")
        files = request.files.getlist("file")
        if len(files) != 1 or len(request.files) != 1:
            raise_param_error("file")

        scope = {
            "shifu_bid": shifu_bid,
            "outline_bid": outline_bid,
            "user_bid": user_bid,
        }
        preview_mode = preview == "true"
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        require_requested_lesson_access(app, **scope, preview_mode=preview_mode)
        # Input eligibility follows the teaching attempt, even after republication.
        source = resolve_lesson_source(app, **scope, preview_mode=preview_mode)
        progress_statuses = (LEARN_STATUS_IN_PROGRESS,)
        if input_kind == "follow_up":
            progress_statuses += (LEARN_STATUS_COMPLETED,)
        anchor = load_lesson_anchor(
            **scope, anchor_element_bid=element, progress_statuses=progress_statuses
        )
        if (
            anchor.progress_record_bid != source.progress_record_bid
            or not is_teaching_dictation_anchor(anchor)
        ):
            raise_param_error("anchor_element_bid")
        if input_kind == "interaction":
            _require_answer_input(app, anchor, element)
        elif (
            lesson_ask_info(
                app,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                progress_record_bid=anchor.progress_record_bid,
                preview_mode=preview_mode,
                source=source,
            ).ask_mode
            == ASK_MODE_DISABLE
        ):
            raise_param_error("follow_up")

        model = get_dictation_model(app)
        if model is None:
            raise_error("server.learn.dictationUnavailable")

        context = UsageContext(
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_item_bid=outline_bid,
            progress_record_bid=anchor.progress_record_bid,
            usage_scene=(
                BILL_USAGE_SCENE_PREVIEW
                if preview_mode or source.source.preview_mode
                else BILL_USAGE_SCENE_PROD
            ),
        )
        # An unknown client locale is not worth a rejected recording.
        locale = get_current_language()
        language = locale.partition("-")[0] if locale in get_i18n_list() else None
        # Only scalar context and the resolved model are needed while ASR runs.
        release_session_classified(source="lesson dictation")
        return make_common_response(
            {
                "text": transcribe_recording(
                    app, context, files[0], model, language=language
                )
            }
        )

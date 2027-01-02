"""Authenticated transcription for lesson answers and follow-up drafts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flask import request
from flaskr.api.dictation import get_dictation_model
from flaskr.common.http import make_common_response, sensitive_body
from flaskr.common.shifu_context import with_shifu_context
from flaskr.dao import db, invalidate_session
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.learn.dictation import (
    MAX_MULTIPART_BYTES,
    transcribe_recording,
)
from flaskr.service.learn.lesson_request import (
    request_user_bid,
    require_allowed_origin,
    require_course_access,
)

if TYPE_CHECKING:
    from flask import Flask, Response


def register_dictation_routes(app: Flask, path_prefix: str = "/api/learn") -> None:
    """Register the shared lesson transcription endpoint."""

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/follow-up/<outline_bid>/transcription",
        methods=["POST"],
    )
    @sensitive_body(max_bytes=MAX_MULTIPART_BYTES)
    @with_shifu_context()
    def transcribe_lesson_input(shifu_bid: str, outline_bid: str) -> Response:
        """Authorize lesson access and return text for an editable draft."""
        user_bid = request_user_bid()
        if not user_bid:
            raise_error("server.user.userNotLogin")
        # Callback URL discovery can fall back to the request's Origin header.
        require_allowed_origin(app, allow_oauth_origins=False)
        if request.mimetype != "multipart/form-data":
            raise_param_error("file")
        preview = request.form.get("preview_mode", "false")
        if preview not in {"true", "false"}:
            raise_param_error("preview_mode")
        files = request.files.getlist("file")
        if len(files) != 1 or len(request.files) != 1:
            raise_param_error("file")

        require_course_access(
            app,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            user_bid=user_bid,
            preview_mode=preview == "true",
        )
        model = get_dictation_model(app)
        if model is None:
            raise_error("server.learn.dictationUnavailable")

        # A failed release must stop the request before provider I/O.
        try:
            db.session.remove()
        except Exception:
            invalidate_session(source="lesson dictation")
            app.logger.warning("Could not release database session before dictation")
            raise_error("server.common.operationFailed")
        return make_common_response(
            {"text": transcribe_recording(app, files[0], model)}
        )

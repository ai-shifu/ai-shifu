"""Expose HTTP routes for learning sessions."""

import contextlib
import json
import re
import sys
from collections.abc import Iterator

from flask import Flask, Response, request, stream_with_context
from flaskr.api.llm.learner_images import MAX_IMAGE_BYTES
from flaskr.common.http import sensitive_body
from flaskr.common.shifu_context import get_shifu_context_snapshot, with_shifu_context
from flaskr.dao import (
    db,
    invalidate_session,
    is_abnormal_stream_termination,
    is_protocol_interrupt_error,
)
from flaskr.i18n import _, get_current_language
from flaskr.route.common import bypass_token_validation, make_common_response
from flaskr.service.billing.admission import admit_creator_usage
from flaskr.service.billing.api import admit_creator_preview_usage
from flaskr.service.common import raise_error
from flaskr.service.common.models import ERROR_CODE, AppError, raise_param_error
from flaskr.service.learn.elements.run_adapter import get_listen_element_record
from flaskr.service.learn.host.run import get_run_status, run_script
from flaskr.service.learn.learn_dtos import (
    PlaygroundPreviewRequest,
    RunElementSSEMessageDTO,
)
from flaskr.service.learn.learn_funcs import (
    get_generated_content,
    get_outline_item_tree,
    get_shifu_info,
    handle_reaction,
    reset_learn_record,
    stream_generated_block_audio,
    stream_preview_tts_audio,
)
from flaskr.service.learn.lesson_feedback import (
    list_lesson_feedbacks,
    submit_lesson_feedback,
)
from flaskr.service.learn.lesson_reset_limit import get_lesson_reset_status
from flaskr.service.learn.preview_language import resolve_preview_language
from flaskr.service.learn.preview_permissions import (
    require_shifu_preview_permission,
    resolve_preview_request_user,
)
from flaskr.service.learn.request_stream import RequestCompletion
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
)
from flaskr.service.shifu.demo_courses import is_builtin_demo_shifu
from flaskr.service.shifu.models import DraftOutlineItem, PublishedOutlineItem
from flaskr.service.shifu.utils import get_shifu_creator_bid
from flaskr.util import generate_id
from pydantic import ValidationError
from sqlalchemy import select


def _to_sse_data_line(message: object) -> str:
    payload = message.__json__() if hasattr(message, "__json__") else message
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def _is_generator_close_error(exc: RuntimeError) -> bool:
    return str(exc) == "generator ignored GeneratorExit"


def _release_db_session(app: Flask, *, source: str) -> None:
    # sys.exc_info in finally blocks sees propagating BaseExceptions like
    # SystemExit raised during IO deep inside the generator frame; discard
    # the connection before removal on stream-interrupting exits. Uses this
    # module's ``db`` so tests that monkeypatch routes.db keep working.
    exc = sys.exc_info()[1]
    if exc is not None and is_abnormal_stream_termination(exc):
        invalidate_session(source=source, session=db.session)
    try:
        db.session.remove()
    except Exception:
        app.logger.warning("%s db session cleanup failed", source, exc_info=True)


def _stream_sse_response(
    app: Flask,
    *,
    message_iter_factory: object,
    close_log: str,
    error_log: str,
    error_event_factory: object = None,
    terminal_event_factory: object = None,
) -> Response:
    def event_stream() -> Iterator[str]:
        completion = RequestCompletion()
        source = None

        def emit_message(message: object) -> Iterator[str]:
            chunk = _to_sse_data_line(message)
            completion.record_serialized(message)
            try:
                yield chunk
            except BaseException:
                completion.cancel()
                raise

        try:
            try:
                source = message_iter_factory()
                for message in source:
                    yield from emit_message(message)
                    if completion.terminal_sent:
                        break
            except AppError as exc:
                if completion.cancelled:
                    raise
                app.logger.warning("%s: %s (code: %s)", error_log, exc, exc.code)
                if error_event_factory is None:
                    raise
                yield from emit_message(error_event_factory(exc))
            except Exception as exc:
                if completion.cancelled:
                    raise
                app.logger.exception(error_log)
                if is_protocol_interrupt_error(exc):
                    invalidate_session(source="learn stream_sse_response desync")
                if error_event_factory is None:
                    raise
                yield from emit_message(error_event_factory(exc))
            if completion.needs_terminal and terminal_event_factory is not None:
                yield from emit_message(terminal_event_factory())
        except GeneratorExit:
            completion.cancel()
            app.logger.info(close_log)
            # The close may have interrupted a DB exchange mid-stream:
            # discard the connection so the finally's remove does not send a
            # ROLLBACK on a possibly desynced stream.
            invalidate_session(source="learn stream_sse_response close")
            raise
        except (ConnectionError, OSError):
            if not completion.cancelled:
                raise
            completion.cancel()
            app.logger.info(close_log)
            invalidate_session(source="learn stream_sse_response close")
        finally:
            try:
                close = getattr(source, "close", None)
                if close is not None:
                    with contextlib.suppress(Exception):
                        close()
            finally:
                _release_db_session(app, source="learn stream_sse_response")

    _release_db_session(app, source="learn stream_sse_response")
    return Response(
        stream_with_context(event_stream()),
        headers={"Cache-Control": "no-cache"},
        mimetype="text/event-stream",
    )


def _stream_passthrough_response(
    app: Flask,
    *,
    message_iter_factory: object,
    close_log: str,
    error_log: str,
) -> Response:
    def event_stream() -> Iterator[str]:
        try:
            yield from message_iter_factory()
        except GeneratorExit:
            app.logger.info(close_log)
            invalidate_session(source="learn stream_passthrough_response close")
            raise
        except RuntimeError as exc:
            if _is_generator_close_error(exc):
                # RuntimeError("generator ignored GeneratorExit") is the close
                # in disguise: same interrupted-exchange risk as GeneratorExit.
                app.logger.info(close_log)
                invalidate_session(source="learn stream_passthrough_response close")
                return
            app.logger.exception(error_log)
            raise
        except Exception as exc:
            app.logger.exception(error_log)
            if is_protocol_interrupt_error(exc):
                invalidate_session(source="learn stream_passthrough_response desync")
            raise
        finally:
            _release_db_session(app, source="learn stream_passthrough_response")

    _release_db_session(app, source="learn stream_passthrough_response")
    return Response(
        stream_with_context(event_stream()),
        headers={"Cache-Control": "no-cache"},
        mimetype="text/event-stream",
    )


def _normalize_learning_mode(value: object, *, listen: bool = False) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"read", "listen", "classroom"}:
        return normalized
    return "listen" if listen else "read"


def register_learn_routes(app: Flask, path_prefix: str = "/api/learn") -> Flask:
    """Register learn routes."""
    app.logger.info("register learn routes %s", path_prefix)
    from flaskr.service.learn.live_ask_routes import (
        register_live_ask_routes,
    )

    register_live_ask_routes(app, path_prefix)

    @app.route(path_prefix + "/images", methods=["POST"])
    @sensitive_body(max_bytes=MAX_IMAGE_BYTES + 64 * 1024)
    def upload_image() -> Response:
        """Upload a verified image using the existing learner authentication gate."""
        from flaskr.service.learn.image_upload import (
            reserve_learner_image_upload,
            upload_learner_image,
        )

        reserve_learner_image_upload(app, request.user.user_id)
        return make_common_response(
            upload_learner_image(app, request.files.get("file"))
        )

    def _require_shifu_owner(shifu_bid: str) -> str:
        """Ensure current user is the owner of the specified shifu."""
        user_bid = request.user.user_id
        if not getattr(request.user, "is_creator", False):
            raise_error("server.shifu.noPermission")
        context_snapshot = get_shifu_context_snapshot()
        creator_bid = (context_snapshot or {}).get("shifu_creator_bid") or ""
        if not creator_bid:
            creator_bid = get_shifu_creator_bid(app, shifu_bid) or ""
        if not creator_bid:
            raise_error("server.shifu.shifuNotFound")
        if creator_bid != user_bid:
            raise_error("server.shifu.noPermission")
        return user_bid

    def _ensure_outline_belongs_to_shifu(
        shifu_bid: str,
        outline_bid: str,
        *,
        preview_mode: bool | None = None,
    ) -> None:
        """Validate that the requested lesson version belongs to the course."""
        models = (
            (DraftOutlineItem, PublishedOutlineItem)
            if preview_mode is None
            else (DraftOutlineItem if preview_mode else PublishedOutlineItem,)
        )
        for model in models:
            found = db.session.execute(
                select(model.id).where(
                    model.shifu_bid == shifu_bid,
                    model.outline_item_bid == outline_bid,
                    model.deleted == 0,
                )
            ).first()
            if found:
                return
        raise_error("server.shifu.lessonNotFoundInCourse")

    def _admit_creator_usage_for_shifu(shifu_bid: str, usage_scene: int) -> None:
        if is_builtin_demo_shifu(app, shifu_bid):
            return
        if usage_scene == BILL_USAGE_SCENE_PREVIEW:
            admit_creator_preview_usage(app, shifu_bid=shifu_bid)
            return
        admit_creator_usage(
            app,
            shifu_bid=shifu_bid,
            usage_scene=usage_scene,
        )

    @app.route(path_prefix + "/shifu/<shifu_bid>", methods=["GET"])
    @bypass_token_validation
    @with_shifu_context()
    def get_shifu_api(shifu_bid: str) -> Response:
        """Get shifu.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - in: query
              name: preview_mode
              type: string
              required: false
        responses:
            200:
                description: get shifu success
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                    description: code
                                message:
                                    type: string
                                    description: message
                                data:
                                    type: object
                                    $ref: "#/components/schemas/LearnShifuInfoDTO"
        """
        preview_mode = request.args.get("preview_mode", "False")
        app.logger.info(
            "get shifu, shifu_bid: %s, preview_mode: %s", shifu_bid, preview_mode
        )
        preview_mode = preview_mode.lower() == "true"
        viewer_user_bid = ""
        if preview_mode:
            user = resolve_preview_request_user(app)
            require_shifu_preview_permission(app, user.user_id, shifu_bid)
            viewer_user_bid = user.user_id
        return make_common_response(
            get_shifu_info(
                app,
                shifu_bid,
                preview_mode,
                viewer_user_bid=viewer_user_bid,
            )
        )

    @app.route(path_prefix + "/shifu/<shifu_bid>/outline-item-tree", methods=["GET"])
    @with_shifu_context()
    def get_outline_item_tree_api(shifu_bid: str) -> Response:
        """Get outline item tree.

        ---
        tags:
            - learn
        parameters:
            - in: query
              name: preview_mode
              type: string
              required: false
        responses:
            200:
                description: get outline item tree success
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                    description: code
                                message:
                                    type: string
                                    description: message
                                data:
                                    type: array
                                    items:
                                        $ref: "#/components/schemas/LearnOutlineItemInfoDTO"
        """
        preview_mode = request.args.get("preview_mode", "False")
        app.logger.info(
            "get outline item tree, shifu_bid: %s, preview_mode: %s",
            shifu_bid,
            preview_mode,
        )
        preview_mode = preview_mode.lower() == "true"
        user_bid = request.user.user_id
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        return make_common_response(
            get_outline_item_tree(app, shifu_bid, user_bid, preview_mode)
        )

    @app.route(path_prefix + "/shifu/<shifu_bid>/run/<outline_bid>", methods=["PUT"])
    @with_shifu_context()
    def run_outline_item_api(shifu_bid: str, outline_bid: str) -> Response:
        """Run the MarkdownFlow of the outline.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: outline_bid
              type: string
              required: true
            - in: body
              name: body
              required: true
              schema:
                type: object
                properties:
                    input:
                        type: object
                        required: true
                    input_type:
                        type: string
                        required: false
                    language:
                        type: string
                        required: false
                        description: Current learner interface language for this generation
                    listen:
                        type: boolean
                        required: false
                        description: Whether to enable segmented listen-mode TTS during learning (default: false)
                    answer_element_bid:
                        type: string
                        required: false
                        description: Original interaction element for a pending answer. Cannot be combined with Ask or reload.
                    reload_generated_block_bid:
                        type: string
                        required: false
            - in: query
              name: preview_mode
              type: string
              required: false
        responses:
            200:
                description: run the MarkdownFlow of the outline success
                content:
                    text/event-stream:
                        schema:
                            $ref: "#/components/schemas/RunElementSSEMessageDTO"
        """
        user_bid = request.user.user_id
        payload = request.get_json() or {}
        user_input = payload.get("input", None)
        from flaskr.service.learn.image_upload import validate_learner_images

        validate_learner_images(user_input)
        input_type = payload.get("input_type", None)
        reload_generated_block_bid = payload.get("reload_generated_block_bid", None)
        reload_element_bid = payload.get("reload_element_bid", None)
        answer_element_bid = payload.get("answer_element_bid")
        if "answer_element_bid" in payload and (
            not isinstance(answer_element_bid, str)
            or not answer_element_bid.strip()
            or len(answer_element_bid) > 64
            or input_type not in (None, "normal")
            or reload_element_bid
            or reload_generated_block_bid
        ):
            raise_param_error("answer_element_bid")
        listen_raw = payload.get("listen", False)
        if isinstance(listen_raw, str):
            listen = listen_raw.strip().lower() == "true"
        elif listen_raw is None:
            listen = False
        else:
            listen = bool(listen_raw)
        learning_mode = _normalize_learning_mode(
            payload.get("learning_mode"),
            listen=listen,
        )
        preview_mode = request.args.get("preview_mode", "False")
        app.logger.info(
            "run outline item, shifu_bid: %s, outline_bid: %s, preview_mode: %s, listen: %s",
            shifu_bid,
            outline_bid,
            preview_mode,
            listen,
        )
        preview_mode = preview_mode.lower() == "true"
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        _ensure_outline_belongs_to_shifu(
            shifu_bid,
            outline_bid,
            preview_mode=preview_mode,
        )
        _admit_creator_usage_for_shifu(
            shifu_bid,
            BILL_USAGE_SCENE_PREVIEW if preview_mode else BILL_USAGE_SCENE_PROD,
        )
        shifu_context_snapshot = get_shifu_context_snapshot()
        # Capture the request language now: the streaming generator below runs
        # after request teardown on Flask >= 3.1, when the request-scoped
        # language has already been cleared (same reason the shifu context is
        # snapshotted above).
        request_language = get_current_language()
        return _stream_passthrough_response(
            app,
            message_iter_factory=lambda: run_script(
                app=app,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                user_bid=user_bid,
                user_input=user_input,
                input_type=input_type,
                reload_generated_block_bid=reload_generated_block_bid,
                reload_element_bid=reload_element_bid,
                answer_element_bid=answer_element_bid,
                listen=listen,
                learning_mode=learning_mode,
                preview_mode=preview_mode,
                shifu_context_snapshot=shifu_context_snapshot,
                language=request_language,
            ),
            close_log="client closed learn runtime stream early",
            error_log="run outline item failed",
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/preview/<outline_bid>",
        methods=["POST"],
    )
    @with_shifu_context()
    def preview_outline_block_api(shifu_bid: str, outline_bid: str) -> Response:
        """Preview a specific outline block.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: outline_bid
              type: string
              required: true
        requestBody:
            required: true
            content:
                application/json:
                    schema:
                        type: object
                        required:
                            - block_index
                            - debug_session_id
                        properties:
                            content:
                                type: string
                                description: Markdown-Flow document content
                            block_index:
                                type: integer
                                description: block index to preview
                            variables:
                                type: object
                                description: variables
                            user_input:
                                type: object
                                description: user input map
                            debug_session_id:
                                type: string
                                description: editor debug session identifier
                            reload_generated_block_bid:
                                type: string
                                description: debug turn to regenerate from
                            reload_element_bid:
                                type: string
                                description: exact interaction to revise using user_input
                            request_generation:
                                type: integer
                                description: increasing client request generation within this Debug session
        responses:
            200:
                description: stream preview block success
                content:
                    text/event-stream:
                        schema:
                            type: string
                            example: 'data: {"type":"element","event_type":"element","content":{"element_type":"text","content":"..."}}'
        """
        payload = request.get_json(silent=True) or {}
        preview_payload = {
            "content": payload.get("content"),
            "block_index": payload.get("block_index"),
            "variables": payload.get("variables"),
            "user_input": payload.get("user_input"),
            "reload_generated_block_bid": payload.get("reload_generated_block_bid"),
            "reload_element_bid": payload.get("reload_element_bid"),
            "request_generation": payload.get("request_generation"),
        }
        try:
            preview_request = PlaygroundPreviewRequest(**preview_payload)
        except ValidationError as exc:
            raise_param_error(str(exc))

        from flaskr.service.learn.image_upload import validate_learner_images

        validate_learner_images(preview_request.user_input)

        user_bid = request.user.user_id
        app.logger.info(
            "preview outline block, shifu_bid: %s, outline_bid: %s, user_bid: %s, block_index: %s",
            shifu_bid,
            outline_bid,
            user_bid,
            preview_request.block_index,
        )
        require_shifu_preview_permission(app, user_bid, shifu_bid)
        _admit_creator_usage_for_shifu(
            shifu_bid,
            BILL_USAGE_SCENE_PREVIEW,
        )

        # Every editor bundle sends one; a request without it comes from a bundle
        # old enough to expect the retired 1.0 block preview.
        debug_run_bid = payload.get("debug_session_id")
        if not (
            isinstance(debug_run_bid, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", debug_run_bid)
        ):
            raise_param_error("Invalid debug session identifier")

        # Capture the request fallback before streaming clears request-local i18n.
        # Course variables remain independent from the teaching-language setting.
        variables = dict(preview_request.variables or {})
        preview_language = resolve_preview_language(variables)
        preview_request.variables = {
            **variables,
            "sys_user_language": preview_language,
        }
        # Nested streaming contexts may clear the request's translation language.
        debug_unavailable_message = _("server.learn.debugServiceUnavailable")
        debug_unavailable_code = ERROR_CODE["server.learn.debugServiceUnavailable"]
        from flaskr.service.learn.agent.debug_session import stream_debug_preview

        def message_iter_factory() -> Iterator[RunElementSSEMessageDTO]:
            return stream_debug_preview(
                app,
                preview_request=preview_request,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                user_bid=user_bid,
                run_bid=debug_run_bid,
            )

        return _stream_sse_response(
            app,
            message_iter_factory=message_iter_factory,
            close_log="client closed preview stream early",
            error_log="preview outline block failed",
            error_event_factory=lambda exc: RunElementSSEMessageDTO(
                type="error",
                event_type="error",
                code=exc.code if isinstance(exc, AppError) else None,
                generated_block_bid=generate_id(app),
                is_terminal=False,
                content=(
                    debug_unavailable_message
                    if isinstance(exc, AppError) and exc.code == debug_unavailable_code
                    else str(exc)
                ),
            ),
            terminal_event_factory=lambda: RunElementSSEMessageDTO(
                type="done",
                event_type="done",
                generated_block_bid=None,
                is_terminal=True,
                content="",
            ),
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/run/<outline_bid>",
        methods=["GET"],
    )
    @with_shifu_context()
    def get_run_status_api(shifu_bid: str, outline_bid: str) -> Response:
        """Get run status.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: outline_bid
              type: string
              required: true
        responses:
            200:
                description: get run status success
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                    description: code
                                message:
                                    type: string
                                    description: message
                                data:
                                    type: object
                                    $ref: "#/components/schemas/RunStatusDTO"
        """
        user_bid = request.user.user_id
        return make_common_response(
            get_run_status(app, shifu_bid, outline_bid, user_bid)
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/records/<outline_bid>", methods=["GET"]
    )
    @with_shifu_context()
    def get_record_api(shifu_bid: str, outline_bid: str) -> Response:
        """Get learn records of the outline.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: outline_bid
              type: string
              required: true
            - name: preview_mode
              type: boolean
              required: false
            - name: include_non_navigable
              type: boolean
              required: false
              description: include persisted non-navigable events replay
        responses:
            200:
                description: get learn records of the outline success
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                    description: code
                                message:
                                    type: string
                                    description: message
                                data:
                                    $ref: "#/components/schemas/LearnElementRecordDTO"
        """
        preview_mode = request.args.get("preview_mode", "False")
        include_non_navigable = request.args.get("include_non_navigable", "False")
        app.logger.info(
            "get learn element record, shifu_bid: %s, outline_bid: %s, preview_mode: %s",
            shifu_bid,
            outline_bid,
            preview_mode,
        )
        preview_mode = preview_mode.lower() == "true"
        include_non_navigable = include_non_navigable.lower() == "true"
        user_bid = request.user.user_id
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        return make_common_response(
            get_listen_element_record(
                app,
                shifu_bid,
                outline_bid,
                user_bid,
                preview_mode,
                include_non_navigable=include_non_navigable,
            )
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/records/<outline_bid>", methods=["DELETE"]
    )
    @with_shifu_context()
    def delete_record_api(shifu_bid: str, outline_bid: str) -> Response:
        """Reset the record of the outline.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: outline_bid
              type: string
              required: true
        responses:
            200:
                description: reset the record of the outline success
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                    description: code
                                message:
                                    type: string
                                    description: message
        """
        user_bid = request.user.user_id
        preview_mode = request.args.get("preview_mode", "false").lower() == "true"
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        return make_common_response(
            reset_learn_record(
                app,
                shifu_bid,
                outline_bid,
                user_bid,
                preview_mode=preview_mode,
                reset_request_id=request.headers.get("X-Request-ID"),
            )
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/records/<outline_bid>/reset-status",
        methods=["GET"],
    )
    @with_shifu_context()
    def lesson_reset_status_api(shifu_bid: str, outline_bid: str) -> Response:
        """Return whether the learner may still reset the outline.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: outline_bid
              type: string
              required: true
            - name: preview_mode
              type: boolean
              required: false
        responses:
            200:
                description: reset availability of the outline
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                    description: code
                                message:
                                    type: string
                                    description: message
                                data:
                                    type: object
                                    properties:
                                        can_reset:
                                            type: boolean
        """
        user_bid = request.user.user_id
        preview_mode = request.args.get("preview_mode", "false").lower() == "true"
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        return make_common_response(
            get_lesson_reset_status(
                app,
                shifu_bid,
                outline_bid,
                user_bid,
                preview_mode=preview_mode,
            )
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/lesson-feedback/<outline_bid>",
        methods=["POST"],
    )
    @with_shifu_context()
    def submit_lesson_feedback_api(shifu_bid: str, outline_bid: str) -> Response:
        """Submit lesson feedback.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: outline_bid
              type: string
              required: true
            - in: body
              name: body
              required: true
              schema:
                type: object
                properties:
                    score:
                        type: integer
                        required: true
                    comment:
                        type: string
                        required: false
                    mode:
                        type: string
                        required: false
                        description: read or listen
        responses:
            200:
                description: submit lesson feedback success
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                message:
                                    type: string
                                data:
                                    type: object
        """
        user_bid = request.user.user_id
        _ensure_outline_belongs_to_shifu(shifu_bid, outline_bid)
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            raise_param_error("body")
        return make_common_response(
            submit_lesson_feedback(
                app,
                user_bid=user_bid,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                score=payload.get("score"),
                comment=payload.get("comment"),
                mode=payload.get("mode"),
            )
        )

    @app.route(path_prefix + "/shifu/<shifu_bid>/lesson-feedbacks", methods=["GET"])
    @with_shifu_context()
    def list_lesson_feedbacks_api(shifu_bid: str) -> Response:
        """List lesson feedbacks for a course (teacher/authoring side).

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - in: query
              name: outline_bid
              type: string
              required: false
            - in: query
              name: page_index
              type: integer
              required: false
            - in: query
              name: page_size
              type: integer
              required: false
        """
        _require_shifu_owner(shifu_bid)
        page_index_raw = request.args.get("page_index", "1")
        page_size_raw = request.args.get("page_size", "20")
        try:
            page_index = int(page_index_raw)
        except ValueError:
            raise_param_error("page_index")
        try:
            page_size = int(page_size_raw)
        except ValueError:
            raise_param_error("page_size")
        if page_index < 1:
            raise_param_error("page_index")
        if page_size < 1:
            raise_param_error("page_size")
        return make_common_response(
            list_lesson_feedbacks(
                app,
                shifu_bid=shifu_bid,
                outline_bid=request.args.get("outline_bid"),
                page_index=page_index,
                page_size=page_size,
            )
        )

    @app.route(
        path_prefix
        + "/shifu/<shifu_bid>/generated-contents/<generated_block_bid>/<action>",
        methods=["POST"],
    )
    @with_shifu_context()
    def generate_content_api(
        shifu_bid: str, generated_block_bid: str, action: str
    ) -> Response:
        """Generate the content of the generated block.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: generated_block_bid
              type: string
              required: true
            - name: action
              type: string
              required: true
        responses:
            200:
                description: generate the content of the generated block success
                content:
                    application/json:
                        schema:
                            code:
                                    type: integer
                                    description: code
                            message:
                                    type: string
                                    description: message
        """
        user_bid = request.user.user_id
        app.logger.info(
            "generate content, shifu_bid: %s, generated_block_bid: %s, action: %s",
            shifu_bid,
            generated_block_bid,
            action,
        )
        return make_common_response(
            handle_reaction(app, shifu_bid, user_bid, generated_block_bid, action)
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/generated-contents/<generated_block_bid>",
        methods=["GET"],
    )
    @with_shifu_context()
    def get_generated_content_api(shifu_bid: str, generated_block_bid: str) -> Response:
        """Get the content of the generated block.

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: generated_block_bid
              type: string
              required: true
        responses:
            200:
                description: get the content of the generated block success
                content:
                    application/json:
                        schema:
                            properties:
                                code:
                                    type: integer
                                    description: code
                                message:
                                    type: string
                                    description: message
                                data:
                                    $ref: "#/components/schemas/GeneratedInfoDTO"
        """
        user_bid = request.user.user_id
        preview_mode = request.args.get("preview_mode", "False")
        app.logger.info(
            "get generated content, shifu_bid: %s, generated_block_bid: %s, preview_mode: %s",
            shifu_bid,
            generated_block_bid,
            preview_mode,
        )
        preview_mode = preview_mode.lower() == "true"
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        return make_common_response(
            get_generated_content(
                app, shifu_bid, generated_block_bid, user_bid, preview_mode
            )
        )

    @app.route(
        path_prefix + "/shifu/<shifu_bid>/generated-blocks/<generated_block_bid>/tts",
        methods=["POST"],
    )
    @with_shifu_context()
    def synthesize_generated_block_audio_api(
        shifu_bid: str, generated_block_bid: str
    ) -> Response:
        """Synthesize audio for a generated block (C-end, persisted).

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - name: generated_block_bid
              type: string
              required: true
            - in: query
              name: preview_mode
              type: string
              required: false
            - in: query
              name: listen
              type: string
              required: false
              description: Whether to enable listen-mode segmented TTS (default: false)
        responses:
            200:
                description: stream synthesized audio
                content:
                    text/event-stream:
                        schema:
                            type: string
                            example: 'data: {"type":"element","content":{"event_type":"element","element_bid":"el_demo_patch","is_new":false,"target_element_bid":"el_demo","audio_segments":[{"segment_index":0,"audio_data":"...","duration_ms":123,"is_final":false}]}}'
        """
        user_bid = request.user.user_id
        preview_mode = request.args.get("preview_mode", "False")
        preview_mode = preview_mode.lower() == "true"
        listen = request.args.get("listen", "False")
        listen = listen.lower() == "true"
        if preview_mode:
            require_shifu_preview_permission(app, user_bid, shifu_bid)
        # TTS is gated by billing admission, but it should not consume a second
        # creator runtime slot alongside the active learn stream.
        _admit_creator_usage_for_shifu(
            shifu_bid,
            BILL_USAGE_SCENE_PREVIEW if preview_mode else BILL_USAGE_SCENE_PROD,
        )

        return _stream_sse_response(
            app,
            message_iter_factory=lambda: stream_generated_block_audio(
                app,
                shifu_bid=shifu_bid,
                generated_block_bid=generated_block_bid,
                user_bid=user_bid,
                preview_mode=preview_mode,
                listen=listen,
            ),
            close_log="client closed tts stream early",
            error_log="synthesize generated block audio failed",
            error_event_factory=lambda exc: RunElementSSEMessageDTO(
                type="error",
                event_type="error",
                generated_block_bid=generated_block_bid,
                is_terminal=False,
                content=str(exc),
            ),
        )

    @app.route(path_prefix + "/shifu/<shifu_bid>/tts/preview", methods=["POST"])
    @with_shifu_context()
    def synthesize_preview_tts_audio_api(shifu_bid: str) -> Response:
        """Synthesize audio for an arbitrary text (editor preview, not persisted).

        ---
        tags:
            - learn
        parameters:
            - name: shifu_bid
              type: string
              required: true
            - in: query
              name: preview_mode
              type: string
              required: false
        requestBody:
            required: true
            content:
                application/json:
                    schema:
                        type: object
                        properties:
                            text:
                                type: string
                                description: Text to synthesize
        responses:
            200:
                description: stream preview audio
                content:
                    text/event-stream:
                        schema:
                            type: string
                            example: 'data: {"type":"audio_complete","content":{"audio_url":"...","audio_bid":"...","duration_ms":1234}}'
        """
        user_bid = request.user.user_id
        payload = request.get_json(silent=True) or {}
        text = payload.get("text") or ""
        preview_mode = request.args.get("preview_mode", "False")
        preview_mode = preview_mode.lower() == "true"
        require_shifu_preview_permission(app, user_bid, shifu_bid)
        # Preview TTS reuses the same creator admission gate without claiming an
        # extra runtime slot, so authors can preview audio during an active run.
        _admit_creator_usage_for_shifu(
            shifu_bid,
            BILL_USAGE_SCENE_PREVIEW if preview_mode else BILL_USAGE_SCENE_PROD,
        )

        return _stream_sse_response(
            app,
            message_iter_factory=lambda: stream_preview_tts_audio(
                app,
                shifu_bid=shifu_bid,
                user_bid=user_bid,
                text=text,
                preview_mode=preview_mode,
            ),
            close_log="client closed preview tts stream early",
            error_log="preview tts stream failed",
            error_event_factory=lambda exc: RunElementSSEMessageDTO(
                type="error",
                event_type="error",
                generated_block_bid=None,
                is_terminal=False,
                content=str(exc),
            ),
        )

    return app

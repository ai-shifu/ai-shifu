"""Request checks shared by learner speech endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

from flask import request
from flaskr.common.client_ip import is_trusted_proxy_request
from flaskr.service.common.models import raise_param_error
from flaskr.service.config import get_config
from flaskr.service.learn.models import LearnGeneratedElement, LearnProgressRecord
from flaskr.service.learn.utils_v2 import AskInfo, get_ask_info_v2
from flaskr.service.order.consts import LEARN_STATUS_RESET
from flaskr.service.user.api import is_allowed_oauth_origin
from sqlalchemy import or_

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.service.learn.agent.lesson_source import ResolvedLessonSource


def request_user_bid() -> str:
    """Return the authenticated learner identifier from the request."""
    user = getattr(request, "user", None)
    return str(getattr(user, "user_id", "") or "").strip()


def normalize_origin(value: object) -> str:
    """Normalize a bare HTTP origin for same-origin validation."""
    raw = str(value or "").strip().rstrip("/")
    try:
        parsed = urlsplit(raw)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            return ""
        return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    except ValueError:
        return ""


def _request_transport_origin(*, dictation: bool) -> str:
    if dictation and not is_trusted_proxy_request():
        return normalize_origin(request.host_url)
    forwarded_proto = (
        str(request.headers.get("X-Forwarded-Proto") or request.scheme or "")
        .split(",", 1)[0]
        .strip()
    )
    host = request.host
    if dictation:
        # nginx forwards the validated hostname and public port separately.
        port = request.headers.get("X-Forwarded-Port", "")
        if port and not (
            len(port) <= 5
            and port.isascii()
            and port.isdigit()
            and 0 < int(port) <= 65535
        ):
            return ""
        default_port = "443" if forwarded_proto == "https" else "80"
        has_port = ":" in host and not host.endswith("]")
        if port and port != default_port and not has_port:
            host = f"{host}:{port}"
    return normalize_origin(f"{forwarded_proto}://{host}")


def require_allowed_origin(app: Flask, *, allow_oauth_origins: bool = True) -> str:
    """Require a trusted origin for the requested lesson operation."""
    origin = normalize_origin(request.headers.get("Origin"))
    if not origin:
        raise_param_error("origin")
    if origin == _request_transport_origin(dictation=not allow_oauth_origins):
        return origin
    if allow_oauth_origins and is_allowed_oauth_origin(app, origin):
        return origin
    if not allow_oauth_origins and origin == normalize_origin(
        get_config("HOST_URL", "")
    ):
        return origin
    if str(app.config.get("ENV", "production") or "").lower() == "development":
        parsed = urlsplit(origin)
        if parsed.hostname in {"localhost", "127.0.0.1", "[::1]", "::1"}:
            return origin
    raise_param_error("origin")
    return origin


def load_lesson_anchor(
    *,
    shifu_bid: str,
    outline_bid: str,
    user_bid: str,
    anchor_element_bid: str,
    progress_statuses: tuple[int, ...] = (),
) -> LearnGeneratedElement:
    """Find an active, owned element or patch target in the requested lesson."""
    progress_status = (
        LearnProgressRecord.status.in_(progress_statuses)
        if progress_statuses
        else LearnProgressRecord.status != LEARN_STATUS_RESET
    )
    row = (
        LearnGeneratedElement.query.join(
            LearnProgressRecord,
            LearnProgressRecord.progress_record_bid
            == LearnGeneratedElement.progress_record_bid,
        )
        .filter(
            LearnProgressRecord.user_bid == user_bid,
            LearnProgressRecord.shifu_bid == shifu_bid,
            LearnProgressRecord.outline_item_bid == outline_bid,
            LearnProgressRecord.deleted == 0,
            progress_status,
            LearnGeneratedElement.shifu_bid == shifu_bid,
            LearnGeneratedElement.outline_item_bid == outline_bid,
            LearnGeneratedElement.user_bid == user_bid,
            LearnGeneratedElement.event_type == "element",
            or_(
                LearnGeneratedElement.element_bid == anchor_element_bid,
                LearnGeneratedElement.target_element_bid == anchor_element_bid,
            ),
            LearnGeneratedElement.deleted == 0,
            LearnGeneratedElement.status == 1,
        )
        .order_by(
            LearnGeneratedElement.sequence_number.desc(),
            LearnGeneratedElement.run_event_seq.desc(),
            LearnGeneratedElement.id.desc(),
        )
        .first()
    )
    if row is None or not str(row.progress_record_bid or "").strip():
        raise_param_error("anchor_element_bid")
    return row


def lesson_ask_info(
    app: Flask,
    *,
    shifu_bid: str,
    outline_bid: str,
    progress_record_bid: str,
    preview_mode: bool,
    source: ResolvedLessonSource | None = None,
) -> AskInfo:
    """Resolve Ask permissions from the attempt's retained teaching revision."""
    source_options = (
        {"struct": source.structure, "allow_retired_draft": source.source.preview_mode}
        if source is not None and source.structure is not None
        else {}
    )
    return get_ask_info_v2(
        app,
        shifu_bid,
        outline_bid,
        progress_record_bid,
        source.source.preview_mode if source is not None else preview_mode,
        **source_options,
    )

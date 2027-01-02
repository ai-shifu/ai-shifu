"""Request checks shared by learner speech endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

from flask import request
from flaskr.common.client_ip import is_trusted_proxy_request
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.config import get_config
from flaskr.service.learn.exceptions import PaidError
from flaskr.service.learn.lesson_access import require_requested_lesson_access
from flaskr.service.learn.preview_permissions import require_shifu_preview_permission
from flaskr.service.user.api import is_allowed_oauth_origin

if TYPE_CHECKING:
    from flask import Flask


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


def _request_transport_origin() -> str:
    forwarded_proto = (
        str(request.headers.get("X-Forwarded-Proto") or request.scheme or "")
        .split(",", 1)[0]
        .strip()
    )
    return normalize_origin(f"{forwarded_proto}://{request.host}")


def _matches_upload_origin(origin: str) -> bool:
    site = request.headers.get("Sec-Fetch-Site")
    if site is not None and site != "same-origin":
        return False
    if not is_trusted_proxy_request():
        return origin == normalize_origin(request.host_url)

    # The ordinary API proxy forwards its own port. Only the browser can
    # confirm same-origin on a mapped port when Host has lost that port.
    transport = _request_transport_origin()
    if site is None:
        # With no browser metadata, a cookie alone cannot prove the port.
        # Keep the exact HOST_URL fallback for those deployments.
        cookie = request.cookies.get("token")
        return origin == transport and (
            not cookie or request.headers.get("Token") == cookie
        )
    public = urlsplit(origin)
    target = urlsplit(transport)
    try:
        return (
            public.scheme == target.scheme
            and public.hostname == target.hostname
            and public.port != 0
            and target.port in (None, public.port)
        )
    except ValueError:
        return False


def require_allowed_origin(app: Flask, *, allow_oauth_origins: bool = True) -> str:
    """Require a trusted origin for the requested lesson operation."""
    origin = normalize_origin(request.headers.get("Origin"))
    if not origin:
        raise_param_error("origin")
    if allow_oauth_origins:
        if origin == _request_transport_origin() or is_allowed_oauth_origin(
            app, origin
        ):
            return origin
    elif _matches_upload_origin(origin) or origin == normalize_origin(
        get_config("HOST_URL", "")
    ):
        return origin
    if str(app.config.get("ENV", "production") or "").lower() == "development":
        parsed = urlsplit(origin)
        if parsed.hostname in {"localhost", "127.0.0.1", "[::1]", "::1"}:
            return origin
    raise_param_error("origin")
    return origin


def require_course_access(
    app: Flask,
    *,
    shifu_bid: str,
    outline_bid: str,
    user_bid: str,
    preview_mode: bool,
) -> None:
    """Check the requested lesson before either speech service starts."""
    if preview_mode:
        require_shifu_preview_permission(app, user_bid, shifu_bid)
    try:
        require_requested_lesson_access(
            app,
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            preview_mode=preview_mode,
        )
    except PaidError:
        raise_error("server.order.courseNotPaid")

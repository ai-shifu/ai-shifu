"""Issue a password-change SMS only to the authenticated account's phone."""

from __future__ import annotations

import hashlib
import hmac
from typing import TYPE_CHECKING, Literal

from flaskr.common.cache_provider import CacheUnavailableError
from flaskr.common.config import get_redis_key_prefix
from flaskr.service.common.models import raise_error
from flaskr.service.common.phone_numbers import (
    is_valid_sms_mobile,
    normalize_phone_identifier,
)
from flaskr.service.user.auth import ChallengeRequest, get_provider
from flaskr.service.user.consts import USER_STATE_UNREGISTERED
from flaskr.service.user.repository import (
    find_credential,
    load_user_aggregate,
    lock_user_for_auth,
)
from flaskr.service.user.verification_codes import verification_cache_provider
from redis.exceptions import RedisError

if TYPE_CHECKING:
    from flask import Flask

_WINDOW_SECONDS = 3600
_WITHOUT_CAPTCHA = 2
_MAX_ATTEMPTS = 5


def _reserve_attempt(
    app: Flask, user_bid: str, *, has_ticket: bool
) -> Literal["send", "captcha_required", "limited"]:
    """Reserve one expiring slot, or request a CAPTCHA without spending one."""
    digest = hmac.new(
        str(app.config["SECRET_KEY"]).encode(),
        f"password-sms:{user_bid}".encode(),
        hashlib.sha256,
    ).hexdigest()
    prefix = f"{get_redis_key_prefix(app)}password_sms:{digest}:"
    cache = verification_cache_provider()
    # Each slot expires an hour after use. Atomic SET NX shares the
    # allowance across sessions without a read/increment race.
    for slot in range(_MAX_ATTEMPTS):
        key = f"{prefix}{slot}"
        if slot >= _WITHOUT_CAPTCHA and not has_ticket:
            if cache.get(key) is None:
                return "captcha_required"
        elif cache.set(key, 1, nx=True, ex=_WINDOW_SECONDS):
            return "send"
    return "limited"


def _verified_password_phone(user_bid: str, expected_mobile: str) -> str:
    """Resolve the verified phone for an existing password and reject stale forms."""
    account = load_user_aggregate(user_bid)
    if not account or account.state == USER_STATE_UNREGISTERED:
        raise_error("server.user.userNotLogin")
    if not account.has_password:
        raise_error("server.user.invalidCredentials")

    # UserInfo.mobile can fall back to an unverified or numeric identifier.
    phone = next(
        (
            normalize_phone_identifier(credential.identifier)
            for credential in account.credentials
            if credential.provider == "phone" and credential.is_verified
        ),
        "",
    )
    if not is_valid_sms_mobile(phone) or phone != normalize_phone_identifier(
        expected_mobile
    ):
        raise_error("server.user.phoneNotBound")
    return phone


def lock_password_phone(user_bid: str, phone: str) -> None:
    """Keep ownership stable through the verification record's commit."""
    if lock_user_for_auth(user_bid) is None:
        raise_error("server.user.userNotLogin")
    if (
        find_credential(
            provider_name="phone", identifier=phone, user_bid=user_bid, for_update=True
        )
        is None
    ):
        raise_error("server.user.phoneNotBound")
    _verified_password_phone(user_bid, phone)


def send_password_sms_code(
    app: Flask,
    *,
    user_bid: str,
    expected_mobile: str,
    captcha_ticket: str | None,
    ip: str | None,
) -> dict[str, bool | int]:
    """Send a code or tell the caller to complete an image challenge first."""
    phone = _verified_password_phone(user_bid, expected_mobile)

    try:
        decision = _reserve_attempt(app, user_bid, has_ticket=bool(captcha_ticket))
    except (CacheUnavailableError, RedisError):
        raise_error("server.common.operationFailed")
    if decision == "limited":
        raise_error("server.user.smsSendTooFrequent")
    if decision == "captcha_required":
        return {"captcha_required": True}
    challenge = get_provider("phone").send_challenge(
        app,
        ChallengeRequest(
            identifier=phone,
            metadata={
                "ip": ip,
                "password_user_bid": user_bid,
                "require_captcha": bool(captcha_ticket),
                "captcha_ticket": captcha_ticket,
            },
        ),
    )
    return {"captcha_required": False, "expire_in": challenge.expire_in}

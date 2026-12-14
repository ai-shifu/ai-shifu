"""Exercise account and phone ownership through the password SMS HTTP route."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from threading import Barrier
from typing import TYPE_CHECKING, Literal
from unittest.mock import ANY, Mock

import pytest
from flaskr.common.cache_provider import CacheUnavailableError, InMemoryCacheProvider
from flaskr.dao.uow import unit_of_work
from flaskr.i18n import translate_for_language
from flaskr.service.common.models import ERROR_CODE
from flaskr.service.user import password_sms
from flaskr.service.user import utils as user_utils
from flaskr.service.user.consts import (
    USER_STATE_PAID,
    USER_STATE_REGISTERED,
    USER_STATE_UNREGISTERED,
)
from flaskr.service.user.password_utils import hash_password
from flaskr.service.user.repository import (
    create_user_entity,
    list_credentials,
    set_password_hash,
    upsert_credential,
)
from flaskr.service.user.token_store import token_store

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from flask import Flask
    from flaskr.common.cache_provider import CacheProvider
    from flaskr.service.user.verification_codes import CodeKind

    from tests.common.fixtures.fake_redis import FakeRedis

_PHONE_NUMBERS = count(13_890_001_000)
_PhoneState = Literal["verified", "missing", "deleted", "unverified"]


@pytest.fixture
def sender(app: Flask, monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Keep the real provider flow up to its external delivery call."""
    monkeypatch.setitem(app.config, "UNIVERSAL_VERIFICATION_CODE", "")
    delivery = Mock(return_value=True)
    monkeypatch.setattr(user_utils, "send_sms_code_ali", delivery)
    return delivery


def _account(
    app: Flask,
    *,
    state: int = USER_STATE_REGISTERED,
    phone: _PhoneState = "verified",
    password: bool = True,
    email_identifier: bool = False,
) -> tuple[str, dict[str, str]]:
    user_id = uuid.uuid4().hex
    mobile = str(next(_PHONE_NUMBERS))
    identifier = f"{user_id}@example.com" if email_identifier else mobile
    with app.app_context(), unit_of_work():
        # A numeric account identifier alone also populates UserInfo.mobile.
        create_user_entity(user_bid=user_id, identify=identifier, state=state)
        if phone != "missing":
            credential = upsert_credential(
                app,
                user_bid=user_id,
                provider_name="phone",
                subject_id=mobile,
                subject_format="phone",
                identifier=mobile,
                metadata={},
                verified=phone != "unverified",
            )
            if phone == "deleted":
                credential.deleted = 1
        if password:
            credential = upsert_credential(
                app,
                user_bid=user_id,
                provider_name="password",
                subject_id=identifier,
                subject_format="email" if email_identifier else "phone",
                identifier=identifier,
                metadata={},
                verified=True,
            )
            set_password_hash(credential, hash_password(uuid.uuid4().hex))
        token = user_utils.generate_token(app, user_id)
    return token, {"expected_user_id": user_id, "expected_mobile": mobile}


def _send(app: Flask, token: str, payload: dict) -> dict:
    response = app.test_client().post(
        "/api/user/send_password_sms_code",
        headers={"Token": token} if token else {},
        json=payload,
    )
    assert response.status_code == 200
    assert response.cache_control.no_store
    return response.get_json(force=True)


@pytest.mark.parametrize(
    ("state", "email_identifier"),
    [(USER_STATE_REGISTERED, False), (USER_STATE_PAID, True)],
)
def test_first_send_uses_only_the_bound_phone_and_server_policy(
    app: Flask, sender: Mock, state: int, email_identifier: bool
) -> None:
    token, expected = _account(app, state=state, email_identifier=email_identifier)
    payload = dict(expected)
    if email_identifier:
        payload.update(
            language="en-US",
            expected_mobile=f"+86 {expected['expected_mobile']}",
            mobile="13800000000",
            identifier="13800000000",
            require_captcha=True,
        )
    result = _send(app, token, payload)
    assert result["code"] == 0
    assert result["data"] == {
        "captcha_required": False,
        "expire_in": app.config["PHONE_CODE_EXPIRE_TIME"],
    }
    sender.assert_called_once_with(app, expected["expected_mobile"], ANY)


@pytest.mark.parametrize("field", ["expected_user_id", "expected_mobile"])
def test_account_and_phone_expectations_are_required(
    app: Flask, sender: Mock, field: str
) -> None:
    token, expected = _account(app)
    del expected[field]
    result = _send(app, token, expected)
    assert result["code"] == ERROR_CODE["server.common.paramsError"]
    sender.assert_not_called()


@pytest.mark.parametrize("ticket", ["  ", {"invalid": True}])
def test_malformed_ticket_is_not_treated_as_an_initial_send(
    app: Flask, sender: Mock, ticket: object
) -> None:
    token, expected = _account(app)
    result = _send(app, token, {**expected, "captcha_ticket": ticket})
    assert result["code"] == ERROR_CODE["server.common.paramsError"]
    sender.assert_not_called()


def test_missing_or_revoked_session_cannot_request_a_code(
    app: Flask, sender: Mock
) -> None:
    token, expected = _account(app)
    with app.app_context(), unit_of_work():
        token_store.revoke_all(app, user_id=expected["expected_user_id"])
    assert _send(app, "", expected)["code"] != 0
    assert _send(app, token, expected)["code"] != 0
    sender.assert_not_called()


def test_switching_accounts_or_changing_the_bound_phone_requires_a_fresh_form(
    app: Flask, sender: Mock
) -> None:
    token, expected = _account(app)
    other_token, other = _account(app)
    switched = _send(app, other_token, expected)
    assert switched["code"] == ERROR_CODE["server.user.sessionNotFound"]

    stale = _send(app, token, {**expected, "expected_mobile": other["expected_mobile"]})
    assert stale["code"] == ERROR_CODE["server.user.phoneNotBound"]
    sender.assert_not_called()


def test_phone_unbound_while_waiting_for_the_code_lock_is_not_sent_a_code(
    app: Flask, sender: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, expected = _account(app)
    acquire_lock = user_utils.verification_code_lock

    def unbind_before_lock(
        app: Flask, *, kind: CodeKind, identifier: str, cache_provider: CacheProvider
    ) -> AbstractContextManager[CacheProvider]:
        with app.app_context(), unit_of_work():
            credential = list_credentials(
                user_bid=expected["expected_user_id"], provider_name="phone"
            )[0]
            credential.deleted = 1
        return acquire_lock(
            app, kind=kind, identifier=identifier, cache_provider=cache_provider
        )

    monkeypatch.setattr(user_utils, "verification_code_lock", unbind_before_lock)
    result = _send(app, token, expected)
    assert result["code"] == ERROR_CODE["server.user.phoneNotBound"]
    sender.assert_not_called()


@pytest.mark.parametrize("phone", ["missing", "unverified", "deleted"])
def test_numeric_identifier_cannot_replace_a_verified_phone_credential(
    app: Flask, sender: Mock, phone: _PhoneState
) -> None:
    token, expected = _account(app, phone=phone)
    result = _send(app, token, expected)
    assert result["code"] == ERROR_CODE["server.user.phoneNotBound"]
    sender.assert_not_called()


@pytest.mark.parametrize(
    ("state", "password"),
    [(USER_STATE_UNREGISTERED, True), (USER_STATE_REGISTERED, False)],
    ids=["guest", "no-password"],
)
def test_verified_phone_alone_does_not_authorize_a_password_change_code(
    app: Flask, sender: Mock, state: int, password: bool
) -> None:
    token, expected = _account(app, state=state, password=password)
    assert _send(app, token, expected)["code"] != 0
    sender.assert_not_called()


def _captcha_ticket(app: Flask) -> str:
    client = app.test_client()
    challenge = client.get("/api/user/captcha").get_json(force=True)["data"]
    body = client.post(
        "/api/user/captcha/verify",
        json={"captcha_id": challenge["captcha_id"], "captcha_code": "0000"},
    ).get_json(force=True)
    assert body["code"] == 0
    return body["data"]["captcha_ticket"]


def test_challenge_does_not_replace_a_code_already_sent_to_the_account(
    app: Flask,
    sender: Mock,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: FakeRedis,
) -> None:
    token, expected = _account(app)
    now = mock_redis_client._now()
    monkeypatch.setattr(mock_redis_client, "_now", lambda: now)
    for _ in range(2):
        assert _send(app, token, expected)["code"] == 0
        now += 61
    code = sender.call_args.args[2]
    assert _send(app, token, expected)["data"] == {"captcha_required": True}
    assert sender.call_count == 2
    client = app.test_client()
    headers = {"Token": token}
    result = client.post(
        "/api/user/reset_password",
        headers=headers,
        json={
            "expected_user_id": expected["expected_user_id"],
            "identifier": expected["expected_mobile"],
            "code": code,
            "new_password": f"New1{uuid.uuid4().hex}",
        },
    ).get_json(force=True)
    assert result["code"] == 0
    info = client.get("/api/user/info", headers=headers).get_json(force=True)
    assert info["code"] == ERROR_CODE["server.user.userTokenExpired"]


def test_password_sms_challenge_and_hourly_limit_are_shared_across_sessions(
    app: Flask,
    sender: Mock,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: FakeRedis,
) -> None:
    monkeypatch.setitem(app.config, "ENV", "development")
    monkeypatch.setitem(app.config, "CAPTCHA_CODE_OVERRIDE", "0000")
    monkeypatch.setitem(app.config, "SMS_CODE_INTERVAL", 60)
    token, expected = _account(app)
    with app.app_context(), unit_of_work():
        other = user_utils.generate_token(app, expected["expected_user_id"])
    assert other != token
    now = mock_redis_client._now()
    monkeypatch.setattr(mock_redis_client, "_now", lambda: now)
    for session in (token, other):
        assert _send(app, session, expected)["data"]["captcha_required"] is False
        now += 61

    # The challenge is a decision, not a delivery. It consumes no send slot.
    for session in (other, token):
        body = _send(app, session, {**expected, "require_captcha": False})
        assert body["code"] == 0
        assert body["data"] == {"captcha_required": True}
    assert sender.call_count == 2
    for _ in range(3):
        payload = {**expected, "captcha_ticket": _captcha_ticket(app)}
        assert _send(app, other, payload)["data"]["captcha_required"] is False
        now += 61
    for payload in (expected, {**expected, "captcha_ticket": _captcha_ticket(app)}):
        assert (
            _send(app, token, payload)["code"]
            == ERROR_CODE["server.user.smsSendTooFrequent"]
        )
    assert sender.call_count == 5
    # A different account on the same IP has its own allowance.
    second_token, second_expected = _account(app)
    assert _send(app, second_token, second_expected)["code"] == 0
    now += 3600
    assert _send(app, token, expected)["data"]["captcha_required"] is False
    assert sender.call_count == 7


def test_password_sms_respects_phone_cooldown_and_existing_ip_limit(
    app: Flask, sender: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(app.config, "SMS_CODE_INTERVAL", 60)
    monkeypatch.setitem(app.config, "IP_SMS_LIMIT_COUNT", 2)
    token, expected = _account(app)
    assert _send(app, token, expected)["code"] == 0
    assert (
        _send(app, token, expected)["code"]
        == ERROR_CODE["server.user.smsSendTooFrequent"]
    )
    other_token, other = _account(app)
    blocked = _send(app, other_token, {**other, "language": "en-US"})
    assert blocked["code"] != 0
    assert blocked["message"] == translate_for_language("server.user.ipBanned", "en-US")
    sender.assert_called_once()


def test_password_sms_ticket_cannot_be_forged_or_reused(
    app: Flask,
    sender: Mock,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: FakeRedis,
) -> None:
    monkeypatch.setitem(app.config, "ENV", "development")
    monkeypatch.setitem(app.config, "CAPTCHA_CODE_OVERRIDE", "0000")
    monkeypatch.setitem(app.config, "SMS_CODE_INTERVAL", 60)
    now = mock_redis_client._now()
    monkeypatch.setattr(mock_redis_client, "_now", lambda: now)
    token, expected = _account(app)
    for _ in range(2):
        assert _send(app, token, expected)["code"] == 0
        now += 61
    ticket = _captcha_ticket(app)
    payload = {**expected, "captcha_ticket": ticket}
    assert _send(app, token, payload)["code"] == 0
    now += 61
    for value in (ticket, "invalid"):
        payload["captcha_ticket"] = value
        assert (
            _send(app, token, payload)["code"]
            == ERROR_CODE["server.user.checkCodeExpired"]
        )
    assert sender.call_count == 3


def test_password_sms_fails_closed_on_account_cache_failure(
    app: Flask, sender: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, expected = _account(app)
    monkeypatch.setattr(
        password_sms,
        "verification_cache_provider",
        Mock(side_effect=CacheUnavailableError),
    )
    blocked = _send(app, token, {**expected, "language": "en-US"})
    assert blocked["code"] != 0
    assert blocked["message"] == translate_for_language(
        "server.common.operationFailed", "en-US"
    )
    sender.assert_not_called()


def test_parallel_requests_share_the_same_two_captcha_free_slots(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = InMemoryCacheProvider()
    monkeypatch.setattr(password_sms, "verification_cache_provider", lambda: cache)
    start = Barrier(6)

    def reserve(_index: int) -> str:
        start.wait(timeout=5)
        return password_sms._reserve_attempt(app, "member", has_ticket=False)

    with ThreadPoolExecutor(max_workers=6) as workers:
        decisions = list(workers.map(reserve, range(6)))
    assert decisions.count("send") == 2
    assert decisions.count("captcha_required") == 4

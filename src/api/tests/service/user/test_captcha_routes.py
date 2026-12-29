"""Verify captcha HTTP route behavior."""

import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
from unittest.mock import Mock

import pytest
from flasgger.utils import parse_docstring
from flask import Flask
from flaskr.service.user import captcha as captcha_service
from PIL import Image


def _post_json(client: object, path: str, payload: dict) -> object:
    resp = client.post(
        path,
        data=json.dumps(payload),
        content_type="application/json",
    )
    return resp, resp.get_json(force=True)


def _get_captcha(client: object, app: object) -> object:
    app.config["ENV"] = "development"
    app.config["CAPTCHA_CODE_OVERRIDE"] = "0000"
    response = client.get("/api/user/captcha")
    body = response.get_json(force=True)
    assert response.status_code == 200
    assert body["code"] == 0
    return body["data"]


def _get_ticket(client: object, app: object) -> object:
    captcha = _get_captcha(client, app)
    response, body = _post_json(
        client,
        "/api/user/captcha/verify",
        {
            "captcha_id": captcha["captcha_id"],
            "captcha_code": "0000",
        },
    )
    assert response.status_code == 200
    assert body["code"] == 0
    return body["data"]["captcha_ticket"]


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({"ENV": "development"}, "0000"),
        ({"ENV": "testing"}, "0000"),
        ({"ENV": "production"}, "AAAA"),
        # Fail closed: missing, empty or unrecognized ENV counts as production.
        ({}, "AAAA"),
        ({"ENV": "", "MODE": "api"}, "AAAA"),
        ({"ENV": "staging"}, "AAAA"),
    ],
)
def test_captcha_override_applies_only_in_development_or_test(
    monkeypatch: pytest.MonkeyPatch, config: dict, expected: str
) -> None:
    app = Flask(__name__)
    app.config.update(config, CAPTCHA_CODE_OVERRIDE="0000")
    monkeypatch.setattr(captcha_service, "_RANDOM", Mock(choice=lambda _codes: "A"))

    assert captcha_service._generate_code(app) == expected


def test_get_captcha_returns_image_payload(test_client: object, app: object) -> None:
    captcha = _get_captcha(test_client, app)

    assert captcha["captcha_id"]
    assert captcha["image"].startswith("data:image/png;base64,")
    with Image.open(
        BytesIO(base64.b64decode(captcha["image"].split(",", maxsplit=1)[1]))
    ) as image:
        assert image.size == (160, 48)
    assert captcha["expires_in"] == app.config["CAPTCHA_EXPIRE_TIME"]


def test_captcha_verify_rejects_wrong_code(test_client: object, app: object) -> None:
    captcha = _get_captcha(test_client, app)

    response, body = _post_json(
        test_client,
        "/api/user/captcha/verify",
        {
            "captcha_id": captcha["captcha_id"],
            "captcha_code": "9999",
        },
    )

    assert response.status_code == 200
    assert body["code"] == 1009


def test_captcha_verify_localizes_wrong_code_message(
    test_client: object, app: object
) -> None:
    captcha = _get_captcha(test_client, app)

    response = test_client.post(
        "/api/user/captcha/verify",
        data=json.dumps(
            {
                "captcha_id": captcha["captcha_id"],
                "captcha_code": "9999",
                "language": "zh-CN",
            }
        ),
        content_type="application/json",
    )
    body = response.get_json(force=True)

    assert response.status_code == 200
    assert body["code"] == 1009
    assert body["message"] == "图形验证码错误"


def test_captcha_verify_deletes_after_attempt_limit(
    test_client: object, app: object
) -> None:
    original_attempts = app.config.get("CAPTCHA_MAX_VERIFY_ATTEMPTS")
    app.config["CAPTCHA_MAX_VERIFY_ATTEMPTS"] = 1
    try:
        captcha = _get_captcha(test_client, app)

        response, body = _post_json(
            test_client,
            "/api/user/captcha/verify",
            {
                "captcha_id": captcha["captcha_id"],
                "captcha_code": "9999",
            },
        )
        assert response.status_code == 200
        assert body["code"] == 1009

        response, body = _post_json(
            test_client,
            "/api/user/captcha/verify",
            {
                "captcha_id": captcha["captcha_id"],
                "captcha_code": "0000",
            },
        )
        assert response.status_code == 200
        assert body["code"] == 1010
    finally:
        app.config["CAPTCHA_MAX_VERIFY_ATTEMPTS"] = original_attempts


def test_send_sms_code_requires_captcha_ticket(
    test_client: object, app: object
) -> None:
    _ = app
    response, body = _post_json(
        test_client,
        "/api/user/send_sms_code",
        {"mobile": "13800138000"},
    )

    assert response.status_code == 200
    assert body["code"] == 1009


def test_send_sms_code_swagger_parameters_stay_valid_yaml(app: object) -> None:
    view = app.view_functions["send_sms_code_api"]

    _summary, _description, specification = parse_docstring(
        view,
        process_doc=lambda text: text,
    )

    assert specification["parameters"][0]["in"] == "body"
    assert specification["parameters"][0]["required"] is True
    assert specification["parameters"][0]["schema"]["required"] == [
        "mobile",
        "captcha_ticket",
    ]


def test_send_sms_code_localizes_missing_captcha_ticket_message(
    test_client: object, app: object
) -> None:
    _ = app
    response, body = _post_json(
        test_client,
        "/api/user/send_sms_code",
        {"mobile": "13800138000", "language": "zh-CN"},
    )

    assert response.status_code == 200
    assert body["code"] == 1009
    assert body["message"] == "图形验证码错误"


def test_send_sms_code_consumes_ticket_once(
    test_client: object, app: object, monkeypatch: object
) -> None:
    import flaskr.service.user.utils as user_utils

    monkeypatch.setattr(
        user_utils,
        "send_sms_code_ali",
        lambda _app, _mobile, _code: True,
    )
    ticket = _get_ticket(test_client, app)

    response, body = _post_json(
        test_client,
        "/api/user/send_sms_code",
        {
            "mobile": "13800138000",
            "captcha_ticket": ticket,
        },
    )
    assert response.status_code == 200
    assert body["code"] == 0
    assert body["data"]["expire_in"] == app.config["PHONE_CODE_EXPIRE_TIME"]

    response, body = _post_json(
        test_client,
        "/api/user/send_sms_code",
        {
            "mobile": "13800138001",
            "captcha_ticket": ticket,
        },
    )
    assert response.status_code == 200
    assert body["code"] == 1010


def test_concurrent_sms_requests_can_only_spend_one_ticket_once(
    test_client: object, app: object, monkeypatch: object
) -> None:
    from flaskr.common.cache_provider import InMemoryCacheProvider
    from flaskr.service.user import captcha
    from flaskr.service.user import utils as user_utils

    cache = InMemoryCacheProvider()
    monkeypatch.setattr(captcha, "redis", cache)
    ticket = _get_ticket(test_client, app)
    before_delete = Barrier(2)
    delete = cache.delete
    sent: list[str] = []

    def delete_together(key: str) -> int:
        # Both requests reach deletion before either can remove the ticket.
        before_delete.wait(timeout=5)
        return delete(key)

    def send(mobile: str) -> int:
        with app.test_client() as client:
            _, body = _post_json(
                client,
                "/api/user/send_sms_code",
                {"mobile": mobile, "captcha_ticket": ticket},
            )
            return body["code"]

    monkeypatch.setattr(cache, "delete", delete_together)
    monkeypatch.setattr(
        user_utils,
        "send_sms_code_ali",
        lambda _app, mobile, _code: sent.append(mobile) or True,
    )
    # Distinct numbers ensure the per-phone cooldown cannot hide ticket reuse.
    numbers = ["13800138005", "13800138006"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(send, numbers))
    assert sorted(results) == [0, 1010]
    assert sent == [numbers[results.index(0)]]


def test_console_send_sms_code_does_not_require_captcha_ticket(
    test_client: object, monkeypatch: object
) -> None:
    import flaskr.service.user.utils as user_utils

    monkeypatch.setattr(
        user_utils,
        "send_sms_code_ali",
        lambda _app, _mobile, _code: True,
    )

    response, body = _post_json(
        test_client,
        "/api/user/console_send_sms_code",
        {"mobile": "13800138002"},
    )

    assert response.status_code == 200
    assert body["code"] == 0
    assert body["data"]["expire_in"] > 0


def test_console_sms_uses_resolved_client_ip(
    test_client: object, app: object, monkeypatch: object
) -> None:
    from types import SimpleNamespace

    import flaskr.route.user as user_route

    captured: list[str] = []

    class CapturingProvider:
        def send_challenge(self, _app: object, challenge: object) -> object:
            captured.append(challenge.metadata["ip"])
            return SimpleNamespace(expire_in=300)

    app.config["TRUSTED_PROXY_CIDRS"] = "127.0.0.1/32, 203.0.113.0/24"
    monkeypatch.setattr(user_route, "get_provider", lambda _name: CapturingProvider())

    response = test_client.post(
        "/api/user/console_send_sms_code",
        json={"mobile": "13800138012"},
        headers={"X-Forwarded-For": "192.0.2.88, 198.51.100.20, 203.0.113.7"},
    )

    assert response.get_json(force=True)["code"] == 0
    assert captured == ["198.51.100.20"]


def test_console_send_sms_code_accepts_configured_universal_code_without_provider(
    test_client: object, app: object, monkeypatch: object
) -> None:
    import flaskr.service.user.utils as user_utils

    monkeypatch.setattr(
        user_utils,
        "send_sms_code_ali",
        lambda _app, _mobile, _code: None,
    )
    monkeypatch.setitem(app.config, "ENV", "development")
    monkeypatch.setitem(app.config, "UNIVERSAL_VERIFICATION_CODE", "1024")

    response, body = _post_json(
        test_client,
        "/api/user/console_send_sms_code",
        {"mobile": "13800138004"},
    )

    assert response.status_code == 200
    assert body["code"] == 0


def test_console_send_sms_code_normalizes_cn_prefix(
    test_client: object, app: object, monkeypatch: object
) -> None:
    import flaskr.service.user.utils as user_utils
    from flaskr.service.user.models import UserVerifyCode

    captured = []
    monkeypatch.setattr(
        user_utils,
        "send_sms_code_ali",
        lambda _app, _mobile, _code: captured.append(_mobile) or True,
    )

    response, body = _post_json(
        test_client,
        "/api/user/console_send_sms_code",
        {"mobile": "+8613800138003"},
    )

    assert response.status_code == 200
    assert body["code"] == 0
    assert captured == ["13800138003"]

    with app.app_context():
        record = (
            UserVerifyCode.query.filter_by(phone="13800138003")
            .order_by(UserVerifyCode.id.desc())
            .first()
        )
        assert record is not None


@pytest.mark.parametrize(
    ("env", "override", "warns"),
    [
        ("production", "secret-0000", True),
        ("staging", "secret-0000", True),
        ("testing", "secret-0000", False),
        ("production", "", False),
    ],
)
def test_startup_warns_when_the_fixed_code_is_ignored(
    caplog: pytest.LogCaptureFixture, env: str, override: str, warns: bool
) -> None:
    app = Flask(__name__)
    app.config.update(ENV=env, CAPTCHA_CODE_OVERRIDE=override)

    with caplog.at_level(logging.WARNING):
        captcha_service.log_captcha_override_status(app)

    assert ("CAPTCHA_CODE_OVERRIDE is set but ignored" in caplog.text) is warns
    assert "secret-0000" not in caplog.text

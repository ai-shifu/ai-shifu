"""Keep the exact public port when a trusted proxy normalizes the hostname."""

import pytest
from flask import Flask
from flaskr.service.common.models import AppError
from flaskr.service.learn import lesson_request


@pytest.mark.parametrize(
    ("trusted", "host", "port", "origin", "allowed"),
    [
        (True, "learn.example.com", "8443", "https://learn.example.com:8443", True),
        (True, "learn.example.com", "8443", "https://learn.example.com", False),
        (True, "learn.example.com", "8443", "https://learn.example.com:8080", False),
        (True, "learn.example.com", "8443", "https://other.example.com:8443", False),
        (True, "learn.example.com", "443", "https://learn.example.com", True),
        (True, "learn.example.com", "", "https://learn.example.com", True),
        (True, "learn.example.com", "99999", "https://learn.example.com", False),
        (True, "[::1]", "8443", "https://[::1]:8443", True),
        (False, "learn.example.com", "8443", "https://learn.example.com:8443", False),
        (
            False,
            "learn.example.com:8080",
            "8443",
            "http://learn.example.com:8080",
            True,
        ),
    ],
)
def test_dictation_public_origin(
    monkeypatch: pytest.MonkeyPatch,
    trusted: bool,
    host: str,
    port: str,
    origin: str,
    allowed: bool,
) -> None:
    app = Flask(__name__)
    app.config.update(ENV="production", TRUSTED_PROXY_CIDRS="127.0.0.1/32")
    monkeypatch.setattr(lesson_request, "get_config", lambda *_: "")
    with app.test_request_context(
        base_url=f"http://{host}",
        headers={
            "Origin": origin,
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "other.example.com",
            "X-Forwarded-Port": port,
        },
        environ_base={"REMOTE_ADDR": "127.0.0.1" if trusted else "192.0.2.1"},
    ):
        if allowed:
            assert (
                lesson_request.require_allowed_origin(app, allow_oauth_origins=False)
                == origin
            )
        else:
            with pytest.raises(AppError):
                lesson_request.require_allowed_origin(app, allow_oauth_origins=False)

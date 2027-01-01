"""Verify transcription through the standard learner API proxy and direct API."""

import pytest
from flask import Flask
from flaskr.service.common.models import AppError
from flaskr.service.config import config_overrides
from flaskr.service.learn import lesson_request


@pytest.mark.parametrize(
    ("proxy", "other"),
    [("127.0.0.1", "192.0.2.1"), ("172.19.0.2", "172.19.0.3")],
    ids=["loopback", "bridge"],
)
@pytest.mark.parametrize(
    ("trusted", "host", "origin", "site", "allowed"),
    [
        (True, "learn.example", "https://learn.example", "same-origin", True),
        (True, "learn.example", "https://learn.example:8443", "same-origin", True),
        (False, "learn.example", "https://learn.example:8443", "same-origin", False),
        (True, "[::1]", "https://[::1]:8443", "same-origin", True),
        (True, "learn.example", "https://learn.example:8080", "same-site", False),
        (True, "learn.example", "https://learn.example", "same-site", False),
        (True, "learn.example", "https://learn.example:8443", "cross-site", False),
        (True, "learn.example", "https://other.example:8443", "same-origin", False),
        (True, "learn.example", "http://learn.example:8443", "same-origin", False),
        (True, "learn.example", "https://learn.example:99999", "same-origin", False),
        (True, "learn.example", "null", "same-origin", False),
        (True, "learn.example", "", "same-origin", False),
        (True, "learn.example", "https://learn.example", None, True),
        (True, "learn.example", "https://learn.example:8080", None, False),
        (True, "learn.example", "https://school.example:8443", "cross-site", True),
        (True, "learn.example", "https://school.example:8080", "cross-site", False),
        (False, "api.example:5800", "http://api.example:5800", None, True),
        (False, "api.example:5800", "https://api.example:5800", None, False),
        (False, "api.example:5800", "http://api.example:8443", "same-origin", False),
        (False, "api.example:5800", "https://school.example:8443", None, True),
    ],
)
def test_dictation_public_origin(
    proxy: str,
    other: str,
    trusted: bool,
    host: str,
    origin: str,
    site: str | None,
    allowed: bool,
) -> None:
    app = Flask(__name__)
    app.config.update(ENV="production", TRUSTED_PROXY_CIDRS=f"{proxy}/32")
    headers = {
        "Origin": origin,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "other.example",
        "X-Forwarded-Port": "8080",
    }
    if site is not None:
        headers["Sec-Fetch-Site"] = site
    with (
        config_overrides({"HOST_URL": "https://school.example:8443"}),
        app.test_request_context(
            base_url=f"http://{host}",
            headers=headers,
            environ_base={"REMOTE_ADDR": proxy if trusted else other},
        ),
    ):
        if allowed:
            assert (
                lesson_request.require_allowed_origin(app, allow_oauth_origins=False)
                == origin
            )
        else:
            with pytest.raises(AppError):
                lesson_request.require_allowed_origin(app, allow_oauth_origins=False)

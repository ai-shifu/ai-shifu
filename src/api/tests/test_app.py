"""Verify application factory ownership and reuse."""

import pytest


@pytest.mark.parametrize("original_tz", [None, "UTC", "Asia/Shanghai"])
def test_windows_crt_utc_pin_preserves_application_tz(
    monkeypatch: pytest.MonkeyPatch, original_tz: str | None
) -> None:
    import app as app_module

    if original_tz is None:
        monkeypatch.delenv("TZ", raising=False)
    else:
        monkeypatch.setenv("TZ", original_tz)
    seen_during_localtime: list[str | None] = []
    monkeypatch.setattr(
        app_module.time,
        "localtime",
        lambda *_args: seen_during_localtime.append(app_module.os.environ.get("TZ")),
    )

    app_module._pin_windows_crt_local_time_to_utc()

    # The C runtime initializes its zone while TZ is the POSIX value...
    assert seen_during_localtime == ["UTC0"]
    # ...and the IANA application setting (consumed by Celery) is untouched.
    if original_tz is None:
        assert "TZ" not in app_module.os.environ
    else:
        assert app_module.os.environ["TZ"] == original_tz


def test_create_app_reuses_the_owned_application(app: object) -> None:
    from app import create_app

    assert create_app() is app
    assert app.extensions["serving_http"] is True

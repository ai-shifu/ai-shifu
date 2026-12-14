"""Verify application factory ownership and reuse."""

import os
import subprocess
import sys
from pathlib import Path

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
    seen: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        app_module,
        "_reload_windows_crt_time_zone",
        lambda: seen.append(("reload", app_module.os.environ.get("TZ"))),
    )
    monkeypatch.setattr(
        app_module.time,
        "localtime",
        lambda *_args: seen.append(("localtime", app_module.os.environ.get("TZ"))),
    )

    app_module._pin_windows_crt_local_time_to_utc()

    # The C runtime reloads, then spends its lazy initialization, while TZ is
    # the POSIX value...
    assert seen == [("reload", "UTC0"), ("localtime", "UTC0")]
    # ...and the IANA application setting (consumed by Celery) is untouched.
    if original_tz is None:
        assert "TZ" not in app_module.os.environ
    else:
        assert app_module.os.environ["TZ"] == original_tz


def test_windows_crt_utc_pin_restores_tz_when_the_reload_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app as app_module

    monkeypatch.setenv("TZ", "Asia/Shanghai")

    def _fail() -> None:
        message = "reload failed"
        raise RuntimeError(message)

    monkeypatch.setattr(app_module, "_reload_windows_crt_time_zone", _fail)

    with pytest.raises(RuntimeError):
        app_module._pin_windows_crt_local_time_to_utc()

    assert app_module.os.environ["TZ"] == "Asia/Shanghai"


@pytest.mark.skipif(os.name != "nt", reason="pins the Windows C runtime")
@pytest.mark.parametrize("read_local_time_first", [False, True])
def test_importing_app_on_windows_makes_local_time_utc(
    read_local_time_first: bool,
) -> None:
    # A fresh interpreter starts ten hours east of UTC, optionally reads the
    # local time before importing the application, and reports what it sees.
    program = "\n".join(
        [
            "import os, time",
            "time.localtime()" if read_local_time_first else "pass",
            "import app",
            "stamp = 1_700_000_000",
            "print(time.localtime(stamp)[:6] == time.gmtime(stamp)[:6])",
            "print(os.environ['TZ'])",
        ]
    )
    env = {
        **os.environ,
        "TZ": "XST-10",
        "SKIP_LOAD_DOTENV": "1",
        "SKIP_APP_AUTOCREATE": "1",
    }

    result = subprocess.run(
        [sys.executable, "-c", program],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    assert result.stdout.split() == ["True", "XST-10"]


def test_create_app_reuses_the_owned_application(app: object) -> None:
    from app import create_app

    assert create_app() is app
    assert app.extensions["serving_http"] is True

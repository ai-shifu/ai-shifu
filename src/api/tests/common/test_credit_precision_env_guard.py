"""Refuse to start when the legacy credit precision variable is not 2."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from flask import Flask
from flaskr.common.config import (
    ENV_VARS,
    Config,
    EnhancedConfig,
    EnvironmentConfigError,
)

_LEGACY_KEY = "BILL_CREDIT_PRECISION"
_ACCEPTED = ["", "2", " 2 "]
_REFUSED = ["4", "0", "abc", "1", "3", "10", "-2", "2.5", " 4 "]


@pytest.fixture
def valid_environment(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Set the variables that make the rest of validation pass."""
    monkeypatch.setenv("SQLALCHEMY_DATABASE_URI", "mysql://test:test@localhost/test")
    monkeypatch.setenv("SECRET_KEY", "valid-secret-key-12345")
    monkeypatch.setenv("UNIVERSAL_VERIFICATION_CODE", "123456")
    monkeypatch.setenv("LLM_MODEL_1_ID", "gpt-test")
    monkeypatch.setenv("LLM_MODEL_1_NAME", "Test")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.delenv(_LEGACY_KEY, raising=False)
    return monkeypatch


def test_legacy_precision_is_not_a_registered_environment_variable() -> None:
    assert _LEGACY_KEY not in ENV_VARS


@pytest.mark.parametrize("allow_conversion_errors", [False, True])
def test_validation_passes_when_legacy_precision_is_unset(
    valid_environment: pytest.MonkeyPatch, allow_conversion_errors: bool
) -> None:
    valid_environment.delenv(_LEGACY_KEY, raising=False)
    config = EnhancedConfig(ENV_VARS)

    config.validate_environment(allow_conversion_errors=allow_conversion_errors)

    assert config._validated is True


@pytest.mark.parametrize("allow_conversion_errors", [False, True])
@pytest.mark.parametrize("value", _ACCEPTED)
def test_validation_passes_when_legacy_precision_is_empty_or_two(
    valid_environment: pytest.MonkeyPatch, value: str, allow_conversion_errors: bool
) -> None:
    valid_environment.setenv(_LEGACY_KEY, value)
    config = EnhancedConfig(ENV_VARS)

    config.validate_environment(allow_conversion_errors=allow_conversion_errors)

    assert config._validated is True


@pytest.mark.parametrize("allow_conversion_errors", [False, True])
@pytest.mark.parametrize("value", _REFUSED)
def test_validation_fails_when_legacy_precision_is_not_two(
    valid_environment: pytest.MonkeyPatch, value: str, allow_conversion_errors: bool
) -> None:
    valid_environment.setenv(_LEGACY_KEY, value)
    config = EnhancedConfig(ENV_VARS)

    with pytest.raises(EnvironmentConfigError, match=_LEGACY_KEY):
        config.validate_environment(allow_conversion_errors=allow_conversion_errors)


def test_validation_fails_without_a_call_argument(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    valid_environment.setenv(_LEGACY_KEY, "4")

    with pytest.raises(EnvironmentConfigError) as caught:
        EnhancedConfig(ENV_VARS).validate_environment()

    assert _LEGACY_KEY in str(caught.value)


def test_refusal_names_the_variable_when_other_variables_are_also_invalid(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    valid_environment.setenv(_LEGACY_KEY, "4")
    valid_environment.delenv("SECRET_KEY")

    with pytest.raises(EnvironmentConfigError, match=_LEGACY_KEY):
        EnhancedConfig(ENV_VARS).validate_environment()


@pytest.mark.parametrize("value", _ACCEPTED)
def test_other_environment_errors_do_not_blame_an_accepted_legacy_precision(
    valid_environment: pytest.MonkeyPatch, value: str
) -> None:
    valid_environment.setenv(_LEGACY_KEY, value)
    valid_environment.delenv("SECRET_KEY")

    with pytest.raises(EnvironmentConfigError) as caught:
        EnhancedConfig(ENV_VARS).validate_environment()

    assert "SECRET_KEY" in str(caught.value)
    assert _LEGACY_KEY not in str(caught.value)


@pytest.mark.parametrize("value", ["4", "0", "abc"])
def test_startup_fails_when_legacy_precision_is_not_two(
    valid_environment: pytest.MonkeyPatch, value: str
) -> None:
    valid_environment.setenv(_LEGACY_KEY, value)
    app = Flask(__name__)
    app.logger = MagicMock()

    with pytest.raises(EnvironmentConfigError, match=_LEGACY_KEY):
        Config(app.config, app)


@pytest.mark.parametrize("value", [None, *_ACCEPTED])
def test_startup_succeeds_when_legacy_precision_is_unset_empty_or_two(
    valid_environment: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is not None:
        valid_environment.setenv(_LEGACY_KEY, value)
    app = Flask(__name__)
    app.logger = MagicMock()

    assert Config(app.config, app) is not None

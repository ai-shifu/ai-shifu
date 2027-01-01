"""Verify the worker and beat entrypoint exports the shared Celery application."""

import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flaskr.common.config import EnvironmentConfigError

ENTRYPOINT = Path(__file__).resolve().parents[1] / "celery_app.py"


def _stub_celery_factory(monkeypatch: pytest.MonkeyPatch, factory: Mock) -> None:
    monkeypatch.setitem(
        sys.modules,
        "flaskr.common.celery_app",
        SimpleNamespace(get_celery_app=factory),
    )


def _set_serving_llm_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL_1_ID", "gpt-test")


def test_celery_entrypoint_exports_shared_factory_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    celery_app = object()
    factory = Mock(return_value=celery_app)
    _stub_celery_factory(monkeypatch, factory)
    _set_serving_llm_config(monkeypatch)

    loaded = runpy.run_path(str(ENTRYPOINT))

    factory.assert_called_once_with()
    assert loaded["celery_app"] is celery_app


def test_celery_entrypoint_requires_serving_model_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = Mock(return_value=object())
    _stub_celery_factory(monkeypatch, factory)
    monkeypatch.delenv("LLM_MODEL_1_ID", raising=False)

    with pytest.raises(EnvironmentConfigError, match="LLM_MODEL_1_ID"):
        runpy.run_path(str(ENTRYPOINT))

    factory.assert_called_once_with()


def test_celery_entrypoint_propagates_worker_initialization_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = RuntimeError("worker initialization failed")
    factory = Mock(side_effect=failure)
    monkeypatch.setitem(
        sys.modules,
        "flaskr.common.celery_app",
        SimpleNamespace(get_celery_app=factory),
    )

    with pytest.raises(RuntimeError, match="worker initialization failed") as caught:
        runpy.run_path(str(ENTRYPOINT))

    assert caught.value is failure
    factory.assert_called_once_with()

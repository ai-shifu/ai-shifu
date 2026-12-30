"""Exercise numbered dictation selection at the application boundary."""

import logging

import pytest
from flask import Flask
from flaskr.api.dictation import get_dictation_catalog
from flaskr.service.llm.route import register_llm_routes


def start_app(**settings: object) -> Flask:
    app = Flask(__name__)
    app.config.update(settings)
    register_llm_routes(app)
    return app


def test_catalog_requires_explicit_enrollment_and_a_usable_default(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = start_app(OPENAI_API_KEY="secret-key", DICTATION_MODEL_1_NAME="Name only")
    assert not get_dictation_catalog(app).enabled
    assert get_dictation_catalog(app).options() == []

    with caplog.at_level(logging.WARNING):
        invalid = start_app(
            DICTATION_ENABLED=True,
            DICTATION_MODEL_1_ID="text-only/private-binding",
            DICTATION_MODEL_9_ID="openai/working",
            OPENAI_API_KEY="secret-key",
        )
    catalog = get_dictation_catalog(invalid)
    assert catalog.enabled
    assert not catalog.ready
    assert catalog.resolve("9").model is None
    assert [option["available"] for option in catalog.options()] == [False, False]
    assert "DICTATION_MODEL_1_ID" in caplog.text
    assert "private-binding" not in caplog.text
    assert "secret-key" not in caplog.text


@pytest.mark.parametrize(
    "identifier", ["openai", "openai/", "dashscope", "dashscope/ "]
)
def test_empty_model_name_cannot_enable_dictation(identifier: str) -> None:
    settings = {
        "DICTATION_ENABLED": True,
        "OPENAI_API_KEY": "key",
        "DASHSCOPE_API_KEY": "key",
        "DASHSCOPE_WORKSPACE_ID": "test",
    }
    invalid_default = start_app(**settings, DICTATION_MODEL_1_ID=identifier)
    assert not get_dictation_catalog(invalid_default).ready

    app = start_app(
        **settings,
        DICTATION_MODEL_1_ID="openai/default",
        DICTATION_MODEL_2_ID=identifier,
    )
    catalog = get_dictation_catalog(app)
    assert catalog.ready
    assert [option["available"] for option in catalog.options()] == [True, False]
    assert catalog.resolve("2").model is None
    assert not catalog.resolve("2").fallback


def test_catalog_keeps_course_slots_stable_across_restarts() -> None:
    config = {
        "DICTATION_ENABLED": True,
        "DICTATION_MODEL_1_ID": "openai/default",
        "DICTATION_MODEL_2_ID": " ",
        "DICTATION_MODEL_2_NAME": "Name only",
        "DICTATION_MODEL_3_ID": "openai/default",
        "DICTATION_MODEL_3_NAME": "Repeated model",
        "DICTATION_MODEL_4_ID": "text-only/unsupported",
        "DICTATION_MODEL_9_ID": "openai/owner/replacement",
        "DICTATION_MODEL_9_NAME": " ",
        "OPENAI_API_KEY": "key",
        "LLM_MODEL_2_ID": "openai/teaching-model",
    }
    app = start_app(**config)
    catalog = get_dictation_catalog(app)
    assert catalog.options() == [
        {
            "index": "1",
            "display_name": "openai/default",
            "available": True,
            "is_default": True,
        },
        {
            "index": "3",
            "display_name": "Repeated model",
            "available": True,
            "is_default": False,
        },
        {
            "index": "4",
            "display_name": "text-only/unsupported",
            "available": False,
            "is_default": False,
        },
        {
            "index": "9",
            "display_name": "openai/owner/replacement",
            "available": True,
            "is_default": False,
        },
    ]
    assert catalog.resolve("9").model.model == "owner/replacement"
    unresolved = catalog.resolve("4")
    assert unresolved.index == "4"
    assert unresolved.model is None
    assert not unresolved.fallback
    for saved, reason in (
        ("2", "unconfigured_index"),
        ("", "missing_selection"),
        (None, "missing_selection"),
        ("openai/default", "invalid_selection"),
    ):
        resolved = catalog.resolve(saved)
        assert resolved.index == "1"
        assert resolved.fallback
        assert resolved.fallback_reason == reason
        assert resolved.model.model == "default"

    config["DICTATION_MODEL_2_ID"] = "openai/restored"
    config["DICTATION_MODEL_9_ID"] = "openai/rebound"
    app.config.update(config)
    assert get_dictation_catalog(app).resolve("9").model.model == "owner/replacement"
    restarted = get_dictation_catalog(start_app(**config))
    assert restarted.resolve("2").model.model == "restored"
    assert restarted.resolve("9").model.model == "rebound"

    config["OPENAI_API_KEY"] = " "
    assert not get_dictation_catalog(start_app(**config)).ready
    assert catalog.ready


def test_teacher_can_read_only_safe_dictation_options() -> None:
    from types import SimpleNamespace

    from flask import request
    from flaskr.route.common import register_common_handler
    from flaskr.service.common.models import ERROR_CODE

    app = start_app(
        DICTATION_ENABLED=True,
        DICTATION_MODEL_1_ID="openai/internal-model",
        DICTATION_MODEL_1_NAME="Daily speech",
        OPENAI_API_KEY="private-key",
        OPENAI_BASE_URL="https://private-endpoint.invalid/v1",
    )
    register_common_handler(app)

    @app.before_request
    def authenticated_role() -> None:
        request.user = SimpleNamespace(
            is_creator=request.headers.get("Role") == "teacher"
        )

    client = app.test_client()
    assert (
        client.get("/api/llm/dictation-model-options").json["code"]
        == ERROR_CODE["server.shifu.noPermission"]
    )
    response = client.get(
        "/api/llm/dictation-model-options", headers={"Role": "teacher"}
    )
    assert response.json["data"] == {
        "enabled": True,
        "ready": True,
        "options": [
            {
                "index": "1",
                "display_name": "Daily speech",
                "available": True,
                "is_default": True,
            }
        ],
    }


def test_deployment_switch_preserves_configured_selection_without_exposing_options() -> (
    None
):
    app = start_app(
        DICTATION_ENABLED=False,
        DICTATION_MODEL_1_ID="openai/default",
        DICTATION_MODEL_3_ID="openai/alternative",
        OPENAI_API_KEY="key",
    )
    catalog = get_dictation_catalog(app)
    assert not catalog.ready
    assert catalog.options() == []
    selection = catalog.resolve("3")
    assert selection.index == "3"
    assert not selection.fallback
    assert selection.model is None


def test_registering_a_third_adapter_with_a_different_wire_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx
    from flaskr.api import dictation
    from flaskr.api.dictation.contracts import Transcriber, TranscriptionResult
    from flaskr.common.numbered_models import ConfigReader

    def bind_binary_speech(read: ConfigReader, model: str) -> Transcriber | None:
        token = read("BINARY_SPEECH_TOKEN")
        if not token:
            return None

        def transcribe(wav: bytes, timeout: float) -> TranscriptionResult:
            response = httpx.post(
                "https://binary-speech.invalid/recognize",
                headers={
                    "X-Model": model,
                    "X-Auth-Token": token,
                    "Content-Type": "audio/wav",
                },
                content=wav,
                timeout=timeout,
            )
            return TranscriptionResult(response.text)

        return transcribe

    requests = []

    def exchange(
        _transport: httpx.HTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="Test transcript.")

    # A registration is the only change to the existing shared catalog.
    monkeypatch.setitem(dictation._ADAPTERS, "binary-speech", bind_binary_speech)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", exchange)
    app = start_app(
        DICTATION_ENABLED=True,
        DICTATION_MODEL_1_ID="openai/gpt-transcribe",
        OPENAI_API_KEY="test-key",
        DICTATION_MODEL_2_ID="dashscope/qwen-audio-3.1-asr-flash",
        DASHSCOPE_API_KEY="test-key",
        DASHSCOPE_WORKSPACE_ID="beijing-test",
        DICTATION_MODEL_8_ID="binary-speech/tenant/engine-v2",
        BINARY_SPEECH_TOKEN="binary-test-key",
    )
    catalog = get_dictation_catalog(app)
    recording = b"test WAV bytes"
    assert [option["index"] for option in catalog.options()] == ["1", "2", "8"]
    assert all(option["available"] for option in catalog.options())
    assert catalog.resolve("9").model.provider == "openai"
    selected = catalog.resolve("8")
    assert selected.index == "8"
    assert selected.model.provider == "binary-speech"
    assert selected.model.model == "tenant/engine-v2"
    assert not selected.fallback
    assert selected.model.transcribe(recording, 12) == TranscriptionResult(
        "Test transcript."
    )
    (request,) = requests
    assert request.url == "https://binary-speech.invalid/recognize"
    assert request.headers["X-Model"] == "tenant/engine-v2"
    assert request.headers["X-Auth-Token"] == "binary-test-key"
    assert request.headers["Content-Type"] == "audio/wav"
    assert request.content == recording

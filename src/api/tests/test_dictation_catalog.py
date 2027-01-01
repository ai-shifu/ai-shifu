"""Exercise site-wide dictation configuration at the application boundary."""

import logging
import subprocess
import sys

import pytest
from flask import Flask
from flaskr.api.dictation import get_dictation_model
from flaskr.service.llm.route import register_llm_routes


def start_app(**settings: object) -> Flask:
    app = Flask(__name__)
    app.config.update(settings)
    register_llm_routes(app)
    return app


def test_only_explicit_site_configuration_enables_dictation() -> None:
    app = start_app(
        OPENAI_API_KEY="key", DICTATION_ENABLED=True, DICTATION_MODEL_1_ID="openai/old"
    )
    assert get_dictation_model(app) is None
    assert "/api/llm/dictation-model-options" not in {
        rule.rule for rule in app.url_map.iter_rules()
    }


@pytest.mark.parametrize(
    "identifier",
    [
        "openai",
        "openai/",
        "dashscope",
        "dashscope/ ",
        "/model",
        "unknown/private-model",
        "openai/two words",
    ],
)
def test_invalid_model_cannot_enable_dictation(
    identifier: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        app = start_app(
            OPENAI_API_KEY="private-key",
            DASHSCOPE_API_KEY="key",
            DICTATION_MODEL_ID=identifier,
        )
    assert get_dictation_model(app) is None
    assert "DICTATION_MODEL_ID" in caplog.text
    assert "private-key" not in caplog.text
    assert "private-model" not in caplog.text


def test_registering_a_third_adapter_with_a_different_wire_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx
    from flaskr.api import dictation
    from flaskr.api.dictation.contracts import (
        ConfigReader,
        Transcriber,
        TranscriptionResult,
    )

    def bind_binary_speech(read: ConfigReader, model: str) -> Transcriber | None:
        token = read("BINARY_SPEECH_TOKEN")
        if not token:
            return None

        def transcribe(
            wav: bytes, timeout: float, _language: str | None = None
        ) -> TranscriptionResult:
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

    monkeypatch.setitem(dictation._ADAPTERS, "binary-speech", bind_binary_speech)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", exchange)
    app = start_app(
        DICTATION_MODEL_ID="binary-speech/tenant/engine-v2",
        BINARY_SPEECH_TOKEN="binary-test-key",
    )
    recording = b"test WAV bytes"
    selected = get_dictation_model(app)
    assert selected.provider == "binary-speech"
    assert selected.model == "tenant/engine-v2"
    assert selected.transcribe(recording, 12) == TranscriptionResult("Test transcript.")
    (request,) = requests
    assert request.url == "https://binary-speech.invalid/recognize"
    assert request.headers["X-Model"] == "tenant/engine-v2"
    assert request.headers["X-Auth-Token"] == "binary-test-key"
    assert request.headers["Content-Type"] == "audio/wav"
    assert request.content == recording


def test_disabled_site_never_loads_adapters_or_installs_log_filters() -> None:
    # A fresh interpreter avoids adapters imported by other provider tests.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import logging
import sys
from flask import Flask
from flaskr.api.dictation import register_dictation

app = Flask("no_speech")
app.config["DICTATION_MODEL_ID"] = "   "
register_dictation(app)
for module in ("http", "litellm_adapter", "dashscope"):
    assert "flaskr.api.dictation." + module not in sys.modules, module
for logger in ("httpx", "LiteLLM", "openai._base_client"):
    assert not any(getattr(f, "__module__", "") == "flaskr.api.dictation.http"
                   for f in logging.getLogger(logger).filters)
""",
        ],
        check=True,
    )

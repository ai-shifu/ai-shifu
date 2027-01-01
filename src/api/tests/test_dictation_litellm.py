"""Exercise LiteLLM routing and the actual wire contracts without sending audio."""

import base64
import json
import logging

import httpx
import pytest
from flask import Flask
from flaskr.api.dictation import (
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsage,
    get_dictation_model,
    register_dictation,
)


def site(model: str, **config: str) -> Flask:
    app = Flask(__name__)
    app.config.update(DICTATION_MODEL_ID=model, **config)
    register_dictation(app)
    return app


@pytest.mark.parametrize(
    ("model", "path", "key_header", "key_value"),
    [
        (
            "groq/whisper-large-v3",
            "https://api.groq.com/openai/v1/audio/transcriptions",
            "authorization",
            "Bearer private-key",
        ),
        (
            "mistral/voxtral-mini-latest",
            "https://api.mistral.ai/v1/audio/transcriptions",
            "authorization",
            "Bearer private-key",
        ),
        (
            "elevenlabs/scribe_v1",
            "https://api.elevenlabs.io/v1/speech-to-text",
            "xi-api-key",
            "private-key",
        ),
    ],
)
def test_multipart_provider_uses_its_own_route_and_credentials(
    model: str,
    path: str,
    key_header: str,
    key_value: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        await request.aread()
        calls.append(request)
        return httpx.Response(200, json={"text": "private-transcript"})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    provider, name = model.split("/")
    with caplog.at_level(logging.DEBUG):
        app = site(
            model,
            OPENAI_API_KEY="unrelated",
            OPENAI_BASE_URL="https://other.invalid/v1",
            **{provider.upper() + "_API_KEY": "private-key"},
        )
        selected = get_dictation_model(app)
        assert selected is not None
        assert (selected.provider, selected.model) == (provider, name)
        assert not calls
        assert selected.transcribe(b"private-audio", 2, "en") == TranscriptionResult(
            "private-transcript"
        )
    (request,) = calls
    assert str(request.url) == path
    assert request.headers[key_header] == key_value
    assert b"private-audio" in request.content
    assert name.encode() in request.content
    assert b"language" not in request.content
    for marker in ("private-transcript", "private-audio", "private-key"):
        assert marker not in caplog.text


@pytest.mark.parametrize("status", [200, 429, 307, 502])
def test_native_litellm_raw_audio_is_private_and_never_replayed(
    status: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            status,
            headers={"location": "https://other.invalid/", "x-should-retry": "true"},
            json={
                "results": {
                    "channels": [{"alternatives": [{"transcript": "private-result"}]}]
                },
                "metadata": {"duration": 1.25},
            }
            if status == 200
            else {"error": "private-error"},
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    model = get_dictation_model(site("deepgram/nova-3", DEEPGRAM_API_KEY="private-key"))
    assert model is not None
    with caplog.at_level(logging.DEBUG):
        if status == 200:
            assert model.transcribe(b"private-audio", 2) == TranscriptionResult(
                "private-result", TranscriptionUsage(audio_duration_ms=1250)
            )
        else:
            with pytest.raises(TranscriptionError) as failed:
                model.transcribe(b"private-audio", 2)
            assert failed.value.category == (
                "rate_limited" if status == 429 else "provider_unavailable"
            )
            assert failed.value.__context__ is None
    (request,) = calls
    assert request.url.host == "api.deepgram.com"
    assert request.url.path == "/v1/listen"
    assert request.url.params["model"] == "nova-3"
    assert request.headers["authorization"] == "Token private-key"
    assert request.content == b"private-audio"
    assert "private-" not in caplog.text


@pytest.mark.parametrize(
    ("model", "config"),
    [
        (
            "deepgram/nova-3",
            {
                "DEEPGRAM_API_BASE": "http://insecure.invalid",
                "DEEPGRAM_API_KEY": "example",
            },
        ),
        (
            "groq/whisper-large-v3",
            {"GROQ_API_BASE": "https://user:pw@bad.invalid", "GROQ_API_KEY": "example"},
        ),
        (
            "openai/gpt-4o",
            {"OPENAI_API_KEY": "example", "OPENAI_BASE_URL": "", "OPENAI_API_BASE": ""},
        ),
        ("unknown/asr", {"UNKNOWN_API_KEY": "example"}),
        ("anthropic/claude", {"ANTHROPIC_API_KEY": "example"}),
    ],
)
def test_unsupported_or_insecure_bindings_do_not_enable_dictation(
    model: str, config: dict
) -> None:
    assert get_dictation_model(site(model, **config)) is None


def test_gemini_uses_transcription_interactions_and_only_explicit_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "steps": [{"content": [{"type": "text", "text": "private-result"}]}],
                "usage": {
                    "total_input_tokens": 3,
                    "total_output_tokens": 0,
                    "input_tokens_by_modality": [{"modality": "audio", "tokens": 2}],
                },
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    model = get_dictation_model(
        site("gemini/gemini-3.5-transcribe", GEMINI_API_KEY="test-key")
    )
    assert model is not None
    assert model.transcribe(b"private-audio", 2) == TranscriptionResult(
        "private-result",
        TranscriptionUsage(input_tokens=3, input_audio_tokens=2, output_tokens=0),
    )
    (request,) = calls
    assert request.url.path == "/v1beta/interactions"
    assert request.headers["x-goog-api-key"] == "test-key"
    body = json.loads(request.content)
    assert body["model"] == "gemini-3.5-transcribe"
    assert base64.b64decode(body["input"][0]["data"]) == b"private-audio"


def test_azure_deployment_does_not_use_openai_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"text": "private-result"})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    model = get_dictation_model(
        site(
            "azure/speech-deployment",
            AZURE_API_KEY="azure-test",
            AZURE_API_VERSION="2024-06-01",
            AZURE_API_BASE="https://azure.invalid",
            OPENAI_API_KEY="wrong",
        )
    )
    assert model is not None
    assert model.transcribe(b"private-audio", 2) == TranscriptionResult(
        "private-result"
    )
    (request,) = calls
    assert request.url.host == "azure.invalid"
    assert (
        request.url.path == "/openai/deployments/speech-deployment/audio/transcriptions"
    )
    assert request.headers["api-key"] == "azure-test"


@pytest.mark.parametrize(
    "body",
    [{}, {"error": "private-error"}, {"text": None, "usage": {"total_tokens": 0}}],
)
def test_malformed_native_success_is_not_silence(
    monkeypatch: pytest.MonkeyPatch, body: dict
) -> None:
    async def exchange(
        _transport: httpx.AsyncHTTPTransport, _request: httpx.Request
    ) -> httpx.Response:
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    model = get_dictation_model(
        site("elevenlabs/scribe_v1", ELEVENLABS_API_KEY="example")
    )
    assert model is not None
    with pytest.raises(TranscriptionError, match="invalid_response") as failed:
        model.transcribe(b"audio", 2)
    if "usage" in body:
        assert failed.value.usage == TranscriptionUsage(total_tokens=0)

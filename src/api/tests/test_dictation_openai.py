"""Exercise the OpenAI-compatible dictation adapter through its HTTP transport."""

import logging
import wave
from io import BytesIO

import httpx
import pytest
from flask import Flask
from flaskr.api.dictation import (
    ResolvedDictationModel,
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsage,
    get_dictation_model,
    register_dictation,
)
from openai.resources.audio.transcriptions import AsyncTranscriptions


@pytest.fixture
def recording() -> bytes:
    with BytesIO() as buffer:
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x01\x00" * 4000)
        return buffer.getvalue()


def start_model(model: str) -> ResolvedDictationModel:
    app = Flask(__name__)
    app.config.update(
        DICTATION_MODEL_ID=f"openai/{model}",
        OPENAI_API_KEY="private-key",
        OPENAI_BASE_URL="https://speech.invalid/v1",
    )
    register_dictation(app)
    selected = get_dictation_model(app)
    assert selected is not None
    return selected


@pytest.mark.parametrize(
    "base_url", ["http://speech.invalid/v1", "http://127.0.0.1:8080/v1"]
)
def test_catalog_rejects_plain_http_for_openai_dictation(base_url: str) -> None:
    app = Flask(__name__)
    app.config.update(
        DICTATION_MODEL_ID="openai/gpt-transcribe",
        OPENAI_API_KEY="synthetic-key",
        OPENAI_BASE_URL=base_url,
    )

    register_dictation(app)

    assert get_dictation_model(app) is None


@pytest.mark.parametrize(
    ("model", "body", "expected"),
    [
        (
            "gpt-transcribe",
            {"text": "  speech  "},
            TranscriptionResult("  speech  "),
        ),
        ("another/model-version", {"text": ""}, TranscriptionResult("")),
        (
            "another/model-version",
            {
                "text": "speech",
                "duration": 0.5,
                "usage": {
                    "type": "tokens",
                    "input_tokens": 12,
                    "input_token_details": {"audio_tokens": 0},
                    "output_tokens": 0,
                },
            },
            TranscriptionResult(
                "speech",
                TranscriptionUsage(
                    input_tokens=12,
                    output_tokens=0,
                    input_audio_tokens=0,
                    audio_duration_ms=500,
                ),
            ),
        ),
        (
            "another/model-version",
            {"text": "speech", "usage": {"type": "duration", "seconds": 0}},
            TranscriptionResult("speech", TranscriptionUsage(audio_duration_ms=0)),
        ),
    ],
)
def test_forward_wav_and_model_once_with_only_reported_usage(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    model: str,
    body: dict,
    expected: TranscriptionResult,
) -> None:
    requests = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        await request.aread()
        requests.append(request)
        return httpx.Response(
            200, json=body, headers={"x-request-id": "private-vendor-id"}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    with caplog.at_level(logging.DEBUG):
        assert start_model(model).transcribe(recording, 4.25) == expected
    (request,) = requests
    assert request.url == "https://speech.invalid/v1/audio/transcriptions"
    assert request.headers["Authorization"] == "Bearer private-key"
    assert request.extensions["timeout"] == dict.fromkeys(
        ["connect", "read", "write", "pool"], 4.25
    )
    payload = request.read()
    assert recording in payload
    assert b'name="file"; filename="recording.wav"' in payload
    assert b"Content-Type: audio/wav" in payload
    assert f'name="model"\r\n\r\n{model}\r\n'.encode() in payload
    assert b'name="language"' not in payload
    for sensitive in (
        "private-key",
        "speech.invalid",
        "private-vendor-id",
        "recording.wav",
    ):
        assert sensitive not in caplog.text


@pytest.mark.parametrize("model", ["gpt-transcribe", "gpt-4o-transcribe", "whisper-1"])
def test_openai_detects_the_language_without_an_interface_hint(
    recording: bytes, monkeypatch: pytest.MonkeyPatch, model: str
) -> None:
    payloads = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        payloads.append(await request.aread())
        return httpx.Response(200, json={"text": "Nessun dorma"})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    result = start_model(model).transcribe(recording, 1, "en")
    assert result == TranscriptionResult("Nessun dorma")
    (payload,) = payloads
    assert b"language" not in payload


@pytest.mark.parametrize(
    ("status", "body", "category"),
    [
        (401, {"error": "sensitive"}, "authentication"),
        (403, {"error": "sensitive"}, "authentication"),
        (429, {"error": "sensitive"}, "rate_limited"),
        (408, {"error": "sensitive"}, "timeout"),
        (400, {"error": "sensitive"}, "request_rejected"),
        (503, {"error": "sensitive"}, "provider_unavailable"),
        (307, {}, "provider_unavailable"),
        (200, {"text": None}, "invalid_response"),
        (200, {"text": 42}, "invalid_response"),
        (200, {"usage": {}}, "invalid_response"),
        (200, ["sensitive"], "invalid_response"),
    ],
)
def test_failures_are_categorized_without_replaying_or_retaining_vendor_data(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status: int,
    body: dict | list,
    category: str,
) -> None:
    requests = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        await request.aread()
        requests.append(request)
        return httpx.Response(
            status,
            json=body,
            headers={
                "Location": "https://other-vendor.invalid/audio",
                "x-should-retry": "true",
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    with caplog.at_level(logging.DEBUG), pytest.raises(TranscriptionError) as caught:
        start_model("another/model-version").transcribe(recording, 1)
    error = caught.value
    assert str(error) == error.category == category
    assert error.usage is None
    assert error.__context__ is None
    assert len(requests) == 1
    assert "sensitive" not in caplog.text
    assert "other-vendor.invalid" not in caplog.text


@pytest.mark.parametrize(
    ("failure", "category"),
    [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "connection")],
)
def test_transport_failure_is_categorized_and_never_replayed(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    failure: type[Exception],
    category: str,
) -> None:
    requests = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        await request.aread()
        requests.append(request)
        message = "sensitive"
        raise failure(message)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    with pytest.raises(TranscriptionError) as caught:
        start_model("gpt-transcribe").transcribe(recording, 1)
    assert str(caught.value) == category
    assert caught.value.__context__ is None
    assert len(requests) == 1


def test_unexpected_sdk_failure_exposes_only_the_unknown_category(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail(*_args: object, **_kwargs: object) -> None:
        message = "private SDK diagnostics"
        raise RuntimeError(message)

    monkeypatch.setattr(AsyncTranscriptions, "create", fail)
    with pytest.raises(TranscriptionError) as caught:
        start_model("gpt-transcribe").transcribe(recording, 1)
    assert str(caught.value) == "unknown"
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    ("status", "category"), [(200, "invalid_response"), (429, "rate_limited")]
)
def test_failed_transcription_keeps_genuinely_reported_usage(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    category: str,
) -> None:
    async def exchange(
        _transport: httpx.AsyncHTTPTransport, _request: httpx.Request
    ) -> httpx.Response:
        return httpx.Response(
            status,
            json={
                "error": "sensitive",
                "usage": {"type": "tokens", "total_tokens": 0},
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    with pytest.raises(TranscriptionError) as caught:
        start_model("gpt-transcribe").transcribe(recording, 1)
    assert str(caught.value) == category
    assert caught.value.usage == TranscriptionUsage(total_tokens=0)

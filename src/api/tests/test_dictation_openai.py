"""Exercise the OpenAI-compatible dictation adapter through its HTTP transport."""

import logging
import wave
from io import BytesIO

import httpx
import pytest
from flask import Flask
from flaskr.api.dictation import (
    DictationCatalog,
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsage,
    get_dictation_catalog,
    register_dictation_catalog,
)
from openai.resources.audio.transcriptions import AsyncTranscriptions


@pytest.fixture
def recording() -> bytes:
    with BytesIO() as buffer:
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x01\x00" * 4000)
        return buffer.getvalue()


@pytest.fixture
def catalog() -> DictationCatalog:
    app = Flask(__name__)
    app.config.update(
        DICTATION_ENABLED=True,
        DICTATION_MODEL_1_ID="openai/gpt-transcribe",
        DICTATION_MODEL_6_ID="openai/another/model-version",
        OPENAI_API_KEY="private-key",
        OPENAI_BASE_URL="https://speech.invalid/v1",
    )
    register_dictation_catalog(app)
    return get_dictation_catalog(app)


@pytest.mark.parametrize(
    "base_url", ["http://speech.invalid/v1", "http://127.0.0.1:8080/v1"]
)
def test_catalog_rejects_plain_http_for_openai_dictation(base_url: str) -> None:
    app = Flask(__name__)
    app.config.update(
        DICTATION_ENABLED=True,
        DICTATION_MODEL_1_ID="openai/gpt-transcribe",
        OPENAI_API_KEY="synthetic-key",
        OPENAI_BASE_URL=base_url,
    )

    register_dictation_catalog(app)

    catalog = get_dictation_catalog(app)
    assert catalog.enabled
    assert not catalog.ready
    assert catalog.options()[0]["available"] is False
    assert catalog.resolve("1").model is None


@pytest.mark.parametrize(
    ("slot", "model", "body", "expected"),
    [
        (
            "1",
            "gpt-transcribe",
            {"text": "  speech  "},
            TranscriptionResult("  speech  "),
        ),
        ("6", "another/model-version", {"text": ""}, TranscriptionResult("")),
        (
            "6",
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
            "6",
            "another/model-version",
            {"text": "speech", "usage": {"type": "duration", "seconds": 0}},
            TranscriptionResult("speech", TranscriptionUsage(audio_duration_ms=0)),
        ),
    ],
)
def test_forward_wav_and_model_once_with_only_reported_usage(
    catalog: DictationCatalog,
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    slot: str,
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
        assert catalog.resolve(slot).model.transcribe(recording, 4.25) == expected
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
    catalog: DictationCatalog,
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
        catalog.resolve("6").model.transcribe(recording, 1)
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
    catalog: DictationCatalog,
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
        catalog.resolve("1").model.transcribe(recording, 1)
    assert str(caught.value) == category
    assert caught.value.__context__ is None
    assert len(requests) == 1


def test_unexpected_sdk_failure_exposes_only_the_unknown_category(
    catalog: DictationCatalog,
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail(*_args: object, **_kwargs: object) -> None:
        message = "private SDK diagnostics"
        raise RuntimeError(message)

    monkeypatch.setattr(AsyncTranscriptions, "create", fail)
    with pytest.raises(TranscriptionError) as caught:
        catalog.resolve("1").model.transcribe(recording, 1)
    assert str(caught.value) == "unknown"
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    ("status", "category"), [(200, "invalid_response"), (429, "rate_limited")]
)
def test_failed_transcription_keeps_genuinely_reported_usage(
    catalog: DictationCatalog,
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
        catalog.resolve("1").model.transcribe(recording, 1)
    assert str(caught.value) == category
    assert caught.value.usage == TranscriptionUsage(total_tokens=0)

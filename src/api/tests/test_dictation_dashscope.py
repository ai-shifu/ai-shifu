"""Exercise DashScope dictation through catalog selection and its HTTP transport."""

import base64
import json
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


@pytest.fixture
def recording(request: pytest.FixtureRequest) -> bytes:
    samples = getattr(request, "param", 4000)
    with BytesIO() as buffer:
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\xfb\xff" * samples)
        return buffer.getvalue()


def start_catalog(**settings: object) -> DictationCatalog:
    app = Flask(__name__)
    app.config.update(
        DICTATION_ENABLED=True,
        DICTATION_MODEL_1_ID="openai/gpt-transcribe",
        OPENAI_API_KEY="openai-test-key",
        DICTATION_MODEL_7_ID="dashscope/qwen-audio-3.1-asr-flash",
        DASHSCOPE_API_KEY="dashscope-test-key",
        DASHSCOPE_WORKSPACE_ID="beijing-test",
        DASHSCOPE_API_BASE="https://text.invalid/v1",
    )
    app.config.update(settings)
    register_dictation_catalog(app)
    return get_dictation_catalog(app)


@pytest.mark.parametrize("recording", [4000, 4001, 4002, 1_920_000], indirect=True)
def test_configured_qwen_slot_sends_one_wav_and_returns_the_full_transcript(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    requests = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        await request.aread()
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "output": {
                    "text": "The first sentence. The second sentence.",
                    "sentence": {"text": "The second sentence."},
                },
                "usage": {
                    "duration": 2,
                    "input_tokens": 8,
                    "output_tokens": 0,
                    "total_tokens": 8,
                    "processing_time": 123,
                },
                "request_id": "private-vendor-id",
                "model": "private-vendor-model",
            },
            headers={"x-request-id": "private-vendor-response-header"},
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    catalog = start_catalog()
    assert catalog.options()[1]["available"] is True
    assert requests == []
    selected = catalog.resolve("7")
    assert selected.index == "7"
    assert not selected.fallback
    assert selected.model.provider == "dashscope"
    with caplog.at_level(logging.DEBUG):
        assert selected.model.transcribe(recording, 4.25) == TranscriptionResult(
            "The first sentence. The second sentence.",
            TranscriptionUsage(
                input_tokens=8,
                output_tokens=0,
                total_tokens=8,
                audio_duration_ms=2000,
            ),
        )

    (request,) = requests
    assert request.url == (
        "https://beijing-test.cn-beijing.maas.aliyuncs.com"
        "/api/v1/services/aigc/multimodal-generation/generation"
    )
    assert request.method == "POST"
    assert request.headers["Authorization"] == "Bearer dashscope-test-key"
    assert request.headers["X-DashScope-SSE"] == "disable"
    assert request.extensions["timeout"] == dict.fromkeys(
        ["connect", "read", "write", "pool"], 4.25
    )
    assert request.headers["Content-Type"] == "application/json"
    assert int(request.headers["Content-Length"]) == len(request.content)
    body = json.loads(request.content)
    assert body["model"] == "qwen-audio-3.1-asr-flash"
    assert body["parameters"] == {"format": "wav", "sample_rate": "16000"}
    (message,) = body["input"]["messages"]
    assert message["role"] == "user"
    (audio,) = message["content"]
    assert audio["type"] == "input_audio"
    media_type, _, data = audio["input_audio"]["data"].partition(",")
    assert media_type == "data:audio/wav;base64"
    assert base64.b64decode(data, validate=True) == recording
    for private in (
        data,
        "dashscope-test-key",
        "private-vendor-id",
        "private-vendor-response-header",
        "private-vendor-model",
        "The first sentence.",
        "beijing-test",
    ):
        assert private not in caplog.text


def test_qwen_no_words_is_an_empty_transcript(
    recording: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(
            400,
            json={
                "code": "CLIENT_ERROR",
                "message": "ASR_RESPONSE_HAVE_NO_WORDS",
                "usage": {"input_tokens": 0, "duration": 0},
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    assert start_catalog().resolve("7").model.transcribe(
        recording, 30
    ) == TranscriptionResult(
        "", TranscriptionUsage(input_tokens=0, audio_duration_ms=0)
    )
    assert calls == ["beijing-test.cn-beijing.maas.aliyuncs.com"]


@pytest.mark.parametrize(
    ("status", "category"),
    [
        (401, "authentication"),
        (403, "authentication"),
        (429, "rate_limited"),
        (408, "timeout"),
        (504, "timeout"),
        (400, "request_rejected"),
        (500, "provider_unavailable"),
        (307, "provider_unavailable"),
    ],
)
def test_dashscope_status_failures_are_sanitized_and_never_replayed(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status: int,
    category: str,
) -> None:
    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(
            status,
            json={
                "code": "CLIENT_ERROR",
                "message": "private-vendor-body",
                "request_id": "private-vendor-id",
                "usage": {
                    "input_tokens": 12,
                    "output_tokens": False,
                    "total_tokens": -1,
                    "duration": "2",
                },
            },
            headers={"Location": "https://private-redirect.invalid"},
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    with caplog.at_level(logging.DEBUG), pytest.raises(TranscriptionError) as raised:
        start_catalog().resolve("7").model.transcribe(recording, 30)
    assert raised.value.category == category
    assert raised.value.usage == TranscriptionUsage(input_tokens=12)
    assert str(raised.value) == category
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert "private-" not in caplog.text
    assert "beijing-test" not in caplog.text
    assert calls == ["beijing-test.cn-beijing.maas.aliyuncs.com"]


@pytest.mark.parametrize(
    ("content", "usage"),
    [
        (b"not JSON", None),
        (b"null", None),
        (b"[]", None),
        (b'{"output": {"sentence": {"text": "private sentence"}}}', None),
        (
            b'{"output": {"text": []}, "usage": {"output_tokens": 0}}',
            TranscriptionUsage(output_tokens=0),
        ),
        (b'{"output": null}', None),
    ],
)
def test_dashscope_malformed_success_is_a_failure_and_retains_reported_usage(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    content: bytes,
    usage: TranscriptionUsage | None,
) -> None:
    calls = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(200, content=content)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    with pytest.raises(TranscriptionError, match=r"^invalid_response$") as raised:
        start_catalog().resolve("7").model.transcribe(recording, 30)
    assert raised.value.usage == usage
    assert raised.value.__context__ is None
    assert calls == ["beijing-test.cn-beijing.maas.aliyuncs.com"]


@pytest.mark.parametrize(
    ("network_error", "category"),
    [
        (httpx.ReadTimeout, "timeout"),
        (httpx.ConnectError, "connection"),
        (RuntimeError, "unknown"),
    ],
)
def test_dashscope_transport_failure_is_sanitized_and_never_replayed(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    network_error: type[Exception],
    category: str,
) -> None:
    requests = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        requests.append(request.url.host)
        message = "private recording information"
        raise network_error(message)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    with pytest.raises(TranscriptionError) as raised:
        start_catalog().resolve("7").model.transcribe(recording, 30)
    assert str(raised.value) == category
    assert raised.value.usage is None
    assert raised.value.__context__ is None
    assert requests == ["beijing-test.cn-beijing.maas.aliyuncs.com"]


@pytest.mark.parametrize(
    "settings",
    [
        {"DASHSCOPE_API_KEY": ""},
        {"DASHSCOPE_API_KEY": "malformed\nkey"},
        {"DASHSCOPE_API_KEY": "contains space"},
        {"DASHSCOPE_WORKSPACE_ID": ""},
        {"DASHSCOPE_WORKSPACE_ID": "https://workspace.invalid"},
        {"DASHSCOPE_WORKSPACE_ID": "workspace.invalid"},
        {"DASHSCOPE_WORKSPACE_ID": "workspace/path"},
        {"DASHSCOPE_WORKSPACE_ID": "workspace:443"},
        {"DASHSCOPE_WORKSPACE_ID": "-workspace"},
        {"DASHSCOPE_WORKSPACE_ID": "workspace-"},
        {"DASHSCOPE_WORKSPACE_ID": "w" * 64},
    ],
)
def test_unusable_dashscope_binding_does_not_invoke_or_fall_back(
    settings: dict[str, str],
) -> None:
    catalog = start_catalog(**settings)
    assert catalog.ready
    assert catalog.options()[1]["available"] is False
    selected = catalog.resolve("7")
    assert selected.index == "7"
    assert not selected.fallback
    assert selected.model is None
    assert catalog.resolve("1").model.provider == "openai"

    default_catalog = start_catalog(
        DICTATION_MODEL_1_ID="dashscope/qwen-audio-3.1-asr-flash",
        DICTATION_MODEL_7_ID="openai/gpt-transcribe",
        **settings,
    )
    assert not default_catalog.ready
    assert default_catalog.resolve("7").model is None


def test_dashscope_slot_can_be_replaced_by_configuration_alone(
    recording: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    models = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        models.append(json.loads(request.content)["model"])
        return httpx.Response(
            200,
            json={
                "output": {"text": "Another transcript."},
                "duration": 456,
                "processing_time": 789,
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    for catalog in (
        start_catalog(),
        start_catalog(DICTATION_MODEL_7_ID="dashscope/compatible/replacement"),
        start_catalog(DICTATION_MODEL_7_ID='dashscope/compatible/"v2"\\{wav}/é'),
        start_catalog(DICTATION_MODEL_7_ID='dashscope/compatible/"data":""'),
    ):
        selected = catalog.resolve("7")
        assert selected.index == "7"
        assert not selected.fallback
        assert selected.model.provider == "dashscope"
        assert selected.model.transcribe(recording, 30) == TranscriptionResult(
            "Another transcript."
        )
    assert models == [
        "qwen-audio-3.1-asr-flash",
        "compatible/replacement",
        'compatible/"v2"\\{wav}/é',
        'compatible/"data":""',
    ]

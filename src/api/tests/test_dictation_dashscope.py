"""Exercise DashScope dictation through the site binding and its HTTP transport."""

import base64
import json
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


@pytest.fixture
def recording() -> bytes:
    with BytesIO() as buffer:
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x01\x00" * 4000)
        return buffer.getvalue()


def start_model(**settings: object) -> ResolvedDictationModel | None:
    app = Flask(__name__)
    app.config.update(
        DICTATION_MODEL_ID="dashscope/qwen-audio-3.1-asr-flash",
        DASHSCOPE_API_KEY="dashscope-test-key",
    )
    app.config.update(settings)
    register_dictation(app)
    return get_dictation_model(app)


@pytest.mark.parametrize(
    ("settings", "expected_host"),
    [
        ({}, "dashscope.aliyuncs.com"),
        ({"DASHSCOPE_API_BASE": "   "}, "dashscope.aliyuncs.com"),
        (
            {"DASHSCOPE_API_BASE": "https://dashscope.aliyuncs.com/compatible-mode/v1"},
            "dashscope.aliyuncs.com",
        ),
        (
            {"DASHSCOPE_API_BASE": "https://dashscope-intl.aliyuncs.com/api/v1/"},
            "dashscope-intl.aliyuncs.com",
        ),
        (
            {
                "DASHSCOPE_API_BASE": "https://beijing-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/"
            },
            "beijing-test.cn-beijing.maas.aliyuncs.com",
        ),
        (
            {"DASHSCOPE_API_BASE": "https://dashscope.aliyuncs.com/apps/anthropic"},
            "dashscope.aliyuncs.com",
        ),
        (
            {"DASHSCOPE_API_BASE": "https://test.ap-southeast-1.maas.aliyuncs.com:443"},
            "test.ap-southeast-1.maas.aliyuncs.com",
        ),
        (
            {
                "QWEN_API_URL": "https://test.eu-central-1.maas.aliyuncs.com/compatible-mode/v1"
            },
            "test.eu-central-1.maas.aliyuncs.com",
        ),
        (
            {
                "DASHSCOPE_API_BASE": "https://dashscope-intl.aliyuncs.com/",
                "QWEN_API_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            },
            "dashscope-intl.aliyuncs.com",
        ),
    ],
)
def test_configured_qwen_model_sends_one_wav_and_returns_the_full_transcript(
    settings: dict[str, str],
    expected_host: str,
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
    selected = start_model(**settings)
    assert selected is not None
    assert selected.provider == "dashscope"
    assert requests == []
    with caplog.at_level(logging.DEBUG):
        assert selected.transcribe(recording, 4.25) == TranscriptionResult(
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
        f"https://{expected_host}/api/v1/services/aigc/multimodal-generation/generation"
    )
    assert request.method == "POST"
    assert "X-DashScope-Workspace" not in request.headers
    assert request.headers["Authorization"] == "Bearer dashscope-test-key"
    assert request.headers["X-DashScope-SSE"] == "disable"
    assert request.extensions["timeout"] == dict.fromkeys(
        ["connect", "read", "write", "pool"], 4.25
    )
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
        expected_host,
    ):
        assert private not in caplog.text


@pytest.mark.parametrize(
    ("language", "hint"),
    [
        ("en", {"language_hints": ["en"]}),
        ("zh", {"language_hints": ["zh"]}),
        ("ur", {}),
        (None, {}),
    ],
)
def test_interface_language_is_hinted_only_when_qwen_accepts_it(
    recording: bytes,
    monkeypatch: pytest.MonkeyPatch,
    language: str | None,
    hint: dict,
) -> None:
    parameters = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        parameters.append(json.loads(request.content)["parameters"])
        return httpx.Response(200, json={"output": {"text": "Nessun dorma"}})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    result = start_model().transcribe(recording, 30, language)
    assert result == TranscriptionResult("Nessun dorma")
    assert parameters == [{"format": "wav", "sample_rate": "16000", **hint}]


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
    assert start_model().transcribe(recording, 30) == TranscriptionResult(
        "", TranscriptionUsage(input_tokens=0, audio_duration_ms=0)
    )
    assert calls == ["dashscope.aliyuncs.com"]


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
        start_model().transcribe(recording, 30)
    assert raised.value.category == category
    assert raised.value.usage == TranscriptionUsage(input_tokens=12)
    assert str(raised.value) == category
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert "private-" not in caplog.text
    assert "dashscope.aliyuncs.com" not in caplog.text
    assert calls == ["dashscope.aliyuncs.com"]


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
        start_model().transcribe(recording, 30)
    assert raised.value.usage == usage
    assert raised.value.__context__ is None
    assert calls == ["dashscope.aliyuncs.com"]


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
        start_model().transcribe(recording, 30)
    assert str(raised.value) == category
    assert raised.value.usage is None
    assert raised.value.__context__ is None
    assert requests == ["dashscope.aliyuncs.com"]


@pytest.mark.parametrize(
    "settings",
    [
        {"DASHSCOPE_API_KEY": ""},
        {"DASHSCOPE_API_KEY": "malformed\nkey"},
        {"DASHSCOPE_API_KEY": "contains space"},
        {"QWEN_API_URL": "https://["},
        {"DASHSCOPE_API_BASE": "http://dashscope.aliyuncs.com/compatible-mode/v1"},
        {"DASHSCOPE_API_BASE": "dashscope.aliyuncs.com"},
        {"DASHSCOPE_API_BASE": "https://dashscope.aliyuncs.com:8443"},
        {"DASHSCOPE_API_BASE": "https://user:pass@dashscope.aliyuncs.com"},
        {"DASHSCOPE_API_BASE": "https://dashscope.aliyuncs.com/api/v1?token=x"},
        {"DASHSCOPE_API_BASE": "https://dashscope.aliyuncs.com/#fragment"},
        {
            "DASHSCOPE_API_BASE": "https://dashscope.aliyuncs.com/tenant/compatible-mode/v1"
        },
        {
            "DASHSCOPE_API_BASE": "https://text.invalid/compatible-mode/v1",
            "QWEN_API_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        },
        {"DASHSCOPE_API_BASE": "https://dashscope.aliyuncs.com.invalid"},
        {"DASHSCOPE_API_BASE": "https://test.cn-beijing.maas.aliyuncs.com.invalid"},
        {"DASHSCOPE_API_BASE": "https://-workspace.cn-beijing.maas.aliyuncs.com"},
        {"DASHSCOPE_API_BASE": "https://workspace..maas.aliyuncs.com"},
        {"DASHSCOPE_API_BASE": "https://token-plan.cn-beijing.maas.aliyuncs.com"},
        {"DASHSCOPE_API_BASE": "https://" + "w" * 64 + ".cn-beijing.maas.aliyuncs.com"},
    ],
)
def test_unusable_dashscope_binding_does_not_invoke_or_fall_back(
    settings: dict[str, str],
) -> None:
    assert start_model(**settings) is None


def test_dashscope_model_can_be_replaced_by_configuration_alone(
    recording: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    models = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        models.append(json.loads(request.content)["model"])
        assert request.url.host == "dashscope.aliyuncs.com"
        return httpx.Response(
            200,
            json={
                "output": {"text": "Another transcript."},
                "duration": 456,
                "processing_time": 789,
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    for selected in (
        start_model(DICTATION_MODEL_ID="dashscope/qwen-audio-3.0-asr-flash"),
        start_model(DICTATION_MODEL_ID="dashscope/compatible/replacement"),
    ):
        assert selected.provider == "dashscope"
        assert selected.transcribe(recording, 30) == TranscriptionResult(
            "Another transcript."
        )
    assert models == ["qwen-audio-3.0-asr-flash", "compatible/replacement"]


def test_qwen_audio_four_returns_the_top_level_transcript(
    monkeypatch: pytest.MonkeyPatch, recording: bytes
) -> None:
    requests = []

    async def exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "text": "Two sentences.",
                "sentence": {"text": "sentences."},
                "usage": {"duration": 2, "output_tokens": 0},
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", exchange)
    model = start_model(DICTATION_MODEL_ID="dashscope/qwen-audio-4-asr")
    assert model.transcribe(recording, 3) == TranscriptionResult(
        "Two sentences.", TranscriptionUsage(audio_duration_ms=2000, output_tokens=0)
    )
    (request,) = requests
    assert json.loads(request.content)["model"] == "qwen-audio-4-asr"
    assert request.url.host == "dashscope.aliyuncs.com"
    assert request.url.path.endswith("/multimodal-generation/generation")

"""Verify both transcription transports stop a trickling response on deadline."""

import asyncio
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from flaskr.api.dictation import Transcriber, TranscriptionError
from flaskr.api.dictation.contracts import ConfigReader
from flaskr.api.dictation.dashscope import bind_dashscope
from flaskr.api.dictation.litellm_adapter import bind_litellm


@pytest.mark.parametrize("bind", [bind_litellm, bind_dashscope])
def test_absolute_deadline_closes_a_response_that_keeps_producing_bytes(
    bind: Callable[[ConfigReader, str], Transcriber | None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispatched = []
    closed = []
    # Leave room for first-use SDK initialization. The response still takes
    # twice the entire deadline even when dispatch is instantaneous.
    timeout = 1.0
    interval = timeout / 10
    chunks = [b" "] * 20 + [b'{"text":"late","output":{"text":"late"}}']

    class AsyncBody(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for chunk in chunks:
                await asyncio.sleep(interval)
                yield chunk

        async def aclose(self) -> None:
            closed.append(True)

    async def async_exchange(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        dispatched.append(request.url)
        return httpx.Response(200, stream=AsyncBody())

    monkeypatch.setattr(
        httpx.AsyncHTTPTransport, "handle_async_request", async_exchange
    )
    config = {
        "OPENAI_API_KEY": "synthetic-key",
        "OPENAI_BASE_URL": "https://speech.invalid/v1",
        "DASHSCOPE_API_KEY": "synthetic-key",
    }
    transcribe = bind(
        config.get,
        "openai/synthetic-model" if bind is bind_litellm else "synthetic-model",
    )
    assert transcribe is not None

    with pytest.raises(TranscriptionError, match=r"^timeout$"):
        transcribe(b"synthetic recording", timeout)

    assert len(dispatched) == 1
    assert closed == [True]

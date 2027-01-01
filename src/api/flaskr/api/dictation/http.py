"""Keep HTTP request details out of diagnostics during transcription."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from .contracts import (
    Transcriber,
    TranscriptionError,
    TranscriptionErrorCategory,
    TranscriptionResult,
)

_private_call = ContextVar("dictation_http_call", default=False)


def _allow_http_log(_record: logging.LogRecord) -> bool:
    return not _private_call.get()


for _name in (
    "LiteLLM",
    "openai._base_client",
    "openai._legacy_response",
    "openai._response",
    "httpx",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "httpcore.socks",
):
    logging.getLogger(_name).addFilter(_allow_http_log)


@contextmanager
def private_http_exchange() -> Iterator[None]:
    """Suppress SDK and transport diagnostics that can contain sensitive data."""
    token = _private_call.set(True)
    try:
        yield
    finally:
        _private_call.reset(token)


def status_category(status: int) -> TranscriptionErrorCategory:
    """Classify a failed HTTP exchange without exposing its contents."""
    if status in {401, 403}:
        return "authentication"
    if status in {408, 504}:
        return "timeout"
    if status == 429:
        return "rate_limited"
    if 400 <= status < 500:
        return "request_rejected"
    return "provider_unavailable"


def deadline_transcriber(
    exchange: Callable[
        [bytes, float, str | None],
        Awaitable[TranscriptionResult | TranscriptionError],
    ],
) -> Transcriber:
    """Stop one async HTTP exchange at its deadline before raising a safe error."""

    def transcribe(
        wav: bytes, timeout: float, language: str | None = None
    ) -> TranscriptionResult:
        loop = asyncio.new_event_loop()
        deadline = loop.time() + timeout

        async def run_exchange() -> TranscriptionResult | TranscriptionError:
            async with asyncio.timeout_at(deadline):
                return await exchange(wav, timeout, language)

        try:
            try:
                result = loop.run_until_complete(run_exchange())
            except TimeoutError:
                result = TranscriptionError("timeout")
        finally:
            # DNS can keep running in a resolver thread after cancellation.
            # Closing this per-invocation loop does not wait for that thread.
            loop.close()
        if isinstance(result, TranscriptionError):
            # The SDK and its sensitive traceback are out of scope.
            del wav
            raise result
        return result

    return transcribe

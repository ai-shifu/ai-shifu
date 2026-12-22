"""Keep HTTP request details out of diagnostics during transcription."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from .contracts import TranscriptionErrorCategory

_private_call = ContextVar("dictation_http_call", default=False)


def _allow_http_log(_record: logging.LogRecord) -> bool:
    return not _private_call.get()


for _name in (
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

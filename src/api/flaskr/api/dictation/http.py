"""Private, deadline-bound HTTP exchanges for transcription."""

import asyncio
import logging
import os
import ssl
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from typing import NamedTuple

import certifi
import httpx

from .contracts import (
    Transcriber,
    TranscriptionError,
    TranscriptionErrorCategory,
    TranscriptionResult,
)

_private_call = ContextVar("dictation_http_call", default=False)


class _BundleRevision(NamedTuple):
    path: Path
    device: int
    inode: int
    mtime_ns: int
    ctime_ns: int


@lru_cache(maxsize=1)
def _idle_contexts(_revision: _BundleRevision) -> deque[ssl.SSLContext]:
    return deque()


def _trust_pool() -> deque[ssl.SSLContext]:
    cafile = os.getenv("SSL_CERT_FILE")
    if (not cafile and os.getenv("SSL_CERT_DIR")) or os.getenv("SSLKEYLOGFILE"):
        # Directory trust is lazy. A TLS key log belongs to its current file.
        return deque()
    bundle = Path(cafile or certifi.where())
    info = bundle.stat()
    revision = _BundleRevision(
        bundle, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns
    )
    return _idle_contexts(revision)


@asynccontextmanager
async def transcription_client() -> AsyncIterator[httpx.AsyncClient]:
    """Reuse CA parsing while keeping connections, cookies and credentials local."""
    # HTTPcore sets ALPN on the context, so each concurrent call needs its own.
    pool = _trust_pool()
    try:
        context = pool.pop()
    except IndexError:
        context = httpx.create_ssl_context()
    try:
        async with httpx.AsyncClient(verify=context, follow_redirects=False) as client:
            yield client
    finally:
        pool.append(context)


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


def _preload_optional_modules(modules: tuple[str, ...]) -> None:
    for module in (*modules, "httpcore", "anyio._backends._asyncio"):
        with suppress(Exception):
            import_module(module)


def deadline_transcriber(
    exchange: Callable[
        [bytes, float], Awaitable[TranscriptionResult | TranscriptionError]
    ],
    *,
    preload: tuple[str, ...] = (),
) -> Transcriber:
    """Stop one async HTTP exchange at its deadline before raising a safe error."""
    _preload_optional_modules(preload)

    def transcribe(wav: bytes, timeout: float) -> TranscriptionResult:
        loop = asyncio.new_event_loop()
        deadline = loop.time() + timeout

        async def run_exchange() -> TranscriptionResult | TranscriptionError:
            async with asyncio.timeout_at(deadline):
                return await exchange(wav, timeout)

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

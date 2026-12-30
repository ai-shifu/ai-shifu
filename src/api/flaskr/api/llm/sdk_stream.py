"""Request-local streaming helpers for the pinned LiteLLM SDK.

Use the SDK's own transport, SSE decoder, model adapters and finalizer.
Only touch iterators owned by this request. Other SDK versions, custom
streams and callback pipelines work without these optimizations.
"""

from __future__ import annotations

import asyncio
from contextlib import aclosing, suppress
from functools import cache
from types import SimpleNamespace
from typing import TYPE_CHECKING
from weakref import WeakMethod

import httpx
import httpx2
import litellm

from .buffered_usage import buffered_usage
from .ready_text import JsonLines, join_ready_text

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.types.utils import ModelResponse, ModelResponseStream, Usage

    from .ready_text import Frame


_MAX_LINES = 384
_MAX_CHARS = 64 * 1024
# Keep small packets inline. Larger bursts can require many JSON decodes
# or a large payload even when there are only a few lines.
_INLINE_LINES = 32
_INLINE_CHARS = 16 * 1024
_BURST_SECONDS = 0.002
_CALLBACKS = (
    "callbacks",
    "input_callback",
    "success_callback",
    "failure_callback",
    "_async_input_callback",
    "_async_success_callback",
    "_async_failure_callback",
)
_CACHE_MARKERS = {"input_callback", "success_callback", "_async_success_callback"}
_SYNC_OPTIONS = frozenset(
    (*_CALLBACKS, "client", "logger_fn", "litellm_logging_obj", "caching", "cache")
)


@cache
def _sdk_types() -> tuple | None:
    """Opt in only for the versions and source interfaces we exercise."""
    try:
        from litellm._version import version
        from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
        from litellm.llms.custom_httpx.sse_lines import aiter_sse_lines
        from openai._streaming import SSEDecoder

        if version == "1.115.1":
            return CustomStreamWrapper, aiter_sse_lines, SSEDecoder
    except ImportError:
        return None
    return None


def sdk_owned_async_client(client: object) -> bool:
    """Recognize the module alias that LiteLLM creates in its own client pool."""
    cache = vars(litellm).get("in_memory_llm_clients_cache")
    closer = getattr(cache, "evicted_client_closer", None)
    owned = getattr(closer, "_is_owned", None)
    return (
        getattr(client, "client_alias", None) == "module level aclient"
        and callable(owned)
        and owned(client) is True
    )


def _custom_client() -> bool:
    # Read the module dictionary so this check never creates a transport.
    state = vars(litellm)
    if (
        state.get("client_session") is not None
        or state.get("aclient_session") is not None
    ):
        return True
    sync = state.get("module_level_client")
    if sync is not None:
        from litellm.llms.custom_httpx.http_handler import HTTPHandler

        # The same handler can wrap a caller's transport. Reading its client
        # property here could recreate a closed SDK connection pool.
        if (
            type(sync) is not HTTPHandler
            or getattr(sync, "_owns_client", None) is not True
        ):
            return True
    client = state.get("module_level_aclient")
    return client is not None and not sdk_owned_async_client(client)


def standard_sdk(*options: dict) -> bool:
    """Limit stream optimizations to the tested SDK without custom hooks."""
    if (
        not _sdk_types()
        or any(not _SYNC_OPTIONS.isdisjoint(params) for params in options)
        or litellm.cache is not None
        or litellm.post_call_rules
        or litellm.pre_call_rules
        or litellm.custom_provider_map
        or _custom_client()
    ):
        return False
    # Some SDK clients install a "cache" marker for internal caches. With
    # the completion cache off there is no callback observing these frames.
    for key in _CALLBACKS:
        hooks = getattr(litellm, key, None)
        if hooks and not (key in _CACHE_MARKERS and hooks == ["cache"]):
            return False
    return True


def _can_optimize(stream: CustomStreamWrapper) -> bool:
    sdk = _sdk_types()
    if not sdk or type(stream) is not sdk[0] or not standard_sdk():
        return False
    if litellm.REPEATED_STREAMING_CHUNK_LIMIT <= 1:
        return False
    log = getattr(stream, "logging_obj", None)
    return not (
        not hasattr(log, "__dict__")
        or stream.is_mock
        or getattr(stream, "drains_upstream_on_disconnect", False)
        or getattr(log, "_on_deferred_stream_complete", None)
        or any(
            v
            for k, v in vars(log).items()
            if k.startswith("dynamic_") and "callback" in k
        )
    )


def after_sdk_close(stream: object) -> None:
    """Disarm the pinned SDK's abandoned-stream fallback after explicit close."""
    sdk = _sdk_types()
    if not sdk or type(stream) is not sdk[0] or not getattr(stream, "_closed", False):
        return
    from litellm.litellm_core_utils.litellm_logging import Logging

    # close/aclose restored the consumer's trace and session. A traceback can
    # retain the wrapper until cyclic GC in a different request, even in
    # the middle of another ContextVar.set on CPython 3.11. LiteLLM 1.115.1
    # would set both variables again when the IDs match (including "").
    # Only __del__ requests guarded=True. Keep explicit restores working
    # without changing a potentially shared logger or retaining the stream.
    name = "_restore_consumer_correlation_context"
    if type(getattr(stream, "logging_obj", None)) is not Logging or name in vars(
        stream
    ):
        return
    original = getattr(stream, name, None)
    if getattr(original, "__self__", None) is not stream:
        return
    restore = WeakMethod(original)

    def explicit_restore(*, guarded: bool = False) -> None:
        if not guarded and (method := restore()) is not None:
            method()

    vars(stream)[name] = explicit_restore


def _http_response(adapter: object) -> httpx.Response | httpx2.Response | None:
    # Some iterators do not forward aclose to the underlying response.
    for obj in (adapter, getattr(adapter, "streaming_response", None)):
        for name in ("response", "http_response", "_response"):
            response = getattr(obj, name, None)
            if isinstance(response, (httpx.Response, httpx2.Response)):
                return response
    return None


def _standard_body(response: httpx.Response | httpx2.Response) -> bool:
    """Keep custom transports on the task that opened their response."""
    body = response.stream
    if type(body) in (httpx.ByteStream, httpx2.ByteStream):
        return True
    try:
        from httpx._client import BoundAsyncStream
        from httpx._transports.default import AsyncResponseStream
        from httpx2._client import BoundAsyncStream as BoundAsyncStream2
        from httpx2._transports.default import (
            AsyncResponseStream as AsyncResponseStream2,
        )
        from litellm.llms.custom_httpx.aiohttp_transport import AiohttpResponseStream
    except ImportError:
        return False
    # Both clients bind the response even for a caller-supplied transport.
    return type(body) in (BoundAsyncStream, BoundAsyncStream2) and type(
        getattr(body, "_stream", None)
    ) in (AsyncResponseStream, AsyncResponseStream2, AiohttpResponseStream)


class _ReadAhead:
    """Read until the SDK's decoded event source would block, with bounded space.

    Only the raw event iterator runs on the helper task. The SDK keeps its
    original task for conversion, hooks, usage, errors and teardown.
    """

    def __init__(self) -> None:
        self.enabled = False
        self.join: Callable[[list[Frame]], list[Frame]] = join_ready_text
        self._pending: list[Frame] = []
        self._pending_chars = 0
        self._ready = asyncio.Event()
        self._space = asyncio.Event()
        self._output: AsyncGenerator[Frame, None] | None = None
        self._response: httpx.Response | httpx2.Response | None = None

    async def _read(self, source: AsyncGenerator[Frame, None]) -> None:
        terminal = False
        try:
            async with aclosing(source):
                async for frame in source:
                    # A decoder can flush a final line after HTTP cleanup.
                    # A stopped consumer will never make space for that line.
                    if self._output is None:
                        break
                    if not self._pending:
                        self._ready.set()
                    self._pending.append(frame)
                    data = frame if isinstance(frame, str) else frame.data
                    self._pending_chars += len(data)
                    # The SDK stops at [DONE]. A later body read is unused and
                    # can fail after a complete answer.
                    if data.strip() in {"[DONE]", "data: [DONE]"} or data.startswith(
                        "[DONE]"
                    ):
                        terminal = True
                        break
                    if (
                        not self.enabled
                        or len(self._pending) >= _MAX_LINES
                        or self._pending_chars >= _MAX_CHARS
                    ):
                        self._space.clear()
                        await self._space.wait()
            # Closing the line iterator after [DONE] does not close HTTP.
            # Close the response here so a trailing body read is never issued.
            response = self._response
            if terminal and response is not None and not response.is_closed:
                await response.aclose()
        finally:
            self._ready.set()

    def events(
        self, source: AsyncGenerator[Frame, None]
    ) -> AsyncGenerator[Frame, None]:
        """Own the output iterator even when the SDK stops pulling early."""
        self._output = self._deliver(source)
        return self._output

    async def _deliver(
        self, source: AsyncGenerator[Frame, None]
    ) -> AsyncGenerator[Frame, None]:
        task = asyncio.create_task(self._read(source))
        loop = asyncio.get_running_loop()
        batch: list[Frame] = []
        delivered = 0
        try:
            while True:
                if not self._pending:
                    if task.done():
                        break
                    self._ready.clear()
                    self._space.set()
                    await self._ready.wait()
                # Some transports yield to the loop between ready packets.
                # Stop on the first turn with no progress. The time limit
                # only caps continuous progress, it never schedules a timer.
                if self.enabled and self._space.is_set() and not task.done():
                    deadline = loop.time() + _BURST_SECONDS
                    while self._space.is_set() and not task.done():
                        count = len(self._pending)
                        await asyncio.sleep(0)
                        if len(self._pending) == count or loop.time() >= deadline:
                            break
                batch, self._pending = self._pending, []
                delivered = 0
                chars, self._pending_chars = self._pending_chars, 0
                if len(batch) > _INLINE_LINES or chars > _INLINE_CHARS:
                    # The detached batch belongs only to this request. Keep
                    # SDK and HTTP iteration on their original loop and task.
                    batch = await asyncio.to_thread(self.join, batch)
                else:
                    batch = self.join(batch)
                for frame in batch:
                    delivered += 1
                    yield frame
        finally:
            self._output = None
            # If cancelled during the join, batch still holds its original
            # read-only input. Otherwise only its undelivered suffix is new.
            self._pending[:0] = batch[delivered:]
            # Observe the result once, after all preceding events or on an
            # early close at [DONE]. The body can fail even during cancellation.
            # Delivery can unwind before StreamSession.close(). HTTPX marks
            # the response closed before releasing the pool request. Wait for
            # that release, but never wait on a reader paused for more space.
            closing = (
                self._response is not None
                and self._response.is_closed
                and self._space.is_set()
            )
            cancelling = not closing and task.cancel()
            if not task.done():
                # Raising through an await inside aclose() can leave a Python
                # 3.11 async generator marked running. Collect the error below.
                await asyncio.wait((task,))
            if not (cancelling and task.cancelled()):
                task.result()

    def take_unread(self) -> list[Frame]:
        """Transfer both bounded buffers after the reader has stopped."""
        frames, self._pending = self._pending, []
        return frames

    async def close(self) -> None:
        """Drain the read task, even if the consumer never asks for another event."""
        output, self._output = self._output, None
        if output is not None:
            await output.aclose()


class StreamSession:
    """Scope all SDK adjustments and resource cleanup to one lesson request."""

    def __init__(self, stream: CustomStreamWrapper) -> None:
        """Keep mutable state with the request that owns the SDK stream."""
        self.stream = stream
        self._reader: _ReadAhead | None = None
        self._response = None
        self._build_once = None
        self._bound = False

    def start(self) -> None:
        """Find the first standard event iterator, if the SDK has opened one."""
        adapter = getattr(self.stream, "completion_stream", None)
        self._response = _http_response(adapter)
        if not _can_optimize(self.stream):
            return
        if (
            self.stream.send_stream_usage
            and "_async_build_complete_streaming_response" not in vars(self.stream)
            and "_build_complete_streaming_response" not in vars(self.stream)
        ):
            self._reuse_completion()
        self._reader = _ReadAhead()
        if adapter is not None:
            self._bind(adapter)

    def _bind(self, adapter: object) -> None:
        reader = self._reader
        response = self._response
        sdk = _sdk_types()
        self._bound = True
        if reader is None or response is None or sdk is None:
            return
        if not _standard_body(response):
            return
        reader._response = response
        media = (
            response.headers.get("content-type", "").partition(";")[0].strip().lower()
        )
        _, lines, decoder_type = sdk
        # The SDK uses either its own line splitter or a standard SSE
        # decoder. The latter may already have opened its event iterator.
        source = getattr(adapter, "streaming_response", None)
        line_stream = getattr(source, "ag_code", None) is lines.__code__
        if line_stream and media in {"application/x-ndjson", "application/ndjson"}:
            reader.join = JsonLines()
        elif media != "text/event-stream":
            return
        events = getattr(source, "stream_iterator", None)
        decoder = getattr(adapter, "_decoder", None)
        if line_stream:
            adapter.streaming_response = reader.events(source)
        elif getattr(events, "ag_code", None) is decoder_type.aiter_bytes.__code__:
            source.stream_iterator = reader.events(events)
        elif type(decoder) is decoder_type:
            adapter._decoder = SimpleNamespace(
                aiter_bytes=lambda data: reader.events(decoder.aiter_bytes(data))
            )

    def received(self) -> None:
        """Leave the first text unbuffered, including for lazily opened streams."""
        reader = self._reader
        if reader is not None and not reader.enabled:
            if not self._bound:
                adapter = self.stream.completion_stream
                self._response = _http_response(adapter)
                self._bind(adapter)
            reader.enabled = bool(self.stream.response_uptil_now)

    async def reported_usage(self, latest: Usage | None) -> Usage | None:
        """Recover reports already received, without re-entering the SDK iterator."""
        sdk = _sdk_types()
        if sdk is None or type(self.stream) is not sdk[0]:
            return latest
        reader = self._reader
        unread = reader.take_unread() if reader is not None else []
        if latest is not None and not unread:
            return latest
        # Both the SDK chunk scan and decoding buffered reports can be slow.
        ndjson = reader is not None and isinstance(reader.join, JsonLines)
        # Recovery must not replace a transport error, even on executor shutdown.
        with suppress(Exception):
            return await asyncio.to_thread(self._reported_usage, latest, unread, ndjson)
        return latest

    def _reported_usage(
        self, latest: Usage | None, unread: list[Frame], ndjson: bool
    ) -> Usage | None:
        if latest is None:
            with suppress(Exception):
                from litellm.types.utils import Usage

                usage = self.stream.final_usage()
                if type(usage) is Usage:
                    latest = usage
        return buffered_usage(unread, latest, ndjson=ndjson)

    def _reuse_completion(self) -> None:
        # With include_usage, 1.115.1 builds the response twice after EOF,
        # first for the usage event and again for logging. Keep both SDK
        # finalization steps. Reuse the result only for unchanged chunks.
        stream = self.stream
        build = stream._async_build_complete_streaming_response
        assemble = getattr(stream, "_build_complete_streaming_response", None)
        completed = None
        chunks = ()

        async def build_once() -> ModelResponse | ModelResponseStream | None:
            nonlocal completed, chunks
            if (
                stream.sent_stream_usage
                and stream.sent_last_chunk
                and completed is not None
                and len(stream.chunks) == len(chunks)
                and all(a is b for a, b in zip(stream.chunks, chunks, strict=True))
                and _can_optimize(stream)
            ):
                return completed
            # In this SDK both builders call stream_chunk_builder with the
            # same inputs and failure fallback. Use the loop's setup pool for
            # the blocking call, carrying the current task's context with it.
            if (
                assemble is not None
                and stream.sent_last_chunk
                and not stream.sent_stream_usage
                and _can_optimize(stream)
            ):
                response = await asyncio.to_thread(assemble)
            else:
                response = await build()
            if (
                stream.sent_last_chunk
                and not stream.sent_stream_usage
                and isinstance(response, litellm.ModelResponse)
            ):
                completed = response
                chunks = tuple(stream.chunks)
            return response

        stream._async_build_complete_streaming_response = build_once
        self._build_once = build_once

    async def close(self) -> None:
        """Close an outstanding read before the SDK releases the connection."""
        if self._build_once is not None:
            if self.stream._async_build_complete_streaming_response is self._build_once:
                del self.stream._async_build_complete_streaming_response
            self._build_once = None
        try:
            if self._reader is not None:
                await self._reader.close()
        finally:
            # A lazy open can be cancelled before received() sees a frame.
            # The SDK clears completion_stream when aclose starts.
            response = self._response or _http_response(
                getattr(self.stream, "completion_stream", None)
            )
            close_error: BaseException | None = None
            if response is not None:
                close_response = response.aclose

                async def capture_close() -> None:
                    nonlocal close_error
                    try:
                        await close_response()
                    except BaseException as exc:
                        close_error = exc
                        raise

                response.aclose = capture_close
            try:
                await self.stream.aclose()
                after_sdk_close(self.stream)
            finally:
                if response is not None and not response.is_closed:
                    await response.aclose()
            if close_error is not None:
                raise close_error

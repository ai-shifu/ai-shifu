"""Read LiteLLM's async streams from the synchronous lesson gateway.

Use one event loop per worker for the SDK, including its HTTP connection
pool. Each teaching or follow-up request owns its stream and cancellation.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import threading
from contextlib import suppress
from functools import partial
from typing import TYPE_CHECKING

import litellm
from litellm.types import utils as litellm_types

from .sdk_stream import StreamSession, sdk_owned_async_client

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from litellm.types.utils import ModelResponseStream, Usage


_BUFFER_SIZE = 32
_FRAMES_PER_TURN = 8


class _Worker:
    """Start one shared SDK loop lazily, after the WSGI worker forks."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """Initialize the worker before it has any threads in this process."""
        self._lock = threading.Lock()
        self._pid = 0
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if (
                self._pid == os.getpid()
                and self._thread is not None
                and self._thread.is_alive()
                and self._loop is not None
            ):
                return self._loop
            loop = asyncio.new_event_loop()
            thread = threading.Thread(
                target=loop.run_forever, name="litellm-lessons", daemon=True
            )
            try:
                thread.start()
            except BaseException:
                loop.close()
                raise
            self._pid = os.getpid()
            self._loop = loop
            self._thread = thread
            return loop


_worker = _Worker()


def _after_fork() -> None:
    """Drop inherited locks and the SDK's implicit client in the child only."""
    _worker.reset()
    # LiteLLM 1.115.1 also saves a loop-specific client on its module. Let
    # its lazy loader repopulate that entry from the new loop's cache.
    # Never close the parent's socket or replace a caller-owned client.
    state = vars(litellm)
    client = state.get("module_level_aclient")
    if client is not None and sdk_owned_async_client(client):
        del state["module_level_aclient"]


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


# LiteLLM stores stream choice fields and delta text as Pydantic extras.
# Reading missing optional attributes through __getattr__ raises and catches
# several exceptions per token. Only specialize the pinned, normalized shape.
_STREAM_TYPE = getattr(litellm_types, "ModelResponseStream", None)
_CHOICE_TYPE = getattr(litellm_types, "StreamingChoices", None)
_DELTA_TYPE = getattr(litellm_types, "Delta", None)
_FRAME_FIELDS = frozenset(
    {
        "id",
        "created",
        "model",
        "object",
        "system_fingerprint",
        "choices",
        "provider_specific_fields",
    }
)


def plain_stream_text(frame: ModelResponseStream) -> str | None:
    """Recognize a single plain choice even as SDKs add new optional fields."""
    # A direct attribute can shadow a Pydantic extra, including usage, a
    # finish reason or the text itself. Keep such frames on the full path.
    if (
        type(frame) is not _STREAM_TYPE
        or vars(frame).keys() != _FRAME_FIELDS
        or len(frame.choices) != 1
        or frame.provider_specific_fields is not None
        or (extras := frame.model_extra) is None
        or any(value is not None for value in extras.values())
    ):
        return None
    choice = frame.choices[0]
    if type(choice) is not _CHOICE_TYPE or vars(choice):
        return None
    fields = choice.model_extra
    if (
        fields is None
        or type(fields.get("index")) is not int
        or fields["index"] != 0
        or any(
            value is not None
            for key, value in fields.items()
            if key not in ("delta", "index")
        )
    ):
        return None
    delta = fields.get("delta")
    if type(delta) is not _DELTA_TYPE:
        return None
    extra = delta.model_extra
    if (
        extra is None
        or len(vars(delta)) != 1
        or vars(delta).get("provider_specific_fields", False) is not None
        or any(value is not None for key, value in extra.items() if key != "content")
    ):
        return None
    text = extra.get("content")
    return text if isinstance(text, str) else None


def _ready_frames(
    frames: list[ModelResponseStream],
) -> Iterator[ModelResponseStream]:
    """Join only already available adjacent text. Never modify SDK-owned frames."""
    if len(frames) == 1:
        yield frames[0]
        return
    i = 0
    while i < len(frames):
        frame = frames[i]
        i += 1
        text = plain_stream_text(frame)
        if not text:
            yield frame
            continue
        parts = [text]
        while (
            i < len(frames)
            and (part := plain_stream_text(frames[i]))
            and frames[i].id == frame.id
            and frames[i].model == frame.model
            and frames[i].system_fingerprint == frame.system_fingerprint
        ):
            parts.append(part)
            i += 1
        if len(parts) > 1:
            choice = frame.choices[0]
            delta = choice.delta.model_copy(update={"content": "".join(parts)})
            choice = choice.model_copy(update={"delta": delta})
            frame = frame.model_copy(update={"choices": [choice]})
        yield frame


def _wake(changed: threading.Condition, _future: concurrent.futures.Future) -> None:
    # Future retains its done callbacks. Do not capture the stream, its task
    # context or the learner's request through a bound method.
    with changed:
        changed.notify()


class LessonStream:
    """Run setup, iteration, callbacks and close on the same SDK task.

    The synchronous gateway owns retry, tracing and usage. Hand off the first
    frame and the first visible text immediately. After that the gateway only
    combines text that has already arrived, never waiting for a batch to fill.
    """

    def __init__(self, cancelled: Callable[[], bool] | None, **kwargs: object) -> None:
        """Start a single request, keeping mutable state private to its consumer."""
        self._loop = _worker.loop()
        self._cancelled = cancelled
        self._changed = threading.Condition()
        self._ready: list[ModelResponseStream] = []
        self.latest_usage: Usage | None = None
        self.interrupted = False
        self._opened = False
        self._finished = False
        self._result_observed = False
        self._space = asyncio.Event()
        self._paused = False
        self._stopping = False
        self._active: asyncio.Task | None = None
        self._pending = asyncio.run_coroutine_threadsafe(self._pump(kwargs), self._loop)
        self._pending.add_done_callback(partial(_wake, self._changed))
        try:
            # Surface setup errors at the same point as litellm.completion.
            with self._changed:
                self._wait(opening=True)
            if not self._opened:
                self._check_result()
        except BaseException:
            self.close()
            raise

    async def _pump(self, kwargs: dict[str, object]) -> None:
        self._active = asyncio.current_task()
        session = None
        try:
            if self._stopping:
                return
            stream = await litellm.acompletion(**kwargs)
            session = StreamSession(stream)
            session.start()
            with self._changed:
                self._opened = True
                self._changed.notify()
            first = before_text = True
            frames_this_turn = 0
            async for frame in stream:
                session.received()
                # A disconnect can leave the last report in either the queue
                # or a partially consumed batch. Keep only this attempt's counts.
                if reported := getattr(frame, "usage", None):
                    self.latest_usage = reported
                # Role and reasoning frames can precede the first answer.
                # Stop at that boundary even if the next delta is ready.
                first_text = (
                    before_text
                    and type(frame) is _STREAM_TYPE
                    and bool(frame.choices and frame.choices[0].delta.content)
                )
                if first_text:
                    before_text = False
                with self._changed:
                    self._ready.append(frame)
                    if len(self._ready) == 1:
                        self._changed.notify()
                    self._paused = (
                        first or first_text or len(self._ready) >= _BUFFER_SIZE
                    )
                    if self._paused:
                        self._space.clear()
                frames_this_turn += 1
                if self._paused:
                    first = False
                    await self._space.wait()
                    frames_this_turn = 0
                elif frames_this_turn >= _FRAMES_PER_TURN:
                    # A buffered SDK iterator may never suspend, even as the
                    # gateway drains the queue. Give other lessons a turn.
                    await asyncio.sleep(0)
                    frames_this_turn = 0
        finally:
            # A disconnect during SDK cleanup must not cancel the close itself.
            self._active = None
            if session is not None:
                # Stop the upstream read before waiting for executor capacity.
                # The pinned SDK retains its reported chunks after close.
                try:
                    await session.close()
                finally:
                    if self.latest_usage is None:
                        self.latest_usage = await session.reported_usage()
        # A successful close can wake the consumer now. The cross-thread
        # future completes on a later loop turn, behind other requests.
        # Leave errors and cancellation to the future and its wakeup.
        with self._changed:
            self._finished = True
            self._changed.notify()

    def _check_cancelled(self) -> None:
        if self._cancelled is None:
            return
        # Cleanup can replace a cancellation or deadline with its own error.
        try:
            self.interrupted = self._cancelled()
        except BaseException:
            self.interrupted = True
            raise
        if self.interrupted:
            raise asyncio.CancelledError

    def _wait(self, *, opening: bool = False) -> None:
        """Wake on frames or completion. Check disconnects even on a silent stream."""
        while (
            not (self._opened if opening else self._ready)
            and not self._finished
            and not self._pending.done()
        ):
            self._check_cancelled()
            self._changed.wait(timeout=0.1 if self._cancelled is not None else None)

    def __iter__(self) -> Iterator[ModelResponseStream]:
        """Drain available bursts on the gateway thread in provider order."""
        try:
            while True:
                with self._changed:
                    self._wait()
                    if not self._ready:
                        break
                    batch, self._ready = self._ready, []
                    resume = self._paused
                # A ready batch skips the wait loop, and the caller can
                # disconnect between any two frames from that same batch.
                for frame in _ready_frames(batch):
                    self._check_cancelled()
                    yield frame
                if resume:
                    self._check_cancelled()
                    self._loop.call_soon_threadsafe(self._space.set)
            # Deliver all frames preceding a failure before reporting it.
            if not self._finished:
                self._check_result()
        finally:
            self.close()

    def _stop(self) -> None:
        self._stopping = True
        if self._active is not None:
            self._active.cancel()

    def _check_result(self) -> None:
        # Both the iterator and the gateway close this reader. Never raise an
        # already handled failure again during cleanup of a retryable attempt.
        self._result_observed = True
        self._pending.result()

    def close(self) -> None:
        """Cancel blocked reads and wait for SDK cleanup before returning."""
        if self._finished or self._result_observed:
            return
        if self._pending.done():
            # A disconnect can arrive after cleanup failed but before the
            # consumer resumed iteration to collect the error.
            self._check_result()
            return
        self._loop.call_soon_threadsafe(self._stop)
        with suppress(concurrent.futures.CancelledError):
            self._check_result()

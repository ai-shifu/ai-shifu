"""Run the agent engine's async turns from a synchronous request handler.

The engine is asyncio throughout and this project serves requests synchronously on gunicorn
`gthread` workers, so a turn runs on a producer thread that owns its own event loop while the
request thread reads the events it puts on a thread-safe queue. Keeping the loop off the request
thread means the request never has to run, share or tear down an event loop itself, and closing the
stream early can ask the producer to unwind on its own loop.

The consumer blocks until an event arrives or a heartbeat is due. A full buffer pauses the
producer on its own loop until the consumer makes space.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import queue
import threading
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator

# How many events may sit unread before the producer waits. A streaming client that reads slowly
# pauses the consumer between events, and without a ceiling a fast turn would keep queueing into
# memory for as long as it runs.
BUFFER_LIMIT = 64
# How many turns one worker process may have in flight. Beyond this a turn is refused rather than
# queued: a request parked waiting for a slot has not started its stream, so the learner would see
# a connection that simply hangs, with no content and no error.
MAX_TURNS_IN_FLIGHT = 64
# How long to wait for the producer to notice a stop request before giving up on it.
PRODUCER_EXIT_TIMEOUT = 2.0


class _InFlight:
    """Counts the turns this worker process is running, so admission can be refused."""

    # Only short counter updates run while held; never wait for a turn or do I/O.
    lock = threading.Lock()
    count = 0

    @classmethod
    def admit(cls) -> None:
        """Take a slot, or refuse when the worker is already full."""
        with cls.lock:
            if cls.count >= MAX_TURNS_IN_FLIGHT:
                msg = f"this worker is already running {cls.count} agent turns"
                raise TurnCapacityError(msg)
            cls.count += 1

    @classmethod
    def release(cls) -> None:
        """Give the slot back."""
        with cls.lock:
            cls.count = max(0, cls.count - 1)


class TurnCapacityError(RuntimeError):
    """Raised when this worker is already running as many turns as it can.

    The host should tell the learner the system is busy and let them retry, rather than holding the
    request open behind a slot that may not free for minutes.
    """


@dataclass
class _Stop:
    """A plain mutable flag the consumer sets and the producer reads between events.

    Assigning a boolean is atomic, so nothing heavier than this is needed.
    """

    requested: bool = False


_turn_stop: contextvars.ContextVar[_Stop | None] = contextvars.ContextVar(
    "mdf2_turn_stop", default=None
)


def turn_stop_requested() -> bool:
    """Let the synchronous gateway wait notice a disconnected turn."""
    stop = _turn_stop.get()
    return bool(stop is not None and stop.requested)


@dataclass
class TurnStream:
    """One engine turn, consumed as a synchronous iterator.

    `heartbeat` is what the host emits while the model is quiet; returning `None` from it suppresses
    the heartbeat entirely.
    """

    events: queue.SimpleQueue = field(default_factory=queue.SimpleQueue)
    stop: _Stop = field(default_factory=_Stop)
    wake: Callable[[], None] | None = None
    error: BaseException | None = None
    # Set once the producer's loop and task exist, so the consumer can interrupt a turn that is
    # waiting on the model rather than only asking it to stop at its next event.
    cancel: Callable[[], None] | None = None


_DONE = object()


def iter_turn(
    make_events: Callable[[], AsyncIterator[Any]],
    *,
    heartbeat_interval: float = 0.5,
    heartbeat: Callable[[], Any] | None = None,
) -> Iterator[Any]:
    """Run one engine turn on a producer thread and yield its events as they arrive.

    `make_events` is called on the producer thread and must return the async iterator for the turn,
    so that the engine, its session and the generator are all created on the loop that will drive
    them. Closing this iterator early -- a learner leaving the page -- asks the producer to stop and
    waits briefly for it to unwind rather than abandoning it.

    Raises `TurnCapacityError` straight away when the worker is full. This function is deliberately
    not a generator: a generator body does not run until the first `next()`, and by then the caller
    has usually committed to a streaming response and can no longer turn a refusal into one.
    """
    events = _iter_turn(
        make_events, heartbeat_interval=heartbeat_interval, heartbeat=heartbeat
    )
    next(events)  # Reserve the slot now, leaving thread startup to the first read.
    return events


def _iter_turn(
    make_events: Callable[[], AsyncIterator[Any]],
    *,
    heartbeat_interval: float,
    heartbeat: Callable[[], Any] | None,
) -> Iterator[Any]:
    """Reserve a slot, then hand it to the producer when consumption starts."""
    stream = TurnStream()

    def drive_loop() -> None:
        loop = asyncio.new_event_loop()
        stop_token = _turn_stop.set(stream.stop)
        try:
            asyncio.set_event_loop(loop)
            agen = make_events()

            async def pump() -> None:
                try:
                    async for event in agen:
                        if stream.events.qsize() >= BUFFER_LIMIT:
                            # Publish the wakeup before rechecking: the consumer may have
                            # already freed space. Only this task can refill the queue.
                            space = asyncio.Event()
                            stream.wake = partial(loop.call_soon_threadsafe, space.set)
                            try:
                                # A source can catch cancellation and yield one last
                                # event. A disconnected reader cannot make room for it.
                                if (
                                    not stream.stop.requested
                                    and stream.events.qsize() >= BUFFER_LIMIT
                                ):
                                    await space.wait()
                            finally:
                                stream.wake = None
                        if stream.stop.requested:
                            break
                        stream.events.put(event)
                finally:
                    # Unwind the engine and whatever it holds open -- the gateway's stream, and the
                    # provider connection under that -- before the loop goes away.
                    aclose = getattr(agen, "aclose", None)
                    if aclose is not None:
                        await aclose()

            task = loop.create_task(pump())
            # Cancelling through the loop is what reaches a turn parked on the model. Asking it to
            # stop is not enough by itself: `async for` only comes back around when the next event
            # arrives, so a turn awaiting a provider that never answers would hold its thread.
            stream.cancel = lambda: loop.call_soon_threadsafe(task.cancel)
            if stream.stop.requested:
                task.cancel()
            loop.run_until_complete(task)
        finally:
            # Nothing useful to do if teardown itself fails; the loop is closed either way.
            with contextlib.suppress(Exception):
                loop.run_until_complete(loop.shutdown_asyncgens())
            asyncio.set_event_loop(None)
            loop.close()
            _turn_stop.reset(stop_token)

    def produce() -> None:
        try:
            drive_loop()
        except asyncio.CancelledError:
            pass  # the consumer walked away
        except BaseException as exc:
            stream.error = exc
        finally:
            # Even loop setup or teardown failure must wake a blocked reader.
            _InFlight.release()
            stream.events.put(_DONE)

    _InFlight.admit()
    try:
        # iter_turn consumes this yield. Closing even before reading an event
        # now unwinds the reservation without starting a model request.
        yield
        thread = threading.Thread(target=produce, daemon=True, name="mdf2-engine-turn")
        thread.start()
    except BaseException:
        _InFlight.release()
        raise
    timeout = max(0.001, heartbeat_interval) if heartbeat is not None else None
    try:
        while True:
            try:
                event = stream.events.get(timeout=timeout)
            except queue.Empty:
                if heartbeat is not None:
                    beat = heartbeat()
                    if beat is not None:
                        yield beat
                continue
            if event is _DONE:
                break
            wake = stream.wake
            if wake is not None and stream.events.qsize() == BUFFER_LIMIT - 1:
                with contextlib.suppress(RuntimeError):  # producer already unwound
                    wake()
            yield event
    finally:
        stream.stop.requested = True
        if thread.is_alive() and stream.cancel is not None:
            with contextlib.suppress(RuntimeError):  # loop already closed
                stream.cancel()
        # A synchronous provider read may outlive the request.
        thread.join(timeout=PRODUCER_EXIT_TIMEOUT)
    if stream.error is not None:
        raise stream.error

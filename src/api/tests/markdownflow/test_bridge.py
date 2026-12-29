"""Tests for running an async engine turn from a synchronous request handler.

These use plain async generators rather than the engine: what is under test is the bridge's own
behaviour -- ordering, latency, cleanup on early exit, and error propagation -- not the engine's.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

import pytest
from markdownflow import bridge

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


def test_events_arrive_in_order() -> None:
    async def events() -> AsyncIterator[int]:
        for i in range(5):
            yield i

    assert list(bridge.iter_turn(events)) == [0, 1, 2, 3, 4]


def test_an_event_is_not_held_for_a_whole_heartbeat() -> None:
    """The regression this bridge exists for: polling must not be tied to the heartbeat interval.

    Copying the 1.0 consumer loop, which sleeps a full heartbeat on an empty queue, added up to that
    much latency to every event.
    """

    async def events() -> AsyncIterator[str]:
        for _ in range(3):
            await asyncio.sleep(0.05)
            yield "tick"

    started = time.monotonic()
    out = list(bridge.iter_turn(events, heartbeat_interval=0.5, heartbeat=lambda: None))
    elapsed = time.monotonic() - started

    assert out == ["tick", "tick", "tick"]
    # Three 50ms gaps, so ~0.15s of real work; a heartbeat-paced poll would make this at least
    # 1.5s. The bound sits between the two rather than close to the floor: this detects a tenfold
    # regression, and a tight one would only go red when the machine is busy.
    assert elapsed < 1.0, elapsed


def test_a_heartbeat_is_emitted_while_the_model_is_quiet() -> None:
    async def events() -> AsyncIterator[str]:
        await asyncio.sleep(0.25)
        yield "late"

    out = list(
        bridge.iter_turn(events, heartbeat_interval=0.05, heartbeat=lambda: "beat")
    )
    assert "late" in out
    assert out.count("beat") >= 2
    assert out[-1] == "late"


def test_no_heartbeat_when_the_host_does_not_want_one() -> None:
    async def events() -> AsyncIterator[str]:
        await asyncio.sleep(0.15)
        yield "only"

    assert list(bridge.iter_turn(events, heartbeat_interval=0.01)) == ["only"]


def test_an_error_in_the_turn_reaches_the_caller() -> None:
    async def events() -> AsyncIterator[int]:
        yield 1
        msg = "model exploded"
        raise RuntimeError(msg)

    received: list[int] = []

    def drain() -> None:
        received.extend(bridge.iter_turn(events))

    with pytest.raises(RuntimeError, match="model exploded"):
        drain()
    assert received == [1]


# -- cleanup -----------------------------------------------------------------------------


def test_abandoning_the_stream_unwinds_the_turn() -> None:
    """A learner closing the page: the producer must stop and the generator must be closed.

    Without this the engine keeps running, and the provider connection under it stays open.
    """
    state = {"closed": False, "produced": 0}

    async def events() -> AsyncIterator[int]:
        try:
            while True:
                state["produced"] += 1
                yield state["produced"]
                await asyncio.sleep(0.01)
        finally:
            state["closed"] = True

    stream = bridge.iter_turn(events)
    assert next(stream) == 1
    stream.close()  # the consumer walks away

    deadline = time.monotonic() + 3
    while not state["closed"] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert state["closed"] is True
    produced_at_stop = state["produced"]

    time.sleep(0.2)
    assert state["produced"] == produced_at_stop  # and it really stopped


def test_a_turn_that_ends_on_its_own_closes_its_generator_too() -> None:
    state = {"closed": False}

    async def events() -> AsyncIterator[int]:
        try:
            yield 1
        finally:
            state["closed"] = True

    assert list(bridge.iter_turn(events)) == [1]
    deadline = time.monotonic() + 3
    while not state["closed"] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert state["closed"] is True


def test_the_consumer_does_not_wait_forever_on_a_wedged_producer() -> None:
    """A producer that ignores the stop request must not hold the request thread open."""

    async def events() -> AsyncIterator[int]:
        yield 1
        await asyncio.sleep(30)  # never checks back in
        yield 2

    stream = bridge.iter_turn(events)
    assert next(stream) == 1
    started = time.monotonic()
    stream.close()
    elapsed = time.monotonic() - started
    assert elapsed < bridge.PRODUCER_EXIT_TIMEOUT + 1, elapsed


# -- concurrency -------------------------------------------------------------------------


def test_many_turns_run_at_once_without_crosstalk() -> None:
    """Each turn owns its loop and queue; nothing is shared but the thread pool."""
    import threading

    results: dict[int, list[str]] = {}

    def run(n: int) -> None:
        async def events() -> AsyncIterator[str]:
            for i in range(4):
                await asyncio.sleep(0.005)
                yield f"turn{n}-{i}"

        results[n] = list(bridge.iter_turn(events))

    threads = [threading.Thread(target=run, args=(n,)) for n in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert len(results) == 12
    for n, out in results.items():
        assert out == [f"turn{n}-{i}" for i in range(4)], (n, out)


# -- with the real engine ----------------------------------------------------------------


def test_a_real_engine_turn_runs_through_the_bridge() -> None:
    """The whole point: an asyncio engine turn consumed from synchronous code.

    Everything the engine touches -- the session, the agent run, the async generator -- is created
    on the producer thread, because that is the only thread with a loop to run them on.
    """
    import json

    from markdownflow.engine import (
        ContentDelta,
        Engine,
        InteractionRequest,
        TurnDone,
    )
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel

    spec = {
        "type": "single",
        "prompt": "How do you feel?",
        "options": [{"display": "Good", "value": "good"}],
        "variable": "feeling",
    }

    async def model(
        _messages: object, _info: object
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        yield "Hello learner.\n"
        yield {
            0: DeltaToolCall(
                name="interact", tool_call_id="q1", json_args=json.dumps(spec)
            )
        }

    def make_events() -> AsyncIterator[object]:
        engine = Engine(FunctionModel(stream_function=model))
        session = engine.run_turn  # bound below, after the session exists

        async def run() -> AsyncIterator[object]:
            s = await engine.new_session("Ask the learner how they feel.")
            async for event in session(s):
                yield event

        return run()

    events = list(bridge.iter_turn(make_events))
    kinds = [type(e).__name__ for e in events]
    assert "ContentDelta" in kinds
    assert any(isinstance(e, ContentDelta) and "Hello" in e.text for e in events)
    request = next(e for e in events if isinstance(e, InteractionRequest))
    assert request.spec.variable == "feeling"
    assert isinstance(events[-1], TurnDone)
    assert events[-1].reason == "interaction"


# -- review follow-up --------------------------------------------------------------------


def test_a_turn_parked_on_the_model_is_cancelled_not_merely_asked_to_stop() -> None:
    """The producer thread has to come back, or enough abandoned turns exhaust the pool.

    `async for` only comes back around when the next event arrives, so a stop flag alone never
    reaches a turn waiting on a provider that does not answer.
    """
    state = {"closed": False}

    async def events() -> AsyncIterator[str]:
        try:
            yield "first"
            await asyncio.sleep(30)  # a provider that never answers
            yield "never"
        finally:
            state["closed"] = True

    stream = bridge.iter_turn(events)
    assert next(stream) == "first"
    started = time.monotonic()
    stream.close()
    elapsed = time.monotonic() - started

    # Cancellation reaches it, so this does not sit out the full producer-exit timeout.
    assert elapsed < bridge.PRODUCER_EXIT_TIMEOUT, elapsed
    deadline = time.monotonic() + 3
    while not state["closed"] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert state["closed"] is True


def test_a_slow_consumer_does_not_let_events_pile_up_without_limit() -> None:
    """`SimpleQueue` is unbounded, so the producer has to back off on its own."""
    produced = {"n": 0}

    async def events() -> AsyncIterator[int]:
        while True:
            produced["n"] += 1
            yield produced["n"]
            await asyncio.sleep(0)

    stream = bridge.iter_turn(events)
    assert next(stream) == 1
    time.sleep(0.4)  # the consumer stalls, as a slow client makes it

    # Without back-pressure an unbounded queue would hold many thousands by now.
    assert produced["n"] <= bridge.BUFFER_LIMIT + 5, produced["n"]
    stream.close()


def test_back_pressure_releases_once_the_consumer_catches_up() -> None:
    """Backing off must not deadlock a turn that the consumer is still reading."""

    async def events() -> AsyncIterator[int]:
        for i in range(bridge.BUFFER_LIMIT * 3):
            yield i
            await asyncio.sleep(0)

    assert list(bridge.iter_turn(events)) == list(range(bridge.BUFFER_LIMIT * 3))


def test_a_full_worker_refuses_a_turn_instead_of_queueing_it() -> None:
    """`ThreadPool.spawn` waits for a slot, and a request parked there has not started streaming.

    The learner would see a connection that hangs with no content and no error, so admission is
    refused on the caller's stack where it can become a response.
    """
    original = bridge.MAX_TURNS_IN_FLIGHT
    bridge.MAX_TURNS_IN_FLIGHT = 2
    running: list[object] = []
    try:

        async def slow() -> AsyncIterator[str]:
            yield "started"
            await asyncio.sleep(5)

        for _ in range(2):
            stream = bridge.iter_turn(slow)
            assert next(stream) == "started"
            running.append(stream)

        with pytest.raises(bridge.TurnCapacityError):
            bridge.iter_turn(slow)
    finally:
        for stream in running:
            stream.close()
        bridge.MAX_TURNS_IN_FLIGHT = original


def test_a_finished_turn_gives_its_slot_back() -> None:
    """Otherwise a worker stops accepting turns after it has served MAX_TURNS_IN_FLIGHT of them."""
    original = bridge.MAX_TURNS_IN_FLIGHT
    bridge.MAX_TURNS_IN_FLIGHT = 1
    try:

        async def quick() -> AsyncIterator[str]:
            yield "done"

        for _ in range(4):
            assert list(bridge.iter_turn(quick)) == ["done"]
            deadline = time.monotonic() + 3
            while bridge._InFlight.count > 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert bridge._InFlight.count == 0
    finally:
        bridge.MAX_TURNS_IN_FLIGHT = original


def test_closing_before_first_read_releases_the_slot_without_calling_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = bridge._InFlight.count
    monkeypatch.setattr(bridge, "MAX_TURNS_IN_FLIGHT", before + 1)
    calls = []

    async def events() -> AsyncIterator[str]:
        calls.append(True)
        yield "done"

    reserved = bridge.iter_turn(events)
    try:
        with pytest.raises(bridge.TurnCapacityError):
            bridge.iter_turn(events)
    finally:
        reserved.close()
    assert bridge._InFlight.count == before
    assert not calls
    assert list(bridge.iter_turn(events)) == ["done"]
    assert calls == [True]


def test_loop_setup_failure_is_reported_and_releases_capacity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A blocked consumer must also wake if the event loop could not start."""
    before = bridge._InFlight.count

    def fail() -> None:
        message = "loop unavailable"
        raise OSError(message)

    async def events() -> AsyncIterator[int]:
        yield 1

    monkeypatch.setattr(bridge.asyncio, "new_event_loop", fail)
    with pytest.raises(OSError, match="loop unavailable"):
        list(bridge.iter_turn(events))
    assert bridge._InFlight.count == before


@pytest.mark.parametrize(
    "yield_on_cancel", [False, True], ids=["blocked", "final-event"]
)
def test_close_while_the_buffer_is_full_reaches_generator_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    yield_on_cancel: bool,
) -> None:
    """Closing must release capacity even if the source yields after cancellation."""
    import threading

    before = bridge._InFlight.count
    monkeypatch.setattr(bridge, "BUFFER_LIMIT", 1)
    full = threading.Event()
    closed = threading.Event()

    async def events() -> AsyncIterator[int]:
        try:
            yield 0
            yield 1
            full.set()
            if yield_on_cancel:
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    yield 2
            else:
                yield 2
        finally:
            closed.set()

    stream = bridge.iter_turn(events)
    try:
        assert next(stream) == 0
        assert full.wait(2)
    finally:
        stream.close()
    assert closed.is_set()
    assert bridge._InFlight.count == before

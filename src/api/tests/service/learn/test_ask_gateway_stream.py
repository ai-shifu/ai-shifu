"""Keep the first text request and tool continuation on the same gateway contract."""

from __future__ import annotations

import asyncio
import gc
import json
import time
import weakref
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest
from flaskr.api.llm import markdownflow_model as gateway
from flaskr.service.learn.ask.memory_writer import (
    AskMemoryPatch,
    AskMemoryRun,
)
from markdownflow import bridge
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.usage import UsageLimits

from tests.service.learn.agent.test_gateway_model import FakeChunk, FakeSpan, FakeUsage

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pydantic_ai.usage import RunUsage

_INPUT = "Please remember the practice code 7319."
_MESSAGES = [
    {"role": "system", "content": "Course context."},
    {"role": "user", "content": "First question"},
    {"role": "assistant", "content": "Earlier answer"},
    {"role": "user", "content": _INPUT},
]


class _CustomGateway(gateway.GatewayModel):
    """A custom model uses the full agent from its first call."""


def _run(
    checker: AsyncMock, model: type[gateway.GatewayModel] = gateway.GatewayModel
) -> AskMemoryRun:
    return AskMemoryRun(
        model(
            object(),
            "example",
            user_id="learner",
            span=FakeSpan(),
            lesson_stream=True,
            input_budget_bytes=256 * 1024,
        ),
        patch=AskMemoryPatch(),
        current_input=_INPUT,
        declared_keys=frozenset(),
        snapshot={"topic": "equations"},
        deleted_keys=frozenset(),
        generations={"practice_code": 1},
        reserved_keys=frozenset(),
        request_check=checker,
        quotation_messages=("First question",),
        temperature=0.15,
    )


def _call(name: str, args: dict) -> list[FakeChunk]:
    encoded = json.dumps(args)
    return [
        FakeChunk(
            tool_call_deltas=[
                {"index": 0, "id": "abc", "name": name, "arguments": encoded[:3]}
            ],
        ),
        FakeChunk(
            tool_call_deltas=[{"index": 0, "arguments": encoded[3:]}],
            finish_reason="tool_calls",
            usage=FakeUsage(prompt_tokens=41, completion_tokens=2),
        ),
    ]


@pytest.mark.parametrize(
    ("name", "args", "expected"),
    [
        ("recall", {"key": "topic"}, "equations"),
        ("learner_quotes", {}, "First question"),
        (
            "remember",
            {"key": "practice_code", "value": "7319", "request": _INPUT},
            "remembered",
        ),
        (
            "remember",
            {"key": "practice_code", "value": "7319", "request": None},
            "Not remembered",
        ),
        ("", {}, ""),
    ],
)
def test_first_request_and_tool_resume_match_agent(
    monkeypatch: pytest.MonkeyPatch, name: str, args: dict, expected: str
) -> None:
    """The same tools, instructions, usage counters and text must survive resume."""
    requests = []
    counts = []
    before = UsageLimits.check_before_request

    def count(self: UsageLimits, usage: RunUsage) -> None:
        counts.append(
            (usage.requests, usage.tool_calls, usage.input_tokens, usage.output_tokens)
        )
        before(self, usage)

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        assert kwargs["lesson_stream"]
        assert kwargs["emit_tool_calls"]
        assert kwargs["temperature"] == 0.15
        requests.append((kwargs["messages"], kwargs["tools"]))
        if len(requests) == 1:
            yield FakeChunk(result="Checking. ")
            if name:
                yield from _call(name, args)
                return
        yield FakeChunk(result="Done.", finish_reason="stop", usage=FakeUsage(12, 6))

    monkeypatch.setattr(UsageLimits, "check_before_request", count)
    monkeypatch.setattr(gateway, "chat_llm", chat)
    for model in (_CustomGateway, gateway.GatewayModel):
        requests.clear()
        counts.clear()
        checker = AsyncMock(return_value=True)
        run = _run(checker, model)
        assert (
            "".join(chunk.result for chunk in run.stream(_MESSAGES))
            == "Checking. Done."
        )
        assert len(requests) == 1 + bool(name)
        assert {t["function"]["name"] for t in requests[0][1]} == {
            "remember",
            "learner_quotes",
            "recall",
        }
        assert "Course context." in requests[0][0][0]["content"]
        assert counts == [(0, 0, 0, 0)] + ([(1, 1, 41, 2)] if name else [])
        if name:
            returns = [m for m in requests[-1][0] if m["role"] == "tool"]
            assert len(returns) == 1
            assert returns[0]["tool_call_id"] == "abc"
            assert expected in returns[0]["content"]
        if expected == "remembered":
            checker.assert_awaited_once()
            assert [(p.key, p.value) for p in run.patch.variables] == [
                ("practice_code", "7319")
            ]
        else:
            checker.assert_not_awaited()
            assert not run.patch.variables
        if model is _CustomGateway:
            reference = list(requests)
        else:
            assert requests == reference


@pytest.mark.parametrize("system", ["\n\nCourse context.", None])
def test_tool_resume_keeps_the_first_system_message(
    monkeypatch: pytest.MonkeyPatch, system: str | None
) -> None:
    """A padded or absent course prompt must not change the cached request prefix."""
    requests = []

    def chat(**kwargs: object) -> Iterator[FakeChunk]:
        requests.append(kwargs["messages"])
        if len(requests) == 1:
            yield from _call("recall", {"key": "topic"})
        else:
            yield FakeChunk(result="Done.", finish_reason="stop")

    monkeypatch.setattr(gateway, "chat_llm", chat)
    messages = _MESSAGES[1:]
    if system is not None:
        messages = [{"role": "system", "content": system}, *messages]
    chunks = _run(AsyncMock()).stream(messages)
    assert "".join(chunk.result for chunk in chunks) == "Done."
    first, resumed = requests
    assert first[0]["role"] == "system"
    assert first[0]["content"].startswith(
        "Course context." if system else "Memory for learner questions:"
    )
    assert resumed[: len(first)] == first


@pytest.mark.parametrize("failure", ["empty", "length", "provider", "disconnect"])
def test_first_request_errors_and_tool_disconnect_do_not_save(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    opened, closed = [], []

    def chat(**_kwargs: object) -> Iterator[FakeChunk]:
        opened.append(True)
        try:
            if failure in {"empty", "length"}:
                yield FakeChunk(
                    finish_reason="length" if failure == "length" else "stop"
                )
            elif len(opened) == 1:
                yield from _call(
                    "remember",
                    {"key": "practice_code", "value": "7319", "request": _INPUT},
                )
            else:
                yield FakeChunk(result="Starting")
                if failure == "provider":
                    message = "interrupted"
                    raise RuntimeError(message)
                yield FakeChunk(result=" more", finish_reason="stop")
        finally:
            closed.append(True)

    monkeypatch.setattr(gateway, "chat_llm", chat)
    run = _run(AsyncMock(return_value=True))
    stream = run.stream(_MESSAGES)
    if failure == "disconnect":
        assert next(stream).result == "Starting"
        stream.close()
    elif failure == "provider":
        with pytest.raises(RuntimeError, match="interrupted"):
            list(stream)
    else:
        with pytest.raises(UnexpectedModelBehavior):
            list(stream)
    assert len(opened) == len(closed) == (1 if failure in {"empty", "length"} else 2)
    assert not run.patch.variables


@pytest.mark.parametrize("scenario", ["direct", "recall", "remember", "consecutive"])
def test_disconnect_with_full_buffer_releases_ask_run(
    monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    """A cancelled producer must release both the turn slot and the request graph."""
    loops = []
    errors = []
    closed = []
    use_tool = scenario in {"recall", "remember"}

    def chat(**_kwargs: object) -> Iterator[FakeChunk]:
        loop = asyncio.get_running_loop()
        loops.append(weakref.ref(loop))
        # Keep traceback frames out of pytest's log capture during the GC check.
        loop.set_exception_handler(lambda _, ctx: errors.append(str(ctx["message"])))
        try:
            if use_tool and len(loops) == 1:
                args = (
                    {"key": "topic"}
                    if scenario == "recall"
                    else {"key": "practice_code", "value": "7319", "request": _INPUT}
                )
                yield from _call(scenario, args)
                return
            for _ in range(bridge.BUFFER_LIMIT + 4):
                yield FakeChunk(result="text")
        finally:
            closed.append(True)

    def disconnect() -> weakref.ReferenceType[AskMemoryRun]:
        messages = _MESSAGES
        if scenario == "consecutive":
            # Two successive user questions require normalization by the agent.
            messages = [*_MESSAGES[:2], _MESSAGES[-1]]
        turn = bridge.TurnStream()
        checker = AsyncMock(return_value=True)
        run = _run(checker)
        with monkeypatch.context() as scoped:
            scoped.setattr(bridge, "TurnStream", lambda: turn)
            stream = run.stream(messages)
            try:
                assert next(stream).result == "text"
                # The agent may be ahead of the bridge. Wait for the producer
                # to actually block on a full queue before closing the reader.
                deadline = time.monotonic() + 5
                while turn.wake is None or turn.events.qsize() != bridge.BUFFER_LIMIT:
                    assert time.monotonic() < deadline, "producer never blocked"
                    time.sleep(0.001)
            finally:
                stream.close()

        if scenario == "remember":
            checker.assert_awaited_once()
        assert not run.patch.variables
        return weakref.ref(run)

    monkeypatch.setattr(gateway, "chat_llm", chat)
    slots = bridge._InFlight.count
    reference = disconnect()
    assert len(loops) == len(closed) == (2 if use_tool else 1)
    assert bridge._InFlight.count == slots
    gc.collect()
    assert reference() is None
    assert all(ref() is None for ref in loops)
    assert not errors

"""A silent repeat needs new teaching only on the turn that took the answer."""

import json
from collections.abc import AsyncIterator, Callable

import pytest
from markdownflow.engine import (
    Engine,
    ErrorEvent,
    InteractionRequest,
    InteractionResponseTurn,
    MemoryUpdated,
    ScriptBundle,
    Session,
)
from pydantic_ai.messages import ModelMessage, ModelResponse, RetryPromptPart, TextPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from .test_direction_feedback import _call, _collect, _text

pytestmark = pytest.mark.anyio


def _engine(model: Callable[[list[ModelMessage], AgentInfo], AsyncIterator]) -> Engine:
    return Engine(
        FunctionModel(stream_function=model),
        feedback_contract=True,
        stream_answer_feedback=True,
        pauses_from_notation=True,
    )


@pytest.mark.parametrize(
    "repeat", ["silent", "copied_tag", "unbound_tag", "omitted_placeholder"]
)
@pytest.mark.parametrize("phase", ["accepted", "authored_help"])
@pytest.mark.parametrize("remember", [False, True])
async def test_retry_after_silent_repeat_delivers_feedback_once(
    phase: str, repeat: str, remember: bool
) -> None:
    question = "What causes the seasons?"
    spec = {"type": "text", "question": question, "placeholder": "Explain the cause"}
    rule = "If the answer is wrong, give a hint and ask again."
    if repeat == "unbound_tag":
        script = rule + "\nWhat causes the seasons?\n?[...Explain the cause]"
    else:
        script = rule + "\n?[{{What causes the seasons?}} ...Explain the cause]"
    accepted = phase == "accepted"
    answer = "Earth's axial tilt." if accepted else "Distance from the Sun."
    teaching = (
        "Yes, the tilt changes the angle of sunlight."
        if accepted
        else "Think about the angle of sunlight. What causes the seasons?"
    )
    feedback = {
        "answer_id": "seasons",
        "phase": phase,
        "submission_quote": answer,
        "rule_quote": None if accepted else rule,
        "reason": "Identified the tilt."
        if accepted
        else "Confused distance with tilt.",
    }
    calls = 0

    async def model(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield question
            yield _call(spec, "seasons")
        elif calls == 2:
            duplicate = dict(spec)
            if repeat == "copied_tag":
                yield "<control>" + json.dumps(spec) + "</control>"
            if repeat == "unbound_tag":
                yield '<control>{"type":"text","placeholder":"Explain the cause"}</control>'
            if repeat == "omitted_placeholder":
                del duplicate["placeholder"]
            interaction = _call({**duplicate, "feedback": feedback}, "duplicate")
            if remember:
                yield {
                    0: DeltaToolCall(
                        name="remember",
                        tool_call_id="note",
                        json_args=json.dumps(
                            {"key": "note", "value": answer, "review": feedback}
                        ),
                    ),
                    1: interaction[0],
                }
            else:
                yield interaction
        else:
            (retry,) = [
                part for part in messages[-1].parts if isinstance(part, RetryPromptPart)
            ]
            assert "Do not write any prose" not in str(retry.content)
            if remember:
                assert "Do not repeat successful tools" in str(retry.content)
            yield teaching
            if accepted:
                yield {
                    0: DeltaToolCall(
                        name="finish",
                        tool_call_id="done",
                        json_args=json.dumps({"summary": "Tilt", "feedback": feedback}),
                    )
                }
            else:
                yield _call({**spec, "feedback": feedback}, "try-again")

    engine = _engine(model)
    session = await engine.new_session(
        ScriptBundle(script=script, parsed_controls=True)
    )
    await _collect(engine.run_turn(session))
    events = await _collect(
        engine.run_turn(session, InteractionResponseTurn(id="seasons", text=answer))
    )
    assert calls == 3
    assert _text(events) == teaching
    restored = Session.loads(session.dumps())
    if remember:
        assert restored.memory["note"] == answer
        assert [
            e.value for e in events if isinstance(e, MemoryUpdated) and e.key == "note"
        ] == [answer]
    assert (
        "".join(
            part.content
            for message in restored.messages
            if isinstance(message, ModelResponse)
            for part in message.parts
            if isinstance(part, TextPart)
        )
        == question + teaching
    )
    assert restored.finished == accepted
    requests = [e for e in events if isinstance(e, InteractionRequest)]
    if accepted:
        assert not requests
        assert not restored.pending
    else:
        (request,) = requests
        (pending,) = restored.pending
        assert request.id == pending.tool_call_id == "try-again"
        assert pending.spec.placeholder == "Explain the cause"


async def test_silent_repeat_repair_cannot_replay_a_saved_note() -> None:
    spec = {"type": "text", "question": "Which planet?", "placeholder": "Planet"}
    feedback = {
        "answer_id": "planet",
        "phase": "accepted",
        "submission_quote": "Earth",
        "reason": "Identified Earth.",
    }
    calls = 0

    async def model(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield spec["question"]
            yield _call(spec, "planet")
            return
        retry = calls == 3
        if retry:
            yield "Correct."
        yield {
            0: DeltaToolCall(
                name="remember",
                tool_call_id=f"note-{calls}",
                json_args=json.dumps(
                    {
                        "key": "note",
                        "value": "Mars" if retry else "Earth",
                        "review": feedback,
                    }
                ),
            ),
            1: DeltaToolCall(
                name="finish" if retry else "interact",
                tool_call_id=f"action-{calls}",
                json_args=json.dumps(
                    {**({"summary": "Done"} if retry else spec), "feedback": feedback}
                ),
            ),
        }

    engine = _engine(model)
    session = await engine.new_session(
        ScriptBundle(script="?[{{Which planet?}} ...Planet]", parsed_controls=True)
    )
    await _collect(engine.run_turn(session))
    events = [
        e async for e in engine.run_turn(session, InteractionResponseTurn(text="Earth"))
    ]
    assert [e.error_reason for e in events if isinstance(e, ErrorEvent)] == [
        "repair_wrong_tools"
    ]
    assert [
        e.value for e in events if isinstance(e, MemoryUpdated) and e.key == "note"
    ] == ["Earth"]
    restored = Session.loads(session.dumps())
    assert restored.memory["note"] == "Earth"
    assert not restored.finished
    assert not restored.pending


@pytest.mark.parametrize("printed", [("new",), ("new", "copy"), ("copy", "new")])
async def test_a_different_printed_control_still_requires_its_own_call(
    printed: tuple[str, ...],
) -> None:
    first = {"type": "text", "question": "Which planet?", "placeholder": "Planet"}
    second = {"type": "text", "question": "Which moon?", "placeholder": "Moon"}
    feedback = {
        "answer_id": "planet",
        "phase": "accepted",
        "submission_quote": "Earth",
        "reason": "Identified Earth.",
    }
    calls = 0

    async def model(_messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield first["question"]
            yield _call(first, "planet")
        elif calls <= len(printed) + 1:
            control = second if printed[calls - 2] == "new" else first
            yield "<control>" + json.dumps(control) + "</control>"
            yield _call({**first, "feedback": feedback}, f"duplicate-{calls}")
        else:
            assert "finish" not in {tool.name for tool in info.function_tools}
            yield "Correct. Which moon?"
            yield _call({**second, "feedback": feedback}, "moon")

    engine = _engine(model)
    session = await engine.new_session(
        ScriptBundle(
            script="?[{{Which planet?}} ...Planet]\n?[{{Which moon?}} ...Moon]",
            parsed_controls=True,
        )
    )
    await _collect(engine.run_turn(session))
    events = await _collect(
        engine.run_turn(session, InteractionResponseTurn(id="planet", text="Earth"))
    )
    assert _text(events) == "Correct. Which moon?"
    assert [p.tool_call_id for p in session.pending] == ["moon"]
    assert not session.finished


async def test_continue_may_repeat_choice_after_visible_invitation() -> None:
    script = (
        "Give a hint after a wrong answer and let the learner retry.\n"
        "?[{{Which number is prime?}} 9 | 11]"
    )
    spec = {
        "type": "single",
        "question": "Which number is prime?",
        "options": [{"display": "9"}, {"display": "11"}],
    }
    hint = "Nine is divisible by three. Which number is prime? Try again."
    calls = 0

    async def model(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Which number is prime?"
        elif calls == 2:
            yield hint
            return
        yield _call(spec, f"prime-{calls}")

    engine = _engine(model)
    session = await engine.new_session(
        ScriptBundle(script=script, parsed_controls=True)
    )
    await _collect(engine.run_turn(session))
    feedback = await _collect(
        engine.run_turn(session, InteractionResponseTurn(id="prime-1", values=["9"]))
    )
    assert _text(feedback) == hint
    assert calls == 2
    assert not session.pending
    session = Session.loads(session.dumps())
    events = await _collect(engine.run_turn(session))
    assert calls == 3
    assert _text(events) == ""
    (request,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert request.id == "prime-3"
    assert [option.display for option in request.spec.options] == ["9", "11"]

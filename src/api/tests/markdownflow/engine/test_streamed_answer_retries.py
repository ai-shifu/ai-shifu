"""A silent repeat needs new teaching only on the turn that took the answer."""

from collections.abc import AsyncIterator, Callable

import pytest
from markdownflow.engine import (
    Engine,
    InteractionRequest,
    InteractionResponseTurn,
    ScriptBundle,
    Session,
)
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel

from .test_direction_feedback import _call, _collect, _text

pytestmark = pytest.mark.anyio


def _engine(model: Callable[[list[ModelMessage], AgentInfo], AsyncIterator]) -> Engine:
    return Engine(
        FunctionModel(stream_function=model),
        feedback_contract=True,
        stream_answer_feedback=True,
        pauses_from_notation=True,
    )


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

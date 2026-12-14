"""Last-attempt fallback recovers a question without assigning an unresolved answer key."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
from markdownflow.engine import (
    Engine,
    ErrorEvent,
    InteractionRequest,
    InteractionResponseTurn,
    Session,
)
from pydantic_ai.messages import RetryPromptPart, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

if TYPE_CHECKING:
    from collections.abc import Callable

    from markdownflow.engine import Event
    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.models.function import AgentInfo

pytestmark = pytest.mark.anyio
StreamChunks = AsyncIterator[str | dict[int, DeltaToolCall]]

ESCAPED = r"第 16 / 22 题：必须先把移位次数送入 ______ 寄存器，所以 SAR 10H\[DI\], 2 是错误的。"
SCRIPT = (
    "Ask these questions one at a time.\n\n"
    f"?[ {{{{{ESCAPED}}}}} ...填写空格处的内容]\n\n"
    "?[{{执行 INC AX 后结果是多少？}} ...填写空格处的内容]\n"
)


def _asked(events: list[Event]) -> list[InteractionRequest]:
    return [event for event in events if isinstance(event, InteractionRequest)]


def _call(call_id: str, **arguments: object) -> dict[int, DeltaToolCall]:
    return {
        0: DeltaToolCall(
            name="interact", tool_call_id=call_id, json_args=json.dumps(arguments)
        )
    }


async def _run(
    script: Callable[[list[ModelMessage], AgentInfo], StreamChunks],
    lesson: str = SCRIPT,
) -> list[Event]:
    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session(lesson)
    return [event async for event in engine.run_turn(session)]


async def test_running_out_of_retries_still_asks_the_learner() -> None:
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        yield "【回炉 1 / 20】这道题再想一想。\n"
        yield _call(f"c{attempts}", type="text", question="请写出你的答案")

    events = await _run(script)

    assert attempts == 4
    [asked] = _asked(events)
    assert asked.spec.question == "请写出你的答案"
    assert asked.spec.generated_control
    assert asked.spec.variable is None


async def test_running_out_of_retries_without_a_question_asks_the_last_line() -> None:
    attempts = 0
    stem = "【第 1 / 20 题】强化学习中，智能体根据______选择动作。"

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        yield "好的。\n" + stem + "\n"
        yield _call(f"c{attempts}", type="text", placeholder="填写空格处的内容")

    events = await _run(script, "Ask the fill-in question below.\n\n" + stem)

    assert attempts == 4
    [asked] = _asked(events)
    assert asked.spec.question == stem
    assert asked.spec.placeholder == "填写空格处的内容"


async def test_running_out_of_retries_keeps_the_authored_text_input() -> None:
    """A mixed authored control keeps its free-text input in the fallback control."""
    lesson = (
        "Ask which language the learner will use.\n\n"
        "?[{{ 你准备用哪种语言写这个练习？ }} Python | Go | ...填写其他语言]\n\n"
        "?[{{ 你准备用哪种语言写下个练习？ }} Python | Go | ...填写其他语言]\n"
    )
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        yield "选一种语言。\n"
        yield _call(
            f"c{attempts}",
            type="single",
            question="请选择语言",
            options=[{"display": "Python"}, {"display": "Go"}],
        )

    events = await _run(script, lesson)

    assert attempts == 4
    [asked] = _asked(events)
    assert asked.spec.question == "请选择语言"
    assert asked.spec.type == "single_or_text"
    assert asked.spec.placeholder == "填写其他语言"
    assert [option.display for option in asked.spec.options] == ["Python", "Go"]


async def test_running_out_of_retries_keeps_an_unnamed_authored_text_input() -> None:
    lesson = (
        "Ask which language the learner will use.\n\n"
        "你准备用哪种语言写这个练习？\n\n"
        "?[Python | Go | ...填写其他语言]\n"
    )
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        yield "你准备用哪种语言写这个练习？\n"
        # A choice without its question is refused: "Provide the complete question".
        yield _call(
            f"c{attempts}",
            type="single",
            options=[{"display": "Python"}, {"display": "Go"}],
        )

    events = await _run(script, lesson)

    assert attempts == 4
    [asked] = _asked(events)
    assert asked.spec.question == "你准备用哪种语言写这个练习？"
    assert asked.spec.type == "single_or_text"
    assert asked.spec.placeholder == "填写其他语言"


async def test_running_out_of_retries_keeps_the_authored_input_hint() -> None:
    lesson = (
        "Ask this.\n\n?[ {{Which result did you get?}} ...Show the calculation]\n\n"
        "?[{{What was the final value?}} ...Show the calculation]\n"
    )
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        yield "Work it out first.\n"
        yield _call(f"c{attempts}", type="text", question="Your answer?")

    events = await _run(script, lesson)

    assert attempts == 4
    [asked] = _asked(events)
    assert asked.spec.question == "Your answer?"
    assert asked.spec.placeholder == "Show the calculation"


async def test_fallback_displays_the_translation_and_returns_an_unbound_answer() -> (
    None
):
    authored = "写出递增之后的 AX 值。"
    local = "What is the new AX value?"
    calls = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal calls
        calls += 1
        returned = [
            part for part in messages[-1].parts if isinstance(part, ToolReturnPart)
        ]
        if returned:
            assert returned[0].tool_name == "interact"
            assert "11" in str(returned[0].content)
            yield {0: DeltaToolCall(name="finish", tool_call_id="end", json_args="{}")}
            return
        yield local + "\n"
        yield _call(
            f"q{calls}",
            type="text",
            question=local,
            display_question=local,
            placeholder="Enter the result",
        )

    engine = Engine(FunctionModel(stream_function=script), output_language="English")
    session = await engine.new_session(
        f"Ask.\n\n?[ {{{{{authored}}}}} ...写出结果]\n\n"
        "?[{{写出递减之后的 BX 值。}} ...写出结果]\n"
    )
    first = [event async for event in engine.run_turn(session)]
    [asked] = _asked(first)
    assert calls == 4
    assert asked.spec.presented_question == local
    assert asked.spec.generated_control
    assert asked.spec.variable is None
    result = [
        e async for e in engine.run_turn(session, InteractionResponseTurn(text="11"))
    ]
    assert not any(isinstance(e, ErrorEvent) for e in result)
    assert session.finished
    assert session.memory == {}


async def test_fallback_does_not_guess_for_multiple_missing_questions() -> None:
    calls = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal calls
        calls += 1
        yield "What is the value of AX?\nWhat is the value of BX?\n"
        yield {
            i: DeltaToolCall(
                name="interact",
                tool_call_id=f"q{calls}-{i}",
                json_args=json.dumps(
                    {"type": "text", "placeholder": "Enter the value"}
                ),
            )
            for i in range(2)
        }

    lesson = (
        "Ask both questions.\n\n"
        "?[{{What is the value of AX?}} ...Enter the value]\n\n"
        "?[{{What is the value of BX?}} ...Enter the value]\n"
    )
    events = await _run(script, lesson)

    assert calls == 4
    assert not _asked(events)
    assert any(isinstance(e, ErrorEvent) and e.retryable for e in events)


async def test_fallback_preserves_the_decoded_stored_choice() -> None:
    lesson = (
        "Ask the lesson questions.\n\n"
        r"?[{{Which value should be used first?}} Either//a\|b | Other//c]"
        "\n\n"
        r"?[{{Which value should be used later?}} Either//a\|b | Other//c]"
    )
    attempts = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        returned = [
            part for part in messages[-1].parts if isinstance(part, ToolReturnPart)
        ]
        if returned:
            assert returned[0].content == "Learner chose: a|b"
            yield {0: DeltaToolCall(name="finish", tool_call_id="end", json_args="{}")}
            return
        yield _call(
            f"q{attempts}",
            type="single",
            question="Choose one of these",
            options=[
                {"display": "Either", "value": r"a\|b"},
                {"display": "Other", "value": "c"},
            ],
        )

    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session(lesson)
    [asked] = _asked([event async for event in engine.run_turn(session)])
    assert attempts == 4
    assert asked.spec.options[0].stored == "a|b"
    result = [
        event
        async for event in engine.run_turn(
            session, InteractionResponseTurn(values=["a|b"])
        )
    ]
    assert not any(isinstance(event, ErrorEvent) for event in result)
    assert session.finished


@pytest.mark.parametrize(
    ("repeat_omits_question", "add_feedback"),
    [(True, False), (False, False), (True, True)],
    ids=["omitted", "explicit", "new-feedback"],
)
async def test_recovered_question_is_not_asked_again_after_an_answer(
    repeat_omits_question: bool, add_feedback: bool
) -> None:
    answered = False
    calls = 0
    stem = "What is the new numerical value of register AX after adding one to it?"

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal calls
        calls += 1
        if any(
            isinstance(part, RetryPromptPart) and "just answered" in part.content
            for part in messages[-1].parts
        ):
            yield {0: DeltaToolCall(name="finish", tool_call_id="end", json_args="{}")}
            return
        if answered and add_feedback and calls == 5:
            yield "Your answer read the previous register value. Include the increment.\n"
        yield stem + "\n"
        arguments = {"type": "text", "placeholder": "Enter the new value"}
        if answered and not repeat_omits_question:
            arguments["question"] = stem
        yield _call(f"q{calls}", **arguments)

    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session("Ask the learner about register AX.")
    [asked] = _asked([event async for event in engine.run_turn(session)])
    assert asked.spec.question == stem
    assert not asked.spec.question_owns_memory
    session = Session.loads(session.dumps())
    answered = True
    following = [
        event
        async for event in engine.run_turn(session, InteractionResponseTurn(text="11"))
    ]

    if add_feedback:
        [correction] = _asked(following)
        assert correction.spec.question == stem
        return
    assert not _asked(following)
    if repeat_omits_question:
        assert any(
            isinstance(event, ErrorEvent) and event.retryable for event in following
        )
    else:
        assert session.finished


@pytest.mark.parametrize("omit_question", [True, False], ids=["omitted", "explicit"])
async def test_fallback_allows_correction_after_an_initial_question_without_prose(
    omit_question: bool,
) -> None:
    answered = False
    calls = 0
    stem = "Enter the new numerical value of register AX after adding one to it."

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal calls
        calls += 1
        arguments = {"type": "text", "placeholder": stem}
        if answered:
            yield "Your answer used the previous register value. Include the increment.\n"
            yield stem + "\n"
            if not omit_question:
                arguments["question"] = stem
        yield _call(f"q{calls}", **arguments)

    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session("Ask the learner about register AX.")
    [asked] = _asked([event async for event in engine.run_turn(session)])
    assert asked.spec.question == stem
    assert asked.spec.generated_control
    assert calls == 4
    session = Session.loads(session.dumps())
    answered = True

    following = [
        event
        async for event in engine.run_turn(session, InteractionResponseTurn(text="10"))
    ]

    assert not any(isinstance(event, ErrorEvent) for event in following)
    [correction] = _asked(following)
    assert correction.spec.question == stem

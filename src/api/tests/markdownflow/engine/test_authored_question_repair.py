r"""A near copy of an authored question binds to it; out of retries, the learner still gets a control.

Seen in published drill courses (2026-12): a lesson's authored text input wrote `SAR 10H\[DI\]`,
the model asked `SAR 10H[DI]` and was refused; a redo round asked `【回炉 1 / 20】` before the
original question, or no question at all, and was refused; a fourth refusal ended the turn with
no input, leaving the learner nothing to answer.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
from markdownflow.engine import ContentDelta, Engine, InteractionRequest
from pydantic_ai.messages import RetryPromptPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

if TYPE_CHECKING:
    from collections.abc import Callable

    from markdownflow.engine import Event
    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.models.function import AgentInfo

pytestmark = pytest.mark.anyio
StreamChunks = AsyncIterator[str | dict[int, DeltaToolCall]]

ESCAPED = r"第 16 / 22 题：必须先把移位次数送入 ______ 寄存器，所以 SAR 10H\[DI\], 2 是错误的。"
PLAIN = ESCAPED.replace("\\[", "[").replace("\\]", "]")
SECOND = "第 2 / 22 题：设 (AX) = 0FFFFH，执行 INC AX 后 (AX) 是多少？"
SCRIPT = (
    "Ask these questions one at a time.\n\n"
    f"?[ {{{{{ESCAPED}}}}} ...填写空格处的内容]\n\n"
    f"?[ {{{{{SECOND}}}}} ...写出计算过程和结果]\n"
)


def _text(events: list[Event]) -> str:
    return "".join(event.text for event in events if isinstance(event, ContentDelta))


def _asked(events: list[Event]) -> list[InteractionRequest]:
    return [event for event in events if isinstance(event, InteractionRequest)]


def _call(call_id: str, **arguments: object) -> dict[int, DeltaToolCall]:
    return {
        0: DeltaToolCall(
            name="interact", tool_call_id=call_id, json_args=json.dumps(arguments)
        )
    }


def _retried(messages: list[ModelMessage]) -> bool:
    return any(isinstance(part, RetryPromptPart) for part in messages[-1].parts)


async def _run(
    script: Callable[[list[ModelMessage], AgentInfo], StreamChunks],
    lesson: str = SCRIPT,
) -> list[Event]:
    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session(lesson)
    return [event async for event in engine.run_turn(session)]


@pytest.mark.parametrize(
    ("question", "prose", "authored"),
    [
        # The model drops the script's Markdown escapes.
        (PLAIN, PLAIN, ESCAPED),
        # A redo round marks the question it asks again.
        (f"【回炉 1 / 20】{SECOND}", f"【回炉 1 / 20】{SECOND}", SECOND),
        # No question: the stem it just wrote is the one it asks.
        (None, f"再做一次。\n\n【回炉 1 / 20】{SECOND}", SECOND),
    ],
)
async def test_a_near_copy_of_one_authored_question_binds_to_it(
    question: str | None, prose: str, authored: str
) -> None:
    retries = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal retries
        retries += _retried(messages)
        yield prose + "\n"
        arguments: dict[str, object] = {"type": "text", "placeholder": "写出你的答案"}
        if question is not None:
            arguments["question"] = question
        yield _call(f"c{retries}", **arguments)

    events = await _run(script)

    assert retries == 0
    [asked] = _asked(events)
    assert asked.spec.question == authored
    assert asked.spec.variable == authored
    assert not asked.spec.generated_control


async def test_a_question_holding_two_authored_questions_is_still_refused() -> None:
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            yield _call("c1", type="text", question=f"{PLAIN} {SECOND}")
        else:
            yield _call("c2", type="text", question=SECOND)

    events = await _run(script)

    assert attempts == 2
    assert [asked.spec.question for asked in _asked(events)] == [SECOND]


async def test_a_retry_that_restores_the_escapes_shows_the_stem_once() -> None:
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            yield PLAIN + "\n"
            # Matches no authored question: "Set question to the exact text ...".
            yield _call("c1", type="text", question="请回答")
        else:
            yield ESCAPED + "\n"
            yield _call("c2", type="text", question=ESCAPED)

    events = await _run(script)

    assert attempts == 2
    assert _text(events).count("第 16 / 22 题") == 1
    assert [asked.spec.question for asked in _asked(events)] == [ESCAPED]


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
    assert _text(events).count("【回炉 1 / 20】") == 1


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
        "?[{{ 你准备用哪种语言写这个练习？ }} Python | Go | ...填写其他语言]\n"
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


FIRST = "第 1 / 22 题：设 (AX) = 1234H，执行 XCHG AH, AL 后 (AX) 是多少？"
TWO_QUESTIONS = (
    "Ask both questions.\n\n"
    f"?[ {{{{{FIRST}}}}} ...写出结果]\n\n"
    f"?[ {{{{{SECOND}}}}} ...写出结果]\n"
)


@pytest.mark.parametrize("stems_first", [False, True])
async def test_a_question_less_call_binds_the_stem_written_for_it(
    stems_first: bool,
) -> None:
    """With two calls in one response, the one without a question is not given the other's."""

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        first = {"type": "text", "placeholder": "写出结果"}
        second = {
            "type": "text",
            "question": SECOND,
            "placeholder": "写出结果",
        }
        if stems_first:
            yield f"{FIRST}\n{SECOND}\n"
            yield _call("a", **first)
        else:
            yield f"{FIRST}\n"
            yield _call("a", **first)
            yield f"{SECOND}\n"
        yield {
            1: DeltaToolCall(
                name="interact", tool_call_id="b", json_args=json.dumps(second)
            )
        }

    events = await _run(script, TWO_QUESTIONS)

    assert [asked.spec.variable for asked in _asked(events)] == [FIRST, SECOND]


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


def _both(first: dict[str, object], second: dict[str, object]) -> StreamChunks:
    async def chunks() -> StreamChunks:
        yield f"{FIRST}\n{SECOND}\n"
        yield _call("a", **first)
        yield {
            1: DeltaToolCall(
                name="interact", tool_call_id="b", json_args=json.dumps(second)
            )
        }

    return chunks()


async def test_two_question_less_calls_are_not_both_given_the_last_stem() -> None:
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        first: dict[str, object] = {"type": "text", "placeholder": "写出结果"}
        second: dict[str, object] = {"type": "text", "placeholder": "写出结果"}
        if attempts > 1:
            first["question"], second["question"] = FIRST, SECOND
        async for chunk in _both(first, second):
            yield chunk

    events = await _run(script, TWO_QUESTIONS)

    assert attempts == 2
    assert [asked.spec.variable for asked in _asked(events)] == [FIRST, SECOND]


async def test_a_sibling_question_with_other_spacing_still_counts_as_asked() -> None:
    spaced = SECOND.replace("= 0FFFFH", "=  0FFFFH")

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        async for chunk in _both(
            {"type": "text", "placeholder": "写出结果"},
            {"type": "text", "question": spaced, "placeholder": "写出结果"},
        ):
            yield chunk

    events = await _run(script, TWO_QUESTIONS)

    assert [asked.spec.variable for asked in _asked(events)] == [FIRST, SECOND]


async def test_running_out_of_retries_keeps_the_authored_input_hint() -> None:
    lesson = "Ask this.\n\n?[ {{Which result did you get?}} ...Show the calculation]\n"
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

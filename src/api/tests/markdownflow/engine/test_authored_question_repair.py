"""Recover an authored binding from equivalent wording or an unambiguous visible stem."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
from markdownflow.engine import Engine, InteractionRequest, InteractionResponseTurn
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
            yield "Here is the exercise.\n"
            yield _call("c1", type="text", question=f"{PLAIN} {SECOND}")
        else:
            yield _call("c2", type="text", question=SECOND)

    events = await _run(script)

    assert attempts == 2
    assert [asked.spec.question for asked in _asked(events)] == [SECOND]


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


async def test_inferred_binding_still_rejects_a_repeated_answered_question() -> None:
    attempts = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        if _retried(messages):
            assert "just answered" in messages[-1].parts[0].content
            yield SECOND + "\n"
            yield _call("next", type="text", question=SECOND)
            return
        yield PLAIN + "\n"
        yield _call(f"q{attempts}", type="text", placeholder="写出你的答案")

    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session(SCRIPT)
    first = [event async for event in engine.run_turn(session)]
    following = [
        event
        async for event in engine.run_turn(session, InteractionResponseTurn(text="CL"))
    ]

    assert [asked.spec.variable for asked in _asked(first)] == [ESCAPED]
    assert [asked.spec.variable for asked in _asked(following)] == [SECOND]
    assert attempts == 3


async def test_generated_sibling_does_not_claim_an_authored_binding() -> None:
    follow_up = f"Explain your answer to this question: {SECOND}"

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        async for chunk in _both(
            {"type": "text", "placeholder": "写出结果"},
            {"type": "text", "question": follow_up, "generated_control": True},
        ):
            yield chunk

    events = await _run(script, TWO_QUESTIONS)

    assert [asked.spec.variable for asked in _asked(events)] == [SECOND, follow_up]


async def test_questionless_call_excludes_a_sibling_using_its_unique_input_hint() -> (
    None
):
    lesson = (
        "Ask both questions.\n\n"
        f"?[ {{{{{FIRST}}}}} ...First input]\n\n"
        f"?[ {{{{{SECOND}}}}} ...Second input]\n"
    )

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        async for chunk in _both(
            {"type": "text"},
            {
                "type": "text",
                "question": "Write the second answer",
                "placeholder": "Second input",
            },
        ):
            yield chunk

    events = await _run(script, lesson)

    assert [asked.spec.variable for asked in _asked(events)] == [FIRST, SECOND]


@pytest.mark.parametrize(
    "sent_question",
    [PLAIN, f"Redo 1: {PLAIN}", f"Redo 1: {PLAIN} {SECOND}"],
    ids=["equivalent", "redo-prefix", "two-authored-questions"],
)
async def test_authored_wording_conflicting_with_the_hint_requires_a_retry(
    sent_question: str,
) -> None:
    attempts = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            yield "Here is the exercise.\n"
            yield _call(
                "first",
                type="text",
                question=sent_question,
                placeholder="写出计算过程和结果",
            )
        elif attempts == 2:
            assert _retried(messages)
            yield _call(
                "corrected",
                type="text",
                question=ESCAPED,
                placeholder="填写空格处的内容",
            )
        else:
            yield "Received."

    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session(SCRIPT)
    events = [event async for event in engine.run_turn(session)]

    assert attempts == 2
    [asked] = _asked(events)
    assert asked.spec.variable == ESCAPED

    async for _event in engine.run_turn(session, InteractionResponseTurn(text="CL")):
        pass
    assert session.memory == {ESCAPED: "CL"}

"""A retried response does not show the learner prose they already saw.

The course host streams prose as the model writes it. When a tool call in that response is
rejected, the model is asked again and often starts the corrected response by writing the same
prose -- a question stem the learner is already reading. Seen in published drill courses
(2026-12): a fill-in question's stem shown two to four times in a row, about once in twenty
generated text inputs, one copy per rejected `interact` call.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
from markdownflow.engine import ContentDelta, ContinueTurn, Engine, InteractionRequest
from pydantic_ai.messages import RetryPromptPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

if TYPE_CHECKING:
    from collections.abc import Callable

    from markdownflow.engine import Event
    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.models.function import AgentInfo

pytestmark = pytest.mark.anyio
StreamChunks = AsyncIterator[str | dict[int, DeltaToolCall]]

STEM = "【第 1 / 20 题】强化学习中，智能体根据______选择动作。"
SCRIPT = "Ask the fill-in question below with a text input.\n\n" + STEM


def _text(events: list[Event]) -> str:
    return "".join(event.text for event in events if isinstance(event, ContentDelta))


def _call(name: str, call_id: str, **arguments: object) -> dict[int, DeltaToolCall]:
    return {
        0: DeltaToolCall(
            name=name, tool_call_id=call_id, json_args=json.dumps(arguments)
        )
    }


def _retried(messages: list[ModelMessage]) -> bool:
    return any(isinstance(part, RetryPromptPart) for part in messages[-1].parts)


async def _run(
    script: Callable[[list[ModelMessage], AgentInfo], StreamChunks],
) -> list[Event]:
    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session(SCRIPT)
    return [event async for event in engine.run_turn(session)]


@pytest.mark.parametrize("rejections", [1, 2])
async def test_a_retry_that_writes_the_stem_again_shows_it_once(
    rejections: int,
) -> None:
    attempts = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        assert (attempts > 1) == _retried(messages)
        yield STEM + "\n"
        if attempts <= rejections:
            # A text input without a question is refused: "Provide the complete question".
            yield _call(
                "interact", f"c{attempts}", type="text", placeholder="填写空格处的内容"
            )
        else:
            yield _call(
                "interact",
                f"c{attempts}",
                type="text",
                question=STEM,
                placeholder="填写空格处的内容",
            )

    events = await _run(script)

    assert attempts == rejections + 1
    assert _text(events).count("强化学习中") == 1
    assert len([e for e in events if isinstance(e, InteractionRequest)]) == 1


async def test_a_retry_keeps_the_new_text_after_a_repeated_stem() -> None:
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        yield STEM + "\n"
        if attempts == 1:
            yield _call("interact", "c1", type="text", placeholder="填写空格处的内容")
        else:
            yield "写出空格处的一个词。\n"
            yield _call(
                "interact", "c2", type="text", question=STEM, placeholder="填写"
            )

    events = await _run(script)

    assert _text(events) == STEM + "\n" + "写出空格处的一个词。\n"


async def test_a_retry_with_different_prose_is_shown_whole() -> None:
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            yield "第一稿。\n"
            yield _call("interact", "c1", type="text", placeholder="填写空格处的内容")
        else:
            yield STEM + "\n"
            yield _call(
                "interact", "c2", type="text", question=STEM, placeholder="填写"
            )

    events = await _run(script)

    assert _text(events) == "第一稿。\n" + STEM + "\n"


async def test_a_retry_that_repeats_only_part_of_a_sentence_is_not_cut() -> None:
    """Only whole lines or sentences of the rejected text are left out."""
    attempts = 0
    first = "强化学习中，智能体根据策略选择动作。"

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            yield first + "\n"
            yield _call("interact", "c1", type="text", placeholder="填写空格处的内容")
        else:
            yield "强化学习中，奖励来自环境。\n"
            yield _call(
                "interact", "c2", type="text", question=STEM, placeholder="填写"
            )

    events = await _run(script)

    assert _text(events) == first + "\n" + "强化学习中，奖励来自环境。\n"


async def test_a_response_after_a_successful_tool_is_not_filtered() -> None:
    """Only a retry is compared with the response before it."""

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        if any(
            getattr(part, "tool_name", None) == "remember"
            and part.part_kind == "tool-return"
            for part in messages[-1].parts
        ):
            yield "记一句：策略决定动作。\n"
            yield _call("finish", "f", summary="done")
        else:
            yield "记一句：策略决定动作。\n"
            yield _call("remember", "r", key="pace", value="short", scope="session")

    events = await _run(script)

    assert _text(events).count("记一句") == 2


async def test_an_output_retry_that_writes_the_stem_again_shows_it_once() -> None:
    """A response refused by output validation, not a tool, is retried the same way."""
    attempts = 0

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        assert (attempts > 1) == _retried(messages)
        yield STEM + "\n"
        if attempts == 1:
            # A question written as markup instead of a tool call is refused.
            yield '<interact type="text" />\n'
        else:
            yield _call(
                "interact", "c2", type="text", question=STEM, placeholder="填写"
            )

    events = await _run(script)

    assert attempts == 2
    assert _text(events).count("强化学习中") == 1


def _attempts(*prose: str) -> Callable[[list[ModelMessage], AgentInfo], StreamChunks]:
    """Write each prose in turn; every call but the last lacks its question and is refused."""
    attempts = 0

    async def script(_messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        attempts += 1
        yield prose[attempts - 1]
        arguments: dict[str, object] = {"type": "text", "placeholder": "填写"}
        if attempts == len(prose):
            arguments["question"] = STEM
        yield _call("interact", f"c{attempts}", **arguments)

    return script


@pytest.mark.parametrize(
    ("rejected", "retried", "shown"),
    [
        # A sentence end inside a code span, link, or a number is not a place to cut.
        (
            "Read `module.alpha()` next.\n",
            "Read `module.beta()` next.\n",
            "Read `module.beta()` next.",
        ),
        (
            "See [the guide](https://example.com/a.html) first.\n",
            "See [the guide](https://example.com/b.html) first.\n",
            "See [the guide](https://example.com/b.html) first.",
        ),
        ("Use 3.14 radians.\n", "Use 3.15 radians.\n", "Use 3.15 radians."),
        (
            "题目是“哪种寻址方式？”请填写寄存器。\n",
            "题目是“哪种寻址方式？”请填写寻址模式。\n",
            "题目是“哪种寻址方式？”请填写寻址模式。",
        ),
        # Nor is a sentence inside emphasis, which would leave its delimiter unmatched.
        (
            "**Important. Use the old value.**\n",
            "**Important. Use the new value.**\n",
            "**Important. Use the new value.**",
        ),
        # Code is compared as written: a changed fence, indent or escape is a correction.
        (
            "```python\nprint(1)\n```\n",
            "```python\nprint(2)\n```\n",
            "```python\nprint(2)\n```",
        ),
        (
            "```python\nif x:\nprint(x)\n```\n",
            "```python\nif x:\n    print(x)\n```\n",
            "```python\nif x:\n    print(x)\n```",
        ),
        (
            "Code:\n\n    if x:\n    print(x)\n",
            "Code:\n\n    if x:\n        print(x)\n",
            "    if x:\n        print(x)\n",
        ),
        (
            "Code:\n\n    x = 1\n    + 2\n",
            "Code:\n\n    x = 1    + 2\n",
            "    x = 1    + 2\n",
        ),
        ("Match `a\\.b` here.\n", "Match `a.b` here.\n", "Match `a.b` here."),
        # A space between two words is not layout.
        (
            'Type "a b", not "ab".\n',
            'Type "ab", not "a b".\n',
            'Type "ab", not "a b".',
        ),
        # A sentence cut short is a correction too, not a repeat.
        (
            "Translate cat into French or Spanish.\n",
            "Translate cat into French\n",
            "Translate cat into French\n",
        ),
    ],
)
async def test_a_retry_that_corrects_part_of_the_prose_shows_the_whole_correction(
    rejected: str, retried: str, shown: str
) -> None:
    events = await _run(_attempts(rejected, retried))

    text = _text(events)
    assert text.startswith(rejected)
    assert shown in text[len(rejected) :]


async def test_a_retry_that_restores_the_markdown_escapes_shows_the_stem_once() -> None:
    question = r"所以 SAR 10H\[DI\], 2 是错误的。"
    plain = question.replace(r"\[", "[").replace(r"\]", "]")
    events = await _run(_attempts(plain + "\n", question + "\n"))

    assert _text(events) == plain + "\n"
    assert (
        len([event for event in events if isinstance(event, InteractionRequest)]) == 1
    )


async def test_a_stem_repeated_after_two_rejections_is_shown_once() -> None:
    events = await _run(
        _attempts("Draft one.\n", "Revised question.\n", "Revised question.\n")
    )

    assert _text(events) == "Draft one.\nRevised question.\n"


@pytest.mark.parametrize(
    "stem",
    [
        "【第 2 / 20 题】奖励信号来自（______）。",
        "【第 3 / 20 题】每轮约 3~5 步，snake_case 不是强调。",
    ],
)
async def test_a_stem_with_blanks_or_ranges_is_still_left_out_when_repeated(
    stem: str,
) -> None:
    """Underscores of a blank or tildes of a range are not emphasis left open."""
    events = await _run(_attempts(stem + "\n", stem + "\n请作答。\n"))

    assert _text(events) == stem + "\n请作答。\n"


async def test_a_rejection_that_extends_the_one_before_is_remembered_whole() -> None:
    """The start a rejected retry repeated is still part of what it said."""
    events = await _run(
        _attempts(
            "First sentence.\n",
            "First sentence.\nExtra instruction.\n",
            "First sentence.\nExtra instruction.\n",
        )
    )

    assert _text(events) == "First sentence.\nExtra instruction.\n"


async def test_a_stem_held_on_a_continue_is_shown_once_after_a_retry() -> None:
    """On a continue, a short stem is held before it is shown; the retry repeats it."""
    turns = 0
    attempts = 0
    stem = "填空：智能体根据______选择动作。"

    async def script(messages: list[ModelMessage], _info: AgentInfo) -> StreamChunks:
        nonlocal attempts
        if turns == 1:
            yield "先讲到这里。\n"
            return
        attempts += 1
        assert (attempts > 1) == _retried(messages)
        yield stem + "\n"
        arguments: dict[str, object] = {"type": "text", "placeholder": "填写"}
        if attempts > 1:
            arguments["question"] = stem
        yield _call("interact", f"c{attempts}", **arguments)

    engine = Engine(FunctionModel(stream_function=script))
    session = await engine.new_session(SCRIPT)
    turns = 1
    [event async for event in engine.run_turn(session)]
    turns = 2
    events = [event async for event in engine.run_turn(session, ContinueTurn())]

    assert attempts == 2
    assert _text(events).count(stem) == 1
    assert len([e for e in events if isinstance(e, InteractionRequest)]) == 1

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

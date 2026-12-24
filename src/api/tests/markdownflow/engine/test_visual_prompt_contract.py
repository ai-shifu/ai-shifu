"""Check that delivery settings never change the model's teaching instructions."""

import re
from collections.abc import AsyncIterator
from inspect import signature
from typing import Literal

import pytest
from markdownflow import Engine, Prompts, SegmentEnd, load_prompt
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel

pytestmark = pytest.mark.anyio


def test_segmentation_is_not_a_prompt_option() -> None:
    assert "listen_mode" not in signature(Prompts).parameters
    assert "listen_mode" not in signature(Engine.compose_instructions).parameters
    prompts = Prompts(base="Teach the lesson.", syntax="Use the notation.")
    assert prompts.syntax == "Use the notation."


def test_old_positional_prompts_cannot_silently_shift_into_syntax() -> None:
    with pytest.raises(TypeError):
        Prompts("Base", "Old listening instructions", "Script notation")


@pytest.mark.parametrize("render", ["sandbox", "generic", "none"])
async def test_delivery_does_not_change_model_instructions(
    render: Literal["sandbox", "generic", "none"],
) -> None:
    seen: list[str] = []

    async def spy(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator[str]:
        seen.append(messages[0].instructions or "")
        yield "A brief explanation."

    engine = Engine(FunctionModel(stream_function=spy), render=render)
    for listen_mode in (False, True):
        session = await engine.new_session(
            "Show a short cover and explain it.", listen_mode=listen_mode
        )
        events = [event async for event in engine.run_turn(session)]
        assert not any(event.type == "error" for event in events)
        narration = [
            event.narration for event in events if isinstance(event, SegmentEnd)
        ]
        assert narration == (["A brief explanation."] if listen_mode else [])

    assert len(seen) == 2
    assert seen[0] == seen[1]
    instructions = seen[0]
    assert "read aloud to them" not in instructions
    assert "Give every explanation a visual" not in instructions
    if render == "sandbox":
        assert instructions.count(Prompts.default().html_display.strip()) == 1
        return

    assert ("inline styles only" in instructions) is (render == "generic")
    for capability in (
        "full-height shell",
        "fills the stage",
        "min-height:100vh",
        "GSAP",
    ):
        assert capability not in instructions


@pytest.mark.parametrize("name", ["system", "html_display", "html_display_generic"])
def test_visual_guidance_never_asks_the_model_to_infer_delivery(name: str) -> None:
    assert not re.search(
        r"\b(?:reading|listening|listen mode|projection|text-to-speech)\b",
        load_prompt(name),
        re.IGNORECASE,
    )


def test_canvas_layout_follows_the_content() -> None:
    instructions = Prompts.default().html_display
    assert "The root is the canvas itself" in instructions
    assert "natural content height" in instructions
    assert "Keep the minimum on the root only" in instructions
    assert "Do not lock the root to an aspect ratio" in instructions
    assert "Keep short content compact" in instructions
    assert "min-height:100vh" in instructions
    assert "Do not give the root a fixed `height:100vh`" in instructions
    assert "non-negative offsets" in instructions
    assert "complete low-density screen" in instructions
    assert "at least a simple title or key-point card" not in instructions
    assert "No external assets" in instructions

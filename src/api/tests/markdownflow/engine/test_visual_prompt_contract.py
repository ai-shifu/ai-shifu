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
        "Lucide",
        "data-lucide",
        "data-mf-mark",
        "data-mf-draw",
        "RoughNotation",
        "GSAP",
        "data-mf-motion",
    ):
        assert capability not in instructions


@pytest.mark.parametrize("name", ["system", "html_display", "html_display_generic"])
def test_visual_guidance_never_asks_the_model_to_infer_delivery(name: str) -> None:
    assert not re.search(
        r"\b(?:reading|listening|listen mode|projection|text-to-speech)\b",
        load_prompt(name),
        re.IGNORECASE,
    )


def test_sandbox_offers_the_full_lucide_library_and_custom_icons() -> None:
    instructions = Prompts.default().html_display
    assert "full Lucide icon library is available locally" in instructions
    assert "valid kebab-case name" in instructions
    assert '<i data-lucide="cloud-rain"></i>' in instructions
    assert "subset of Lucide icons" not in instructions
    assert "Choose only from:" not in instructions
    assert "Omit the icon when none fits" not in instructions
    assert "inline SVG" in instructions
    assert "symbol or emoji" in instructions
    assert "If unsure of a Lucide name" in instructions
    assert "visible label" in instructions
    assert "clear without the icon" in instructions


def test_canvas_layout_and_motion_follow_the_content() -> None:
    instructions = Prompts.default().html_display
    assert "The root is the canvas itself" in instructions
    assert "natural content height" in instructions
    assert "Keep the minimum on the root only" in instructions
    assert "Do not lock the root to an aspect ratio" in instructions
    assert "Keep short content compact" in instructions
    assert "a compact diagram makes a relationship clearer" in instructions
    assert "min-height:100vh" in instructions
    assert "Do not give the root a fixed `height:100vh`" in instructions
    assert "non-negative offsets" in instructions
    assert "complete low-density screen" in instructions
    assert "at least a simple title or key-point card" not in instructions
    assert 'data-mf-mark="underline"' in instructions
    assert '<span data-mf-mark="circle"' in instructions
    assert "<path data-mf-draw" in instructions
    assert "animate the main objects" in instructions
    assert "stagger" in instructions
    for effect in ("compare", "sequence", "bar", "pop"):
        assert f'data-mf-motion="{effect}"' in instructions
    assert 'data-mf-motion="pop" style="display:inline-block"' in instructions
    assert "on every step" in instructions
    assert "static visual" in instructions
    assert "RoughNotation.annotate" in instructions
    for plugin in ("DrawSVG", "MotionPath", "MorphSVG"):
        assert plugin in instructions
    assert "prefers-reduced-motion: reduce" in instructions
    assert "readable without scripts" in instructions
    assert "No external assets" in instructions
    assert "always DaisyUI" not in instructions
    assert "Prefer an emoji" not in instructions
    assert "single, short entrance animation" not in instructions

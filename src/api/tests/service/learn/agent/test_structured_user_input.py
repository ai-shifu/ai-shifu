"""Submitted answers replay as structured control defaults on both history paths."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from flaskr.api.markdownflow import InteractionSpec
from flaskr.service.learn.agent.interaction_history import structured_user_input
from flaskr.service.learn.agent.rewind import RewindUnavailableError
from flaskr.service.learn.agent.run_agent import _turn_input

_MULTI = {
    "type": "multi_or_text",
    "prompt": "Which apply?",
    "options": [
        {"display": "Apples, pears", "value": "apples, pears"},
        {"display": "Plums", "value": "plums"},
    ],
    "placeholder": "Something else",
}


def test_single_choice_plus_image_survives_execution_and_history() -> None:
    """A single choice must not truncate the attached free-text image answer."""
    marker = (
        "![learner-image](https://images.example/learner-images/" + "a" * 32 + ".png)"
    )
    spec = {**_MULTI, "type": "single_or_text"}
    session = SimpleNamespace(
        started=True,
        pending=[SimpleNamespace(spec=InteractionSpec.model_validate(spec))],
    )
    turn = _turn_input(session, ["plums", "See this: " + marker])
    assert turn.values == ["plums"]
    assert turn.text == "See this: " + marker
    saved = json.loads(structured_user_input(spec, ["plums", "See this: " + marker]))
    assert saved["selectedValues"] == ["plums"]
    assert saved["inputText"] == "See this: " + marker


def test_image_answer_only_uses_the_selected_pending_question() -> None:
    marker = (
        "![learner-image](https://images.example/learner-images/" + "b" * 32 + ".png)"
    )
    session = SimpleNamespace(
        started=True,
        pending=[
            SimpleNamespace(
                tool_call_id="first",
                spec=InteractionSpec.model_validate(
                    {"type": "text", "question": "Explain?"}
                ),
            ),
            SimpleNamespace(
                tool_call_id="second",
                spec=InteractionSpec.model_validate(
                    {**_MULTI, "type": "single_or_text"}
                ),
            ),
        ],
    )
    turn = _turn_input(session, ["plums", marker], "second")
    assert turn.id == "second"
    assert turn.values == ["plums"]
    assert turn.text == marker
    with pytest.raises(RewindUnavailableError):
        _turn_input(session, ["plums", marker], "stale")


def test_choices_containing_commas_stay_separate_values() -> None:
    encoded = structured_user_input(_MULTI, ["apples, pears", "plums", "figs, dates"])
    assert encoded is not None
    assert json.loads(encoded) == {
        "selectedValues": ["apples, pears", "plums"],
        "inputText": "figs, dates",
        "buttonText": "",
    }


def test_single_choice_sets_the_button_text() -> None:
    spec = {**_MULTI, "type": "single"}
    encoded = structured_user_input(spec, ["plums"])
    assert encoded is not None
    assert json.loads(encoded)["buttonText"] == "plums"


def test_navigation_sets_the_button_text() -> None:
    spec = {
        "type": "single",
        "question": "",
        "options": [{"display": "Next step", "value": "continue"}],
    }
    encoded = structured_user_input(spec, ["continue"])
    assert encoded is not None
    assert json.loads(encoded) == {
        "selectedValues": ["continue"],
        "inputText": "",
        "buttonText": "continue",
    }


def test_invalid_spec_has_no_structured_default() -> None:
    assert structured_user_input({"type": "unknown"}, ["yes"]) is None

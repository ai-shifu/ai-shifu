"""Hand the model each authored control already parsed, and recover when it copies the tag.

The model used to read the `?[...]` notation itself and transcribe it into `interact`
arguments. Live runs on DeepSeek V4.1 Flash (2026-12-04, 180 conversations each way) put a
control up without its question 12 times and passed wrong arguments in 5 conversations; with
the parsed arguments handed over, neither happened.
"""

import json
from collections.abc import AsyncIterator

import pytest
from markdownflow.engine import (
    ContentDelta,
    Engine,
    ErrorEvent,
    InteractionRequest,
    InteractionResponseTurn,
    InteractionSpec,
    MessageTurn,
    Option,
    ScriptBundle,
    Session,
)
from markdownflow.engine import engine as engine_module
from markdownflow.engine.engine import Prompts
from markdownflow.engine.interaction_markup import (
    InteractionMarkupFilter,
    authored_interaction_markup,
    contains_interaction_markup,
)
from markdownflow.engine.script import parsed_script, render_first_prompt
from markdownflow.engine.tools import (
    _copies_only_this_control,
    _script_questions,
    control_arguments,
    render_controls_as_arguments,
    static_tool,
)
from markdownflow.syntax.parser.interaction import InteractionParser
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

TAG = (
    '<control>{"question": "Why?", "placeholder": "Explain", "type": "text"}</control>'
)
SPEC = {"type": "text", "question": "Why?", "placeholder": "Explain"}


def _parsed(script: str) -> ScriptBundle:
    return ScriptBundle(script=script, parsed_controls=True)


def _said(events: list[object]) -> str:
    return "".join(e.text for e in events if isinstance(e, ContentDelta))


def _retries(messages: list[ModelMessage]) -> list[str]:
    return [
        str(part.content)
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, RetryPromptPart)
    ]


@pytest.mark.parametrize(
    ("control", "arguments"),
    [
        (
            "?[{{Why?}} ...Explain]",
            {"type": "text", "question": "Why?", "placeholder": "Explain"},
        ),
        (
            "?[%{{ goal }} A | B]",
            {
                "type": "single",
                "question": "goal",
                "options": [{"display": "A"}, {"display": "B"}],
            },
        ),
        (
            "?[%{{slots}} Morning//am || Afternoon//pm]",
            {
                "type": "multi",
                "question": "slots",
                "options": [
                    {"display": "Morning", "value": "am"},
                    {"display": "Afternoon", "value": "pm"},
                ],
            },
        ),
        (
            "?[{{Which?}} A | B | ...Other]",
            {
                "type": "single_or_text",
                "question": "Which?",
                "options": [{"display": "A"}, {"display": "B"}],
                "placeholder": "Other",
            },
        ),
        (
            "?[{{Which ones?}} A || B || ...Other]",
            {
                "type": "multi_or_text",
                "question": "Which ones?",
                "options": [{"display": "A"}, {"display": "B"}],
                "placeholder": "Other",
            },
        ),
        ("?[...Your answer]", {"type": "text", "placeholder": "Your answer"}),
        (
            "?[Next question]",
            {"type": "single", "options": [{"display": "Next question"}]},
        ),
        (
            "?[Ready//go]",
            {"type": "single", "options": [{"display": "Ready", "value": "go"}]},
        ),
        (
            r"?[{{Pick}} A \| B//pipe\|label | C \/\/ D \]//slash\/\/label\]]",
            {
                "type": "single",
                "question": "Pick",
                "options": [
                    {"display": "A | B", "value": "pipe|label"},
                    {"display": "C // D ]", "value": "slash//label]"},
                ],
            },
        ),
    ],
)
def test_a_control_stands_for_the_arguments_the_model_would_have_had_to_write(
    control: str, arguments: dict[str, object]
) -> None:
    (question,) = _script_questions(control)
    assert control_arguments(question) == arguments
    rendered = render_controls_as_arguments(f"Before. {control} After.")
    assert rendered is not None
    assert rendered.startswith("Before. <control>")
    assert rendered.endswith("</control> After.")
    payload = rendered.removeprefix("Before. <control>").removesuffix(
        "</control> After."
    )
    fields = json.loads(payload)
    assert fields == arguments
    assert list(fields)[-1] == "type"
    if "options" in fields:
        assert next(iter(fields)) == "options"
    elif "question" in fields:
        assert next(iter(fields)) == "question"


def test_the_rendered_arguments_keep_the_author_s_language_readable() -> None:
    rendered = render_controls_as_arguments("?[{{你选哪个？}} 甲 | 乙]")
    assert "你选哪个？" in rendered
    assert "甲" in rendered
    assert "\\u" not in rendered


@pytest.mark.parametrize(
    "literal",
    [
        "```md\n?[{{goal}} A | B]\n```",
        "Write `?[{{goal}} A | B]` to ask.",
        "<!-- ?[{{goal}} A | B] -->",
    ],
)
def test_an_example_of_the_notation_is_content_and_stays_as_written(
    literal: str,
) -> None:
    source = literal + "\n\n?[Next]"
    rendered = render_controls_as_arguments(source)
    assert rendered.startswith(literal + "\n\n<control>")
    assert rendered.count("<control>") == 1


def test_the_first_message_carries_the_parsed_controls_only_in_the_script() -> None:
    bundle = ScriptBundle(
        script="Ask. ?[{{Why?}} ...Explain]",
        constraints="Never write ?[Next] yourself.",
        extras={"reference": "An author writes ?[Next] to pause."},
        parsed_controls=True,
    )
    prompt = render_first_prompt(bundle, {})
    assert "<script>\nAsk. " + TAG + "\n</script>" in prompt
    assert "Never write ?[Next] yourself." in prompt
    assert "An author writes ?[Next] to pause." in prompt
    assert bundle.script == "Ask. ?[{{Why?}} ...Explain]"


@pytest.mark.parametrize("size", [1, 3, 7, 1000])
def test_a_copied_tag_and_everything_after_it_never_reaches_the_learner(
    size: int,
) -> None:
    text = "Why does it bend?\n\n" + TAG + "\n\nYou chose A.\n\n" + TAG
    markup = InteractionMarkupFilter()
    shown = "".join(
        markup.feed(text[at : at + size]) for at in range(0, len(text), size)
    )
    shown += markup.flush()
    assert shown == "Why does it bend?\n\n"
    assert markup.invalid
    assert contains_interaction_markup(text, frozenset())


def test_the_next_response_is_shown_again_after_a_copied_tag() -> None:
    markup = InteractionMarkupFilter()
    assert markup.feed("Ask.\n" + TAG + "\nInvented answer.") + markup.settle() == (
        "Ask.\n"
    )
    assert markup.flush() == ""
    assert markup.feed("Why?\n") + markup.flush() == "Why?\n"


@pytest.mark.parametrize(
    "text",
    [
        "The tag <control> is named mid-line.\n",
        "```html\n" + TAG + "\n```\n",
        "    " + TAG + "\n",
        "<controls>not the tag</controls>\n",
    ],
)
def test_text_that_only_resembles_the_tag_is_ordinary_content(text: str) -> None:
    markup = InteractionMarkupFilter()
    assert markup.feed(text) + markup.flush() == text
    assert not markup.invalid


def test_a_tag_the_author_wrote_as_content_is_not_a_copied_control() -> None:
    literals = authored_interaction_markup(
        "Show this line:\n" + TAG + "\n\nThen go on."
    )
    markup = InteractionMarkupFilter(literals)
    text = "Here it is:\n" + TAG + "\nThat is the tag.\n"
    assert markup.feed(text) + markup.flush() == text
    assert not markup.invalid


@pytest.mark.anyio
async def test_a_copied_tag_with_the_real_call_shows_only_the_question() -> None:
    seen: list[str] = []

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        seen.extend(
            part.content
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        )
        yield "Why?\n\n" + TAG
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id="why"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(_parsed("Ask.\n?[{{Why?}} ...Explain]"))
    events = [e async for e in engine.run_turn(session)]
    assert "<script>\nAsk.\n" + TAG + "\n</script>" in seen[0]
    assert "?[" not in seen[0]
    assert _said(events) == "Why?\n\n"
    assert not any(isinstance(e, ErrorEvent) for e in events)
    assert events[-1].reason == "interaction"
    assert session.pending[0].spec.question == "Why?"
    assert session.pending[0].spec.placeholder == "Explain"


@pytest.mark.anyio
async def test_a_copied_tag_alone_is_sent_back_and_asked_through_the_tool() -> None:
    calls = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Why?\n\n" + TAG + "\n\nYou explained it well. Next part."
            return
        (retry,) = _retries(messages)
        assert "<control>" in retry
        assert "No question was created" in retry
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id="why"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Ask.\n?[{{Why?}} ...Explain]\nNext part.")
    )
    events = [e async for e in engine.run_turn(session)]
    assert calls == 2
    assert _said(events) == "Why?\n\n"
    assert len([e for e in events if isinstance(e, InteractionRequest)]) == 1
    assert events[-1].reason == "interaction"
    assert not session.memory


@pytest.mark.anyio
@pytest.mark.parametrize("said", ["", "Not quite: say where the fold is.\n\nWhy?"])
async def test_an_answered_question_is_not_put_again_with_nothing_said(
    said: str,
) -> None:
    calls = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Why?"
        elif calls == 2:
            if said:
                yield said
        else:
            (retry,) = _retries(messages)
            assert "called it again without writing anything" in retry
            yield "That covers it."
            yield {
                0: DeltaToolCall(
                    name="finish", json_args='{"summary":"done"}', tool_call_id="end"
                )
            }
            return
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id=f"why-{calls}"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(_parsed("Ask.\n?[{{Why?}} ...Explain]"))
    [e async for e in engine.run_turn(session)]
    events = [
        e
        async for e in engine.run_turn(
            session, InteractionResponseTurn(text="The fold makes a ridge.")
        )
    ]
    assert not any(isinstance(e, ErrorEvent) for e in events)
    if said:
        # Asking again after saying what fell short is the script's own retry.
        assert calls == 2
        assert events[-1].reason == "interaction"
        assert len(session.pending) == 1
    else:
        assert calls == 3
        assert _said(events) == "That covers it."
        assert not [e for e in events if isinstance(e, InteractionRequest)]
        assert session.finished


@pytest.mark.anyio
async def test_repair_can_change_the_feedback_branch_and_keep_the_answer_key() -> None:
    rule = "Explain the mistake and ask the same question again."
    criterion = "The shape changes."
    retries = []
    calls = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        args = dict(SPEC)
        if calls == 1:
            yield "Why?"
        elif calls == 2:
            yield "The material stays the same. Why?"
            args["feedback"] = {
                "answer_id": "why-1",
                "rule_quote": rule,
                "aspect_limit": 1,
                "accepted_quotes": [],
                "focuses": [
                    {
                        "criterion_quote": criterion,
                        "submission_quote": "The material changes.",
                        "observed_issue": "The learner attributes the change to the material.",
                    }
                ],
            }
        else:
            retries.extend(_retries(messages))
            args["feedback"] = {
                "answer_id": "why-1",
                "phase": "authored_help",
                "submission_quote": "The material changes.",
                "rule_quote": rule,
                "reason": "The author requests another attempt at this answer.",
            }
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(args), tool_call_id=f"why-{calls}"
            )
        }

    engine = Engine(
        FunctionModel(stream_function=model),
        feedback_contract=True,
        stream_answer_feedback=True,
    )
    session = await engine.new_session(
        _parsed(f"?[{{{{Why?}}}} ...Explain]\n{criterion}\n{rule}")
    )
    [e async for e in engine.run_turn(session)]
    events = [
        e
        async for e in engine.run_turn(
            session, InteractionResponseTurn(text="The material changes.")
        )
    ]
    (retry,) = retries
    assert "keep the original question key" in retry
    assert "authored_help" in retry
    assert "structured direction" in retry
    assert _said(events) == "The material stays the same. Why?"
    (pending,) = Session.loads(session.dumps()).pending
    assert pending.spec.variable == "Why?"
    assert not pending.spec.structured_correction


@pytest.mark.anyio
@pytest.mark.parametrize("streaming", [False, True])
async def test_the_last_silent_repeat_can_still_show_the_restored_input(
    streaming: bool,
) -> None:
    calls = 0
    rule = "If the learner is unsure, give a hint and ask again."

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Why?"
        args = dict(SPEC) if calls == 1 else {"type": "text", "question": "Why?"}
        if calls > 1 and streaming:
            args["feedback"] = {
                "answer_id": "why-1",
                "phase": "authored_help",
                "submission_quote": "Unsure",
                "rule_quote": rule,
                "reason": "The learner is unsure.",
            }
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(args), tool_call_id=f"why-{calls}"
            )
        }

    engine = Engine(
        FunctionModel(stream_function=model),
        feedback_contract=streaming,
        stream_answer_feedback=streaming,
    )
    session = await engine.new_session(_parsed(rule + "\n?[{{Why?}} ...Explain]"))
    [e async for e in engine.run_turn(session)]
    events = [
        e
        async for e in engine.run_turn(session, InteractionResponseTurn(text="Unsure"))
    ]
    assert calls == (4 if streaming else 5)
    assert not any(isinstance(e, ErrorEvent) for e in events)
    assert events[-1].reason == "interaction"
    (pending,) = session.pending
    assert pending.spec.placeholder == "Explain"


@pytest.mark.anyio
async def test_a_lesson_does_not_open_on_a_control_with_nothing_said() -> None:
    calls = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 2:
            (retry,) = _retries(messages)
            assert "without writing anything in this turn" in retry
            yield "Paper bends easily when flat.\n\nWhy?"
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id=f"why-{calls}"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Show the paper.\n?[{{Why?}} ...Explain]")
    )
    events = [e async for e in engine.run_turn(session)]
    assert calls == 2
    assert _said(events) == "Paper bends easily when flat.\n\nWhy?"
    assert len([e for e in events if isinstance(e, InteractionRequest)]) == 1
    assert session.pending[0].tool_call_id == "why-2"


@pytest.mark.anyio
async def test_a_host_that_allows_no_retries_still_shows_a_silent_opening_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_retries(function: object, **options: object) -> object:
        return static_tool(function, **{**options, "max_retries": 0})

    monkeypatch.setattr(engine_module, "static_tool", no_retries)

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id="why-1"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Show the paper.\n?[{{Why?}} ...Explain]")
    )
    events = [e async for e in engine.run_turn(session)]
    assert not any(isinstance(e, ErrorEvent) for e in events)
    assert len([e for e in events if isinstance(e, InteractionRequest)]) == 1
    assert session.pending[0].tool_call_id == "why-1"


@pytest.mark.anyio
async def test_prose_counts_when_the_call_reuses_a_rejected_call_id() -> None:
    calls = 0

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            args = {"type": "banana", "question": "Why?"}
        else:
            args = SPEC
            yield "Paper bends easily when flat.\n\nWhy?"
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(args), tool_call_id="why"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Show the paper.\n?[{{Why?}} ...Explain]")
    )
    events = [e async for e in engine.run_turn(session)]
    assert calls == 2
    assert _said(events) == "Paper bends easily when flat.\n\nWhy?"
    assert len([e for e in events if isinstance(e, InteractionRequest)]) == 1


@pytest.mark.anyio
async def test_a_reply_to_a_learner_message_does_not_show_a_control_alone() -> None:
    calls = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 2:
            (retry,) = _retries(messages)
            assert "without writing anything in this turn" in retry
            yield "Paper is pressed plant fibre.\n\nWhy?"
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id=f"why-{calls}"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Show the paper.\n?[{{Why?}} ...Explain]")
    )
    events = [
        e async for e in engine.run_turn(session, MessageTurn(text="What is paper?"))
    ]
    assert calls == 2
    assert _said(events) == "Paper is pressed plant fibre.\n\nWhy?"
    assert len([e for e in events if isinstance(e, InteractionRequest)]) == 1


def test_an_unbound_choice_only_dismisses_its_own_printed_tag() -> None:
    questions = tuple(_script_questions("?[A | B]\n?[C | D]"))
    args = control_arguments(questions[0])
    spec = InteractionSpec(
        type="single", question="", options=[Option(display="A"), Option(display="B")]
    )
    for question, expected in zip(questions, (True, False), strict=True):
        tag = "<control>" + json.dumps(control_arguments(question)) + "</control>"
        response = ModelResponse(
            parts=[TextPart(tag), ToolCallPart("interact", args, "repeat")]
        )
        assert _copies_only_this_control(response, spec, questions) is expected


@pytest.mark.anyio
@pytest.mark.parametrize(("separator", "kind"), [("|", "single"), ("||", "multi")])
async def test_an_unbound_choice_still_needs_an_opening_question(
    separator: str, kind: str
) -> None:
    question = "Which number is odd?"
    calls = 0

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        args = {"type": kind, "options": [{"display": "1"}, {"display": "2"}]}
        if calls == 2:
            assert len(_retries(messages)) == 1
            yield question
            args["question"] = question
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(args), tool_call_id=f"odd-{calls}"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(_parsed(f"{question}\n?[1 {separator} 2]"))
    events = [e async for e in engine.run_turn(session)]
    assert _said(events) == question
    assert calls == 2
    assert [p.tool_call_id for p in session.pending] == ["odd-2"]


@pytest.mark.anyio
async def test_a_single_navigation_button_can_open_without_a_question() -> None:
    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[dict[int, DeltaToolCall]]:
        assert not _retries(messages)
        yield {
            0: DeltaToolCall(
                name="interact",
                json_args='{"type":"single","options":[{"display":"Next"}]}',
                tool_call_id="next",
            )
        }

    engine = Engine(FunctionModel(stream_function=model), pauses_from_notation=True)
    session = await engine.new_session(_parsed("?[Next]"))
    events = [e async for e in engine.run_turn(session)]
    assert events[-1].reason == "interaction"
    assert [p.tool_call_id for p in session.pending] == ["next"]


@pytest.mark.anyio
@pytest.mark.parametrize("parsed", [True, False])
@pytest.mark.parametrize("navigation", [True, False])
async def test_only_a_parsed_navigation_click_opens_a_fresh_question(
    parsed: bool, navigation: bool
) -> None:
    """A restored navigation click has no submission to grade or prior question to reuse."""
    policies = []
    button = {"type": "single", "options": [{"display": "Next", "value": "go"}]}
    if not navigation:
        button["question"] = "Which way?"
        button["options"].append({"display": "Back", "value": "back"})

    async def model(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        policies.append(info.instructions or "")
        first = len(policies) == 1
        if first:
            yield "Ready." if navigation else "Which way?"
        elif _retries(messages):
            yield "Why?"
        yield {
            0: DeltaToolCall(
                name="interact",
                json_args=json.dumps(button if first else SPEC),
                tool_call_id=f"step-{len(policies)}",
            )
        }

    engine = Engine(
        FunctionModel(stream_function=model),
        feedback_contract=True,
        stream_answer_feedback=True,
        pauses_from_notation=True,
    )
    start = "?[Next//go]" if navigation else "?[{{Which way?}} Next//go | Back//back]"
    session = await engine.new_session(
        ScriptBundle(script=start + "\n?[{{Why?}} ...Explain]", parsed_controls=parsed)
    )
    [e async for e in engine.run_turn(session)]
    session = Session.loads(session.dumps())
    events = [
        e
        async for e in engine.run_turn(session, InteractionResponseTurn(values=["go"]))
    ]
    fresh = parsed and navigation
    assert _said(events) == ("Why?" if fresh else "")
    assert len(policies) == (3 if fresh else 2)
    assert (engine.prompts.answer_review.strip() in policies[1]) is not fresh
    assert [p.spec.question for p in session.pending] == ["Why?"]


@pytest.mark.anyio
async def test_a_model_that_never_writes_still_gets_its_control_shown() -> None:
    """The last attempt lets the control through: a bare control beats a failed turn."""
    calls = 0

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id=f"why-{calls}"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Show the paper.\n?[{{Why?}} ...Explain]")
    )
    events = [e async for e in engine.run_turn(session)]
    assert calls > 1
    assert not any(isinstance(e, ErrorEvent) for e in events)
    assert events[-1].reason == "interaction"
    assert len(session.pending) == 1


@pytest.mark.anyio
async def test_a_carried_on_turn_may_open_with_the_control_of_a_written_question() -> (
    None
):
    calls = 0

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Paper bends easily when flat.\n\nWhy?"
            return
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id="why"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Show the paper.\n?[{{Why?}} ...Explain]")
    )
    [e async for e in engine.run_turn(session)]
    events = [e async for e in engine.run_turn(session)]
    assert calls == 2
    assert not any(isinstance(e, ErrorEvent) for e in events)
    assert events[-1].reason == "interaction"


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["multi", "multi_or_text"])
async def test_type_alone_prompts_for_the_missing_choices(kind: str) -> None:
    """Ask for a complete tool call without reconstructing choices from a type."""
    wording = "Which materials?"
    feedback = []
    choices = [{"display": "Glass"}, {"display": "Wood"}]
    args = {"type": kind, "question": wording, "options": choices}
    hint = ""
    if kind == "multi_or_text":
        args["placeholder"] = "Other"
        hint = " || ...Other"

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        retries = _retries(messages)
        feedback.extend(retries)
        if not retries:
            yield wording
        yield {
            0: DeltaToolCall(
                name="interact",
                tool_call_id="repaired" if retries else "missing",
                json_args=json.dumps(args if retries else {"type": kind}),
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("?[{{Which materials?}} Glass || Wood" + hint + "]")
    )
    events = [event async for event in engine.run_turn(session)]
    (message,) = feedback
    assert "options" in message
    assert "entire current control" in message
    assert _said(events) == wording
    (request,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert request.id == "repaired"
    assert [option.display for option in request.spec.options] == ["Glass", "Wood"]


@pytest.mark.anyio
async def test_control_guidance_tracks_the_script_format_per_session() -> None:
    """Only the parsed script supplies ready values for a tool to copy."""
    schemas = []

    async def model(
        _messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        tool = next(t for t in info.function_tools if t.name == "interact")
        schemas.append(tool.parameters_json_schema)
        yield "Why?"
        yield {
            0: DeltaToolCall(
                name="interact", tool_call_id="why", json_args=json.dumps(SPEC)
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    script = "?[{{Why?}} ...Explain]"
    for bundle in (_parsed(script), ScriptBundle(script=script)):
        session = await engine.new_session(bundle)
        events = [event async for event in engine.run_turn(session)]
        assert any(isinstance(event, InteractionRequest) for event in events)
    parsed, notation = schemas
    fields = parsed["properties"]
    assert "every choice" in fields["options"].get("description", "")
    assert "every choice" not in notation["properties"]["options"].get(
        "description", ""
    )
    assert "JSON delimiters" in fields["placeholder"]["description"]
    assert "same answer" in fields["question"]["description"]
    assert "structured direction" in fields["question"]["description"]
    assert "{{...}}" not in fields["question"]["description"]
    assert "{{...}}" in notation["properties"]["question"]["description"]
    assert parsed["required"] == notation["required"]


@pytest.mark.anyio
async def test_parsed_translation_keeps_the_authored_submission_values() -> None:
    """The model can translate display labels without changing either kind of value."""
    schemas = []
    choices = [
        {"display": "Stylo", "value": "Pen"},
        {"display": "Pinceau", "value": "b"},
    ]

    async def model(
        _messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        tool = next(t for t in info.function_tools if t.name == "interact")
        schemas.append(tool.parameters_json_schema)
        yield "Quel outil ?"
        yield {
            0: DeltaToolCall(
                name="interact",
                tool_call_id="tool",
                json_args=json.dumps(
                    {
                        "type": "single_or_text",
                        "question": "Which tool?",
                        "display_question": "Quel outil ?",
                        "options": choices,
                        "placeholder": "Autre",
                    }
                ),
            )
        }

    engine = Engine(FunctionModel(stream_function=model), output_language="fr-FR")
    session = await engine.new_session(
        _parsed("?[{{Which tool?}} Pen | Brush//b | ...Other]")
    )
    events = [event async for event in engine.run_turn(session)]
    (schema,) = schemas
    fields = schema["properties"]
    assert "Translate display labels" in fields["options"].get("description", "")
    assert "original display label" in fields["options"]["description"]
    assert "Translate" in fields["placeholder"]["description"]
    (request,) = [e for e in events if isinstance(e, InteractionRequest)]
    assert request.spec.question == "Which tool?"
    assert request.spec.presented_question == "Quel outil ?"
    assert request.spec.placeholder == "Autre"
    assert [option.model_dump() for option in request.spec.options] == choices


def test_a_host_that_did_not_ask_keeps_the_notation_and_its_prompt() -> None:
    script = "Ask. ?[{{Why?}} ...Explain]"
    assert "<script>\n" + script + "\n</script>" in render_first_prompt(
        ScriptBundle(script=script), {}
    )
    engine = Engine(FunctionModel(stream_function=lambda _m, _i: None))
    notation = engine.compose_instructions(uses_syntax=True)
    parsed = engine.compose_instructions(uses_syntax=True, parsed_controls=True)
    assert engine.prompts.syntax.strip() in notation
    assert "<control>" not in notation
    assert engine.prompts.syntax.strip() not in parsed
    assert "?[" not in engine.prompts.syntax_controls
    assert "Use plain language to describe how to apply an answer" in parsed
    assert "refers to the answer stored under" not in parsed
    assert "Ask that exact question in prose" in engine.prompts.syntax_controls
    assert "the learner could answer from the prose alone" in parsed
    assert (
        "use the full question from this step and keep the identifier in the tool"
        in parsed
    )
    assert "ask the original question again" in parsed
    assert "reuse the original control and question key" in parsed
    assert "Giving a practice task does not itself request a submission" in parsed
    assert "call `interact` with exactly those arguments" in parsed
    assert "never drop an option, add one, or write a placeholder of your own" in parsed


def test_a_stored_session_keeps_the_form_it_started_on() -> None:
    old = ScriptBundle.from_dict({"script": "?[Next]", "constraints": None})
    assert not old.parsed_controls
    assert ScriptBundle.from_dict(_parsed("?[Next]").to_dict()).parsed_controls


def test_a_value_keeps_everything_after_its_first_separator() -> None:
    source = "?[{{Site?}} Docs//https://example.org/docs | Skip//none]"
    [question] = _script_questions(source)
    assert control_arguments(question)["options"] == [
        {"display": "Docs", "value": "https://example.org/docs"},
        {"display": "Skip", "value": "none"},
    ]
    assert '"value": "https://example.org/docs"' in (
        parsed_script(_parsed(source)) or ""
    )


@pytest.mark.anyio
async def test_a_selected_url_value_is_stored_whole() -> None:
    source = "Pick.\n?[{{Site?}} Docs//https://example.org/docs | Skip//none]"
    [question] = _script_questions(source)

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        if any(
            isinstance(part, ToolReturnPart)
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
        ):
            yield "Thanks."
            return
        yield "Where to?"
        yield {
            0: DeltaToolCall(
                name="interact",
                json_args=json.dumps(control_arguments(question)),
                tool_call_id="site",
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(_parsed(source))
    [asked] = [
        e async for e in engine.run_turn(session) if isinstance(e, InteractionRequest)
    ]
    assert [option.value for option in asked.spec.options] == [
        "https://example.org/docs",
        "none",
    ]
    assert asked.spec.variable == "Site?"


@pytest.mark.parametrize(
    "source",
    [
        # The scanner and the syntax parser read these differently.
        "?[{{Which?}} A||B|C]",
        "?[{{Which?}} Wait... | Go...Your reason]",
        # Only the model can fill in a value held in memory.
        "?[{{role}} Primary//{{primary}} | Other//other]",
        # Text the model reproduces character by character.
        "===Use ?[A | B] for a choice.===",
        "!===\nUse ?[A | B] for a choice.\n!===",
        # A fence marker inside a variable reference opens no fence.
        "{{\n```\n}}\n===Use ?[A | B] for a choice.===",
    ],
)
def test_a_lesson_the_host_cannot_stand_behind_keeps_its_notation(source: str) -> None:
    script = "Start.\n?[Next]\n" + source
    bundle = _parsed(script)
    assert parsed_script(bundle) is None
    assert "<script>\n" + script + "\n</script>" in render_first_prompt(bundle, {})


@pytest.mark.parametrize(
    "source",
    [
        "?[{{q}} A//a | B]",
        "?[{{q}} A||B]",
        "?[{{q}} A | B...other]",
        "?[A||B...x]",
        "?[{{q}}...hint]",
        "?[...hint]",
        "?[Next]",
        "?[{{q}} a\\|b | c\\//d//v...h\\.\\.\\.x]",
        "?[{{q}} Docs//https://example.org | Skip//none]",
    ],
)
def test_rendered_arguments_are_what_the_syntax_parser_reads(source: str) -> None:
    rendered = parsed_script(_parsed(source))
    assert rendered is not None
    arguments = json.loads(
        rendered.removeprefix("<control>").removesuffix("</control>")
    )
    grammar = InteractionParser().parse(source)
    assert [
        (option["display"], option.get("value", option["display"]))
        for option in arguments.get("options", [])
    ] == [(button["display"], button["value"]) for button in grammar.get("buttons", [])]
    assert arguments["type"].startswith("multi") == grammar["is_multi_select"]
    assert arguments.get("placeholder") == grammar.get("question")
    assert arguments.get("question") == grammar.get("variable")


@pytest.mark.anyio
@pytest.mark.parametrize("tag", [TAG, '<interact type="text" />'])
@pytest.mark.parametrize("tag_then_call_alone", [False, True])
async def test_a_withheld_tag_is_not_what_the_lesson_opened_with(
    tag: str,
    tag_then_call_alone: bool,
) -> None:
    calls = 0

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield tag
            if tag_then_call_alone:
                return
        if calls == 3:
            yield "Paper bends easily when flat.\n\nWhy?"
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id=f"why-{calls}"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(
        _parsed("Show the paper.\n?[{{Why?}} ...Explain]")
    )
    events = [e async for e in engine.run_turn(session)]
    assert calls == 3
    assert _said(events) == "Paper bends easily when flat.\n\nWhy?"
    assert session.pending[0].tool_call_id == "why-3"


@pytest.mark.anyio
async def test_a_host_on_the_notation_may_open_on_a_control_alone() -> None:
    calls = 0

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal calls
        calls += 1
        yield {
            0: DeltaToolCall(
                name="interact", json_args=json.dumps(SPEC), tool_call_id="why"
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session("Show the paper.\n?[{{Why?}} ...Explain]")
    events = [e async for e in engine.run_turn(session)]
    assert calls == 1
    assert events[-1].reason == "interaction"


@pytest.mark.anyio
async def test_an_option_handed_over_parsed_is_not_read_as_notation_again() -> None:
    # Read as notation, the first option `a\.` would become `a.`, the same as its sibling.
    source = "Pick.\n?[{{Pick?}} a\\\\. | a\\.]"
    [question] = _script_questions(source)
    assert parsed_script(_parsed(source)) is not None

    async def model(
        _messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        yield "Which one?"
        yield {
            0: DeltaToolCall(
                name="interact",
                json_args=json.dumps(control_arguments(question)),
                tool_call_id="pick",
            )
        }

    engine = Engine(FunctionModel(stream_function=model))
    session = await engine.new_session(_parsed(source))
    [asked] = [
        e async for e in engine.run_turn(session) if isinstance(e, InteractionRequest)
    ]
    assert [option.display for option in asked.spec.options] == ["a\\.", "a."]


def test_a_host_that_builds_prompts_by_position_keeps_its_fields() -> None:
    prompts = Prompts("base", "syntax", "sandbox", "generic", "review")
    assert (prompts.html_display, prompts.html_display_generic) == (
        "sandbox",
        "generic",
    )
    assert prompts.answer_review == "review"
    assert prompts.syntax_controls == ""

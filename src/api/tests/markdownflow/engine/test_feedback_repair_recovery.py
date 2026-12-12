"""Answer-feedback repairs: whitespace-blind quotes, the current answer, two attempts."""

import copy
import json
from collections.abc import AsyncIterator

import pytest
from markdownflow.engine import Engine, ErrorEvent, InteractionResponseTurn
from markdownflow.engine.direction import (
    DirectionFeedback,
    FeedbackReview,
    quoted_in,
    shown_direction_control,
    source_excerpt,
)
from markdownflow.engine.feedback_repair import FeedbackRepairError
from pydantic_ai.messages import ModelMessage, RetryPromptPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from .test_direction_feedback import (
    CRITERION,
    DISPLAY,
    QUESTION,
    RULE,
    SCRIPT,
    WRONG,
    _call,
    _collect,
    _direction,
    _text,
)

# The CN production answer of 2026-11-29 had this shape: two sentences on two lines.
ANSWER = "The area peaks at six metres.\nOn either side of six it shrinks."
JOINED = "The area peaks at six metres.On either side of six it shrinks."


def test_quoted_in_ignores_only_whitespace() -> None:
    assert quoted_in(JOINED, ANSWER)
    assert quoted_in("six metres. On  either", ANSWER)
    assert quoted_in("The area peaks\tat six metres.", ANSWER)
    assert quoted_in("第一句。第二句", "第一句。\n第二句。")
    assert quoted_in("第一句。　第二句", "第一句。\n第二句。")
    assert not quoted_in("The area peaks at seven metres.", ANSWER)
    assert not quoted_in(" \n\t", ANSWER)
    assert not quoted_in("", ANSWER)


def test_review_accepts_a_rewrapped_submission_and_rule() -> None:
    sections = {"original": "Line one of the rule.\nLine two of the rule."}
    review = FeedbackReview(
        answer_id="original",
        phase="authored_help",
        submission_quote=JOINED,
        rule_quote="Line one of the rule. Line two of the rule.",
        reason="Incomplete observation.",
    )
    assert review.problem({"original": ANSWER}, sections) is None
    wrong = review.model_copy(update={"submission_quote": "Something never said."})
    assert wrong.problem({"original": ANSWER}, sections) == (
        "review.submission_quote must copy actual returned input exactly"
    )


def test_direction_compares_rewrapped_quotes_as_the_same_excerpt() -> None:
    direction = DirectionFeedback(
        answer_id="original",
        rule_quote=RULE,
        aspect_limit=1,
        accepted_quotes=["The area peaks at six metres."],
        focuses=[
            {
                "criterion_quote": CRITERION,
                "submission_quote": "The area peaks\nat six metres.",
                "observed_issue": "Issue.",
                "guiding_question": "Question?",
            }
        ],
    )
    authored = SCRIPT
    problem = direction.problem(authored, {"original": ANSWER})
    assert problem is not None
    assert problem.startswith("The same exact excerpt cannot be both accepted")
    duplicate = direction.model_copy(
        update={"accepted_quotes": ["six metres.", "six\nmetres."]}
    )
    assert duplicate.problem(authored, {"original": ANSWER}) == (
        "accepted_quotes must contain unique actual submission excerpts"
    )


def _engine(stream: object) -> Engine:
    engine = Engine(
        FunctionModel(stream_function=stream),
        memory_recall=True,
        exercise_statistics=True,
        request_limit=4,
        feedback_contract=True,
    )
    engine.stream_answer_feedback = True
    return engine


def _repair_turn(*quotes: str) -> tuple[Engine, list[str], list[int]]:
    """Ask, then omit the feedback branch, then repair with each quote in turn."""
    calls = [0]
    retries: list[str] = []

    async def stream(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        calls[0] += 1
        if calls[0] == 1:
            yield "Here is the exercise.\n"
            yield _call(
                {
                    "type": "text",
                    "question": "Explain stored-program execution.",
                    "placeholder": "Answer",
                },
                "original",
            )
            return
        args: dict = {
            "type": "text",
            "question": "Next question",
            "placeholder": "Answer",
        }
        if calls[0] == 2:
            # Visible feedback, then the next question without the feedback branch.
            yield "Close: compare the other side as well."
        else:
            retries.append(
                next(
                    str(part.content)
                    for part in messages[-1].parts
                    if isinstance(part, RetryPromptPart)
                )
            )
            args["feedback"] = {
                "answer_id": "original",
                "phase": "accepted",
                "submission_quote": quotes[calls[0] - 3],
                "reason": "The actual answer supports this branch.",
            }
        yield {
            0: DeltaToolCall(
                name="interact",
                json_args=json.dumps(args),
                tool_call_id=f"action-{calls[0]}",
            )
        }

    return _engine(stream), retries, calls


async def _answer(engine: Engine) -> tuple[object, list]:
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    turn = engine.run_turn(session, InteractionResponseTurn(text=ANSWER))
    return session, [event async for event in turn]


@pytest.mark.anyio
async def test_repair_with_a_rewrapped_quote_completes_the_turn() -> None:
    engine, _retries, calls = _repair_turn(JOINED)
    session, events = await _answer(engine)
    assert not any(isinstance(e, ErrorEvent) for e in events), events
    assert calls[0] == 3
    assert session.pending[0].spec.question == "Next question"


@pytest.mark.anyio
async def test_repair_names_the_current_answer_to_quote() -> None:
    engine, retries, _calls = _repair_turn(JOINED)
    await _answer(engine)
    assert "The current answer original is " + json.dumps(ANSWER) in retries[0]
    assert "not from an earlier answer" in retries[0]


@pytest.mark.anyio
async def test_a_second_repair_fixes_a_different_mistake() -> None:
    engine, retries, calls = _repair_turn("An earlier answer.", ANSWER)
    session, events = await _answer(engine)
    assert not any(isinstance(e, ErrorEvent) for e in events), events
    assert calls[0] == 4
    assert "submission_quote must copy actual returned input" in retries[1]
    assert session.pending[0].spec.question == "Next question"


@pytest.mark.anyio
async def test_exhausted_repairs_report_a_fixed_reason() -> None:
    engine, _retries, calls = _repair_turn("Never said.", "Still never said.")
    _session, events = await _answer(engine)
    errors = [e for e in events if isinstance(e, ErrorEvent)]
    assert len(errors) == 1
    assert errors[0].error_type == "FeedbackRepairError"
    assert errors[0].error_reason == "repair_exhausted"
    assert calls[0] == 4


def test_feedback_repair_error_survives_copying() -> None:
    error = copy.deepcopy(FeedbackRepairError("m", reason="repair_exhausted"))
    assert (error.reason, error.message) == ("repair_exhausted", "m")


@pytest.mark.anyio
async def test_direction_derives_its_fixed_control_fields() -> None:
    calls = 0

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Here is the exercise.\n"
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
        else:
            # The original question, a same-language display copy and a new placeholder:
            # each was rejected before, though none of them is the model's to choose.
            yield _call(
                {
                    "type": "text",
                    "question": "Explain it.",
                    "display_question": "Explain it.",
                    "placeholder": "Try again",
                    "feedback": _direction(),
                },
                "correction",
            )

    engine = Engine(
        FunctionModel(stream_function=stream), request_limit=2, feedback_contract=True
    )
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    events = await _collect(
        engine.run_turn(session, InteractionResponseTurn(text=WRONG))
    )
    assert calls == 2
    assert _text(events) == DISPLAY
    spec = session.pending[0].spec
    assert (spec.question, spec.display_question, spec.placeholder) == (
        QUESTION,
        None,
        "Answer",
    )


@pytest.mark.anyio
async def test_a_finish_gets_the_second_repair_too() -> None:
    calls = 0
    quotes = ["Never said.", "Still never said.", ANSWER]

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Here is the exercise.\n"
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
            return
        yield {
            0: DeltaToolCall(
                name="finish",
                json_args=json.dumps(
                    {
                        "summary": "Done",
                        "feedback": {
                            "answer_id": "original",
                            "phase": "accepted",
                            "submission_quote": quotes[calls - 2],
                            "reason": "The actual answer supports this branch.",
                        },
                    }
                ),
                tool_call_id=f"finish-{calls}",
            )
        }

    engine = _engine(stream)
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    events = await _collect(
        engine.run_turn(session, InteractionResponseTurn(text=ANSWER))
    )
    assert calls == 4
    assert session.finished
    assert not any(isinstance(e, ErrorEvent) for e in events)


def test_displayed_quotes_are_the_learners_own_text() -> None:
    answer = "x = a b\ny = ab"
    assert source_excerpt("ab", answer) == "ab"  # exact copies win
    assert source_excerpt("a  b", answer) == "a b"
    assert source_excerpt("b y", answer) == "b\ny"
    assert source_excerpt("missing", answer) is None
    direction = DirectionFeedback(
        answer_id="original",
        rule_quote=RULE,
        aspect_limit=1,
        accepted_quotes=["a  b"],
        focuses=[
            {
                "criterion_quote": CRITERION,
                "submission_quote": "ab",
                "observed_issue": "Issue.",
                "guiding_question": "Question?",
            }
        ],
    )
    # Distinct in the learner's answer, so not the same evidence twice.
    assert direction.problem(SCRIPT, {"original": answer}) is None
    shown = direction.with_source_quotes(answer)
    assert shown.render() == "> ✓ a b\n\n> ab\n\nQuestion?"


def test_exercise_history_reports_the_displayed_direction_control() -> None:
    original = {"type": "text", "question": "Explain it.", "placeholder": "Answer"}

    def correction(answer_id: str, placeholder: str) -> dict:
        return {
            "type": "text",
            "question": "Explain it.",
            "display_question": "Explain it.",
            "placeholder": placeholder,
            "feedback": {**_direction(), "answer_id": answer_id},
        }

    sent = {
        "original": original,
        "first": correction("original", "Try again"),
        "second": correction("first", "Once more"),
    }
    for call_id in ("first", "second"):
        shown = shown_direction_control(sent[call_id], sent.get)
        assert (shown["question"], shown["placeholder"]) == (QUESTION, "Answer")
        assert "display_question" not in shown
    assert shown_direction_control(original, sent.get) is original
    looped = correction("looped", "Loop")
    assert (
        shown_direction_control(looped, {"looped": looped}.get)["placeholder"] == "Loop"
    )


@pytest.mark.anyio
async def test_a_finish_rejected_past_its_repairs_reports_the_reason() -> None:
    calls = 0

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Here is the exercise.\n"
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
            return
        yield {
            0: DeltaToolCall(
                name="finish",
                json_args=json.dumps(
                    {
                        "summary": "Done",
                        "feedback": {
                            "answer_id": "original",
                            "phase": "accepted",
                            "submission_quote": "Never said.",
                            "reason": "The actual answer supports this branch.",
                        },
                    }
                ),
                tool_call_id=f"finish-{calls}",
            )
        }

    engine = _engine(stream)
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    turn = engine.run_turn(session, InteractionResponseTurn(text=ANSWER))
    errors = [e async for e in turn if isinstance(e, ErrorEvent)]
    assert [(e.error_type, e.error_reason) for e in errors] == [
        ("FeedbackRepairError", "repair_exhausted")
    ]
    assert calls == 4


@pytest.mark.anyio
async def test_exercise_history_uses_the_restored_authored_placeholder() -> None:
    script = SCRIPT.replace("?[...Answer]", "?[{{Explain it.}} ...Answer hint]")
    calls = 0
    pages: list[str] = []

    async def stream(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield "Here is the exercise.\n"
            # No placeholder: the host restores the author's hint.
            yield _call({"type": "text", "question": "Explain it."}, "original")
        elif calls == 2:
            yield _call(
                {
                    "type": "text",
                    "question": "Explain it.",
                    "placeholder": "Try again",
                    "feedback": _direction(),
                },
                "correction",
            )
        elif calls == 3:
            yield {
                0: DeltaToolCall(
                    name="read_exercise_history",
                    json_args=json.dumps({"offset": 0}),
                    tool_call_id="history",
                )
            }
        else:
            pages.extend(
                str(part.content)
                for message in messages
                for part in message.parts
                if isinstance(part, ToolReturnPart)
                and part.tool_name == "read_exercise_history"
            )
            yield {
                0: DeltaToolCall(
                    name="finish",
                    json_args=json.dumps(
                        {
                            "summary": "Done",
                            "feedback": {
                                "answer_id": "correction",
                                "phase": "accepted",
                                "submission_quote": "stored",
                                "reason": "The actual answer supports this branch.",
                            },
                        }
                    ),
                    tool_call_id="finish",
                )
            }

    engine = Engine(
        FunctionModel(stream_function=stream),
        request_limit=6,
        feedback_contract=True,
        exercise_statistics=True,
    )
    engine.stream_answer_feedback = True
    session = await engine.new_session(script)
    await _collect(engine.run_turn(session))
    await _collect(engine.run_turn(session, InteractionResponseTurn(text=WRONG)))
    assert session.pending[0].spec.placeholder == "Answer hint"
    await _collect(
        engine.run_turn(session, InteractionResponseTurn(text="It is stored first."))
    )
    records = json.loads(json.loads(pages[0])["text"])
    shown = records[0]["following_interaction"]
    assert (shown["question"], shown["placeholder"]) == (QUESTION, "Answer hint")
    assert records[1]["question"]["placeholder"] == "Answer hint"

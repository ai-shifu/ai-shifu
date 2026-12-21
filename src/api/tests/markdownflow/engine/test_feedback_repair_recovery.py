"""Answer-feedback repairs: whitespace-blind quotes, the current answer, two attempts."""

import copy
import json
from collections.abc import AsyncIterator

import pytest
from markdownflow.engine import Engine, ErrorEvent, InteractionResponseTurn, Session
from markdownflow.engine.direction import (
    DirectionFeedback,
    FeedbackReview,
    quoted_in,
    source_excerpt,
)
from markdownflow.engine.feedback_repair import FeedbackRepairError
from pydantic_ai.messages import ModelMessage, RetryPromptPart, TextPart, ToolReturnPart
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
async def test_direction_preserves_its_question_and_restores_the_original_control() -> (
    None
):
    calls = 0

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
        else:
            yield DISPLAY
            yield _call(
                {
                    "type": "text",
                    "question": QUESTION,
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
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize(
    "invalid", ["missing_prose", "copied_question", "missing_then_copied"]
)
async def test_correction_repairs_only_teaching_that_has_not_been_shown(
    streaming: bool,
    invalid: str,
) -> None:
    """Preserve the original answer and show exactly one correction across a retry."""
    original = "Explain it."
    calls = 0
    final_call = 4 if invalid == "missing_then_copied" else 3

    async def stream(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield _call(
                {"type": "text", "question": original, "placeholder": "Answer"},
                "original",
            )
            return
        assert calls <= final_call
        if streaming and calls > 2:
            prompt = next(
                str(p.content)
                for p in messages[-1].parts
                if isinstance(p, RetryPromptPart)
            )
            if calls == 3 and invalid != "copied_question":
                assert "Write the complete correction" in prompt
                assert "Do not write any prose" not in prompt
            else:
                assert "Do not write any prose" in prompt
        silent = calls == 2 and invalid != "copied_question"
        if not silent:
            yield DISPLAY
        question = original if not silent and calls < final_call else QUESTION
        yield _call(
            {"type": "text", "question": question, "feedback": _direction()},
            f"bad-{calls}" if calls < final_call else "correction",
        )

    engine = Engine(
        FunctionModel(stream_function=stream),
        memory_admission=True,
        feedback_contract=True,
        stream_answer_feedback=streaming,
    )
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    events = await _collect(
        engine.run_turn(session, InteractionResponseTurn(text=WRONG))
    )
    assert calls == final_call
    assert _text(events) == DISPLAY
    restored = Session.loads(session.dumps())
    assert restored.memory == {original: WRONG}
    (pending,) = restored.pending
    assert pending.tool_call_id == "correction"
    assert pending.spec.question == QUESTION
    assert pending.spec.source_question == original
    assert [
        part.content
        for message in restored.messages
        for part in message.parts
        if isinstance(part, TextPart)
    ] == [DISPLAY]


@pytest.mark.anyio
async def test_a_silent_direction_exhausts_repairs_without_an_orphan_control() -> None:
    calls = 0

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
            return
        yield _call(
            {"type": "text", "question": QUESTION, "feedback": _direction()},
            f"silent-{calls}",
        )

    engine = _engine(stream)
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    turn = engine.run_turn(session, InteractionResponseTurn(text=WRONG))
    events = [event async for event in turn]
    errors = [e for e in events if isinstance(e, ErrorEvent)]
    assert [(e.error_type, e.error_reason) for e in errors] == [
        ("FeedbackRepairError", "repair_exhausted")
    ]
    assert calls == 4
    assert not _text(events)
    assert not any(e.type == "interaction.request" for e in events)
    assert not any(p.tool_call_id.startswith("silent-") for p in session.pending)


@pytest.mark.anyio
@pytest.mark.parametrize("repair", ["finish", "both", "printed_control"])
async def test_silent_invalid_direction_can_reassess_the_final_answer(
    repair: str,
) -> None:
    """A rejected branch does not commit the lesson to another correction."""
    script = (
        f"{RULE}\n\n## Execution\nExplain it.\n?[...Answer]\n\n"
        f"{CRITERION}\nConfirm a complete answer and finish."
    )
    answer = "The program must be stored in memory before it runs."
    confirmation = "Correct. Storage comes before execution."
    calls = 0
    prompts: list[str] = []

    async def stream(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
        elif calls == 2:
            if repair == "printed_control":
                yield '<interact type="text" placeholder="Answer" />'
            direction = _direction()
            direction["aspect_limit"] = None
            direction["focuses"][0]["submission_quote"] = answer
            yield _call(
                {"type": "text", "question": QUESTION, "feedback": direction},
                "invalid",
            )
        else:
            assert calls == 3
            prompts.extend(
                str(p.content)
                for p in messages[-1].parts
                if isinstance(p, RetryPromptPart)
            )
            if repair == "finish":
                yield confirmation
            feedback = {
                "answer_id": "original",
                "phase": "accepted",
                "submission_quote": answer,
                "reason": "The answer already explains prior memory storage.",
            }
            tools = {
                0: DeltaToolCall(
                    name="finish",
                    json_args=json.dumps({"summary": "Done", "feedback": feedback}),
                    tool_call_id="finish",
                )
            }
            if repair == "both":
                tools[1] = _call(
                    {"type": "text", "question": QUESTION, "feedback": feedback},
                    "extra",
                )[0]
            yield tools

    engine = _engine(stream)
    session = await engine.new_session(script)
    await _collect(engine.run_turn(session))
    turn = engine.run_turn(session, InteractionResponseTurn(text=answer))
    events = [event async for event in turn]
    errors = [e.error_reason for e in events if isinstance(e, ErrorEvent)]
    assert calls == 3
    assert not any(e.type == "interaction.request" for e in events)
    if repair == "finish":
        assert not errors
        assert session.finished
        assert _text(events) == confirmation
        assert "interact or finish" in prompts[0]
    else:
        assert errors == ["repair_wrong_tools"]
        assert not session.finished
        if repair == "printed_control":
            assert "interact or finish" not in prompts[0]


@pytest.mark.anyio
async def test_a_finish_gets_the_second_repair_too() -> None:
    calls = 0
    quotes = ["Never said.", "Still never said.", ANSWER]

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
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


def test_evidence_matching_preserves_distinct_source_excerpts() -> None:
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
            }
        ],
    )
    # Distinct in the learner's answer, so not the same evidence twice.
    assert direction.problem(SCRIPT, {"original": answer}) is None
    assert direction.accepted_quotes == ["a  b"]
    assert direction.focuses[0].submission_quote == "ab"


@pytest.mark.anyio
async def test_a_finish_rejected_past_its_repairs_reports_the_reason() -> None:
    calls = 0

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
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
@pytest.mark.parametrize("authored_placeholder", [False, True])
@pytest.mark.parametrize("reused_key", [None, "Explain it.", QUESTION])
async def test_exercise_history_reports_the_displayed_correction_controls(
    authored_placeholder: bool,
    reused_key: str | None,
) -> None:
    """Use the persisted controls even when the raw tools supplied different hints."""
    script = SCRIPT
    original = {"type": "text", "question": "Explain it."}
    if authored_placeholder:
        script = SCRIPT.replace("?[...Answer]", "?[{{Explain it.}} ...Answer hint]")
    else:
        original["placeholder"] = "Answer"
    expected_hint = "Answer hint" if authored_placeholder else "Answer"
    calls = 0
    pages: list[str] = []
    questions = (QUESTION, "Where must that instruction be before execution?")
    history_request = 4 if reused_key is None else 5

    async def stream(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield _call(original, "original")
        elif calls < history_request:
            rejected = calls == 3 and reused_key is not None
            question = questions[0] if calls == 2 else questions[1]
            if calls <= 3:
                yield question
            yield _call(
                {
                    "type": "text",
                    "question": reused_key if rejected else question,
                    "display_question": "Explain it.",
                    "placeholder": "Try again" if calls == 2 else "Once more",
                    "feedback": {
                        **_direction(),
                        "answer_id": "original" if calls == 2 else "first",
                    },
                },
                "rejected" if rejected else "first" if calls == 2 else "second",
            )
        elif calls == history_request:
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
                                "answer_id": "second",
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
    for call_id, question in zip(("first", "second"), questions, strict=True):
        events = await _collect(
            engine.run_turn(session, InteractionResponseTurn(text=WRONG))
        )
        assert _text(events) == question
        session = Session.loads(session.dumps())
        spec = session.interaction_specs[call_id]
        assert spec == session.pending[0].spec
        assert spec.source_question == original["question"]
        assert (spec.question, spec.display_question, spec.placeholder) == (
            question,
            None,
            expected_hint,
        )
    await _collect(
        engine.run_turn(session, InteractionResponseTurn(text="It is stored first."))
    )
    records = json.loads(json.loads(pages[0])["text"])
    assert len(records) == 3
    for index, question in enumerate(questions):
        assert records[index]["following_teaching"] == [question]
        for shown in (
            records[index]["following_interaction"],
            records[index + 1]["question"],
        ):
            assert (shown["question"], shown["placeholder"]) == (
                question,
                expected_hint,
            )
            assert not shown.get("display_question")


@pytest.mark.anyio
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("statement_only", [False, True], ids=["mismatch", "statement"])
async def test_correction_requires_the_question_in_visible_prose(
    streaming: bool, statement_only: bool
) -> None:
    """A control must collect the answer to the question the learner actually saw."""
    statement = "You identified the program."
    teaching = f"{statement}\n\n{QUESTION}"
    calls = 0

    async def stream(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
            return
        if calls == 2:
            yield statement if statement_only else teaching
            question = QUESTION if statement_only else "When does execution finish?"
            yield _call(
                {"type": "text", "question": question, "feedback": _direction()},
                "rejected",
            )
            return
        assert calls == 3
        retry = next(p for p in messages[-1].parts if isinstance(p, RetryPromptPart))
        if streaming:
            assert "replace the rejected `question`" in str(retry.content)
            assert "copy the visible question verbatim" in str(retry.content)
            assert statement in str(retry.content)
            assert (QUESTION in str(retry.content)) is (not statement_only)
        else:
            assert statement not in str(retry.content)
        if not streaming:
            yield DISPLAY
        elif statement_only:
            assert "Do not write any prose" not in str(retry.content)
            yield QUESTION
        yield _call(
            {"type": "text", "question": QUESTION, "feedback": _direction()},
            "repaired",
        )

    engine = Engine(
        FunctionModel(stream_function=stream),
        feedback_contract=True,
        stream_answer_feedback=streaming,
    )
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    events = await _collect(
        engine.run_turn(session, InteractionResponseTurn(text=WRONG))
    )
    assert calls == 3
    assert [e.id for e in events if e.type == "interaction.request"] == ["repaired"]
    shown = _text(events)
    assert shown.split() == (teaching if streaming else DISPLAY).split()
    assert [
        e.prepared_content
        for e in events
        if e.type == "content.delta" and e.prepared_content
    ] == [shown]
    restored = Session.loads(session.dumps())
    (pending,) = restored.pending
    assert (pending.tool_call_id, pending.spec.question) == ("repaired", QUESTION)
    assert "rejected" not in restored.interaction_specs
    saved = [
        part.content
        for message in restored.messages
        for part in message.parts
        if isinstance(part, TextPart)
    ]
    expected = [statement, QUESTION] if statement_only else [teaching]
    assert saved == (expected if streaming else [DISPLAY])


@pytest.mark.anyio
@pytest.mark.parametrize("streaming", [False, True])
async def test_formatted_correction_matches_the_plain_question(streaming: bool) -> None:
    """Inline emphasis and a soft line break do not change the visible question."""
    teaching = "Where does the **processor** obtain\nits first instruction?"
    calls = 0

    async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield _call(
                {"type": "text", "question": "Explain it.", "placeholder": "Answer"},
                "original",
            )
        else:
            yield teaching
            yield _call(
                {"type": "text", "question": QUESTION, "feedback": _direction()},
                "correction",
            )

    engine = Engine(
        FunctionModel(stream_function=stream),
        feedback_contract=True,
        stream_answer_feedback=streaming,
    )
    session = await engine.new_session(SCRIPT)
    await _collect(engine.run_turn(session))
    events = await _collect(
        engine.run_turn(session, InteractionResponseTurn(text=WRONG))
    )
    assert calls == 2
    assert _text(events) == teaching
    assert session.pending[0].spec.question == QUESTION

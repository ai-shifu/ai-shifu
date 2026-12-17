"""Keep follow-up context anchored to the visible classroom conversation."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.learn.ask.context import (
    build_follow_up_conversation_context,
    load_follow_up_history,
)
from flaskr.service.learn.elements.history import get_listen_element_record
from flaskr.service.learn.elements.legacy_record_builder import LegacyLearnRecord
from flaskr.service.learn.elements.payloads import _serialize_payload
from flaskr.service.learn.learn_dtos import ElementDTO, ElementPayloadDTO
from flaskr.service.learn.models import LearnGeneratedBlock, LearnGeneratedElement
from flaskr.service.shifu.consts import (
    BLOCK_TYPE_MDANSWER_VALUE,
    BLOCK_TYPE_MDASK_VALUE,
    BLOCK_TYPE_MDCONTENT_VALUE,
    BLOCK_TYPE_MDINTERACTION_VALUE,
)

from tests.common.fixtures.model_factories import (
    make_generated_block,
    make_generated_element,
    make_progress_record,
)

if TYPE_CHECKING:
    from flask import Flask


def _seed_classroom(*, sidecars: bool = True) -> LearnGeneratedElement:
    scope = uuid.uuid4().hex
    fields = {
        "progress_record_bid": scope,
        "user_bid": f"user-{scope}",
        "shifu_bid": f"course-{scope}",
        "outline_item_bid": f"lesson-{scope}",
    }

    def block(
        content: str, block_type: int, **overrides: object
    ) -> LearnGeneratedBlock:
        row = make_generated_block(
            **(fields | overrides),
            generated_block_bid=uuid.uuid4().hex,
            type=block_type,
            generated_content=content,
            status=1,
        )
        db.session.add(row)
        db.session.flush()
        return row

    with unit_of_work():
        block("Earlier explanation", BLOCK_TYPE_MDCONTENT_VALUE)
        block("My actual answer", BLOCK_TYPE_MDINTERACTION_VALUE)
        for field in fields:
            block(f"Foreign {field}", BLOCK_TYPE_MDCONTENT_VALUE, **{field: "other"})
        block("Deleted explanation", BLOCK_TYPE_MDCONTENT_VALUE, deleted=1)
        retired = block("Retired explanation", BLOCK_TYPE_MDCONTENT_VALUE)
        retired.status = 0
        block("Unrelated question", BLOCK_TYPE_MDASK_VALUE)
        block("Unrelated follow-up", BLOCK_TYPE_MDANSWER_VALUE)
        anchor_block = block(
            "Anchor plus later text in the same turn", BLOCK_TYPE_MDCONTENT_VALUE
        )
        anchor_block.generation_prompt = "PRIVATE MODEL PROMPT"
        anchor_block.block_content_conf = "PRIVATE SCRIPT CONFIG"
        anchor = make_generated_element(
            **fields,
            element_bid=uuid.uuid4().hex,
            generated_block_bid=anchor_block.generated_block_bid,
            element_type="text",
            content_text="Selected anchor",
            is_final=1,
        )
        db.session.add(anchor)
        if sidecars:
            for index, (kind, text) in enumerate(
                [("ask", "Earlier question"), ("answer", "Earlier reply")], 1
            ):
                db.session.add(
                    make_generated_element(
                        **fields,
                        element_bid=uuid.uuid4().hex,
                        element_type=kind,
                        content_text=text,
                        sequence_number=index,
                        payload=_serialize_payload(
                            ElementPayloadDTO(anchor_element_bid=anchor.element_bid)
                        ),
                    )
                )
        block("Future lesson text", BLOCK_TYPE_MDCONTENT_VALUE)
        block("Future learner answer", BLOCK_TYPE_MDINTERACTION_VALUE)
    return anchor


@pytest.mark.parametrize("sidecars", [False, True])
def test_anchor_includes_prior_teaching_and_real_answers_only(
    app: Flask, sidecars: bool
) -> None:
    """Completed classroom blocks precede the exact selected text and its own sidecar."""
    with app.app_context():
        anchor = _seed_classroom(sidecars=sidecars)
        before = (
            LearnGeneratedBlock.query.count(),
            LearnGeneratedElement.query.count(),
        )
        history = load_follow_up_history(
            progress_record_bid=anchor.progress_record_bid,
            anchor_element_bid=anchor.element_bid,
            max_history_messages=10,
        )
        expected = [
            {"role": "assistant", "content": "Earlier explanation"},
            {"role": "user", "content": "My actual answer"},
            {"role": "assistant", "content": "Selected anchor"},
        ]
        if sidecars:
            expected.extend(
                [
                    {"role": "user", "content": "Earlier question"},
                    {"role": "assistant", "content": "Earlier reply"},
                ]
            )
        assert history == expected
        assert (
            LearnGeneratedBlock.query.count(),
            LearnGeneratedElement.query.count(),
        ) == before


@pytest.mark.parametrize("identified", [True, False])
def test_follow_up_history_includes_sidecars_from_repeated_controls(
    app: Flask, identified: bool
) -> None:
    """Asking on the reloaded original includes the earlier reply on its alias."""
    ids = [uuid.uuid4().hex for _ in range(8)]
    progress, user, course, lesson, original, repeated, first_block, next_block = ids
    scope = {
        "progress_record_bid": progress,
        "user_bid": user,
        "shifu_bid": course,
        "outline_item_bid": lesson,
    }
    with app.app_context():
        with unit_of_work():
            db.session.add(make_progress_record(**scope))
            for index, (element_bid, block_bid) in enumerate(
                ((original, first_block), (repeated, next_block))
            ):
                checkpoint = {
                    "pending": [{"tool_call_id": "question"}] if index else []
                }
                db.session.add(
                    make_generated_block(
                        **scope,
                        generated_block_bid=block_bid,
                        type=BLOCK_TYPE_MDCONTENT_VALUE,
                        status=1,
                        block_content_conf=json.dumps(
                            {
                                "agent_turn": {
                                    "version": 1,
                                    "checkpoint": checkpoint,
                                    "answered_question_id": None,
                                    **(
                                        {"question_ids": ["question"]}
                                        if identified
                                        else {}
                                    ),
                                }
                            }
                        ),
                    )
                )
                db.session.add(
                    make_generated_element(
                        **scope,
                        element_bid=element_bid,
                        generated_block_bid=block_bid,
                        element_type="interaction",
                        content_text="A pending question",
                        is_final=1,
                    )
                )
            for anchor_bid, kind, content in (
                (original, "ask", "Earlier question"),
                (original, "answer", "Earlier reply"),
                (repeated, "ask", "Question on the repeated control"),
                (repeated, "answer", "Reply on the repeated control"),
                (uuid.uuid4().hex, "answer", "Unrelated reply"),
            ):
                db.session.add(
                    make_generated_element(
                        **scope,
                        element_bid=uuid.uuid4().hex,
                        element_type=kind,
                        content_text=content,
                        is_final=1,
                        payload=_serialize_payload(
                            ElementPayloadDTO(anchor_element_bid=anchor_bid)
                        ),
                    )
                )
            other_progress = uuid.uuid4().hex
            db.session.add(
                make_progress_record(
                    **{**scope, "progress_record_bid": other_progress},
                    block_position=1,
                )
            )
            for field in scope:
                db.session.add(
                    make_generated_element(
                        **{
                            **scope,
                            field: other_progress
                            if field == "progress_record_bid"
                            else uuid.uuid4().hex,
                        },
                        element_bid=uuid.uuid4().hex,
                        element_type="answer",
                        content_text=f"Foreign {field}",
                        is_final=1,
                        payload=_serialize_payload(
                            ElementPayloadDTO(anchor_element_bid=repeated)
                        ),
                    )
                )
        messages = load_follow_up_history(
            progress_record_bid=progress,
            anchor_element_bid=original,
            max_history_messages=10,
        )
        assert [item["content"] for item in messages] == [
            "A pending question",
            "Earlier question",
            "Earlier reply",
        ] + (
            ["Question on the repeated control", "Reply on the repeated control"]
            if identified
            else []
        )

        def no_legacy_record(*_args: object, **_kwargs: object) -> LegacyLearnRecord:
            return LegacyLearnRecord(records=[])

        record = get_listen_element_record(
            app=app,
            shifu_bid=course,
            outline_bid=lesson,
            user_bid=user,
            include_non_navigable=True,
            build_record_from_legacy=lambda _record: pytest.fail(
                "Expected stored elements"
            ),
            load_fallback_record=no_legacy_record,
            build_legacy_record_for_progress_fn=no_legacy_record,
        )
        assert record.events is not None
        replay_elements = [
            event.content
            for event in record.events
            if isinstance(event.content, ElementDTO)
        ]
        assert (
            repeated in [element.element_bid for element in replay_elements]
        ) is not identified
        assert (
            repeated in [element.element_bid for element in record.elements]
        ) is not identified
        original_control = next(
            element for element in record.elements if element.element_bid == original
        )
        assert [item["content"] for item in original_control.payload.asks] == [
            "Earlier question",
            "Earlier reply",
        ] + (
            ["Question on the repeated control", "Reply on the repeated control"]
            if identified
            else []
        )
        replay_anchors = {
            element.content_text: element.payload.anchor_element_bid
            for element in replay_elements
            if element.payload is not None
        }
        expected_anchor = original if identified else repeated
        assert replay_anchors["Question on the repeated control"] == expected_anchor
        assert replay_anchors["Reply on the repeated control"] == expected_anchor
        assert replay_anchors["Foreign progress_record_bid"] == repeated


@pytest.mark.parametrize("limit", [-1, 0, 1, 2, 3, 4])
def test_anchor_budget_prioritizes_recent_sidecar_then_classroom(
    app: Flask, limit: int
) -> None:
    """The anchor is always retained while older classroom turns share the existing limit."""
    with app.app_context():
        anchor = _seed_classroom()
        history = load_follow_up_history(
            progress_record_bid=anchor.progress_record_bid,
            anchor_element_bid=anchor.element_bid,
            max_history_messages=limit,
        )
        extras = max(0, limit)
        expected = []
        if extras >= 4:
            expected.append({"role": "assistant", "content": "Earlier explanation"})
        if extras >= 3:
            expected.append({"role": "user", "content": "My actual answer"})
        expected.append({"role": "assistant", "content": "Selected anchor"})
        if extras >= 2:
            expected.append({"role": "user", "content": "Earlier question"})
        if extras >= 1:
            expected.append({"role": "assistant", "content": "Earlier reply"})
        assert history == expected
        assert len(history) <= extras + 1


def test_anchor_cannot_load_another_progress_history(app: Flask) -> None:
    """An element outside the requested learning attempt provides no conversation."""
    with app.app_context():
        anchor = _seed_classroom()
        assert (
            load_follow_up_history(
                progress_record_bid="different-progress",
                anchor_element_bid=anchor.element_bid,
                max_history_messages=10,
            )
            == []
        )


@pytest.mark.parametrize("change", ["delete", "retire", "unlink", "blank"])
def test_missing_active_anchor_block_keeps_only_selected_text_and_sidecar(
    app: Flask, change: str
) -> None:
    """Partial or legacy data must never fall back to the latest unrelated lesson rows."""
    with app.app_context():
        anchor = _seed_classroom()
        with unit_of_work():
            row = LearnGeneratedBlock.query.filter_by(
                generated_block_bid=anchor.generated_block_bid
            ).one()
            if change == "delete":
                row.deleted = 1
            elif change == "retire":
                row.status = 0
            else:
                anchor.generated_block_bid = (
                    "" if change == "blank" else "missing-block"
                )
        assert load_follow_up_history(
            progress_record_bid=anchor.progress_record_bid,
            anchor_element_bid=anchor.element_bid,
            max_history_messages=10,
        ) == [
            {"role": "assistant", "content": "Selected anchor"},
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier reply"},
        ]


@pytest.mark.parametrize("voice", [False, True])
def test_shared_prompts_use_visible_classroom_history_for_both_transports(
    app: Flask, voice: bool
) -> None:
    """LLM and external providers receive the same scoped classroom conversation."""
    with app.app_context():
        anchor = _seed_classroom()
        result = build_follow_up_conversation_context(
            app,
            user_info=SimpleNamespace(user_id=anchor.user_bid),
            shifu_bid=anchor.shifu_bid,
            outline_item_bid=anchor.outline_item_bid,
            progress_record_bid=anchor.progress_record_bid,
            follow_up_info=SimpleNamespace(ask_prompt="{shifu_system_message}"),
            course_system_prompt=None if voice else "Course instructions",
            fallback_system_prompt="Voice instructions" if voice else None,
            use_learner_language=False,
            runtime_language="en-US",
            runtime_profiles={},
            anchor_element_bid=anchor.element_bid,
        )
        expected = [
            {"role": "assistant", "content": "Earlier explanation"},
            {"role": "user", "content": "My actual answer"},
            {"role": "assistant", "content": "Selected anchor"},
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier reply"},
        ]
        assert result.llm_messages[1:] == result.provider_messages[1:] == expected
        assert (
            "Voice instructions" if voice else "Course instructions"
        ) in result.system_instruction


@pytest.mark.parametrize("preview_mode", [False, True])
@pytest.mark.parametrize("learning_mode", ["read", "listen"])
def test_live_entry_keeps_preceding_classroom_and_its_voice_boundary(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    preview_mode: bool,
    learning_mode: str,
) -> None:
    """The actual Live conversation entry uses scoped history without course instructions."""
    from flaskr.service.learn import live_follow_up_routes as routes
    from flaskr.service.learn import live_providers as providers
    from flaskr.service.learn.ask import context
    from flaskr.service.learn.live_follow_up_session_store import (
        LiveFollowUpSessionBinding,
    )
    from flaskr.service.memory import MemorySnapshot

    monkeypatch.setattr(
        context, "load_memory", lambda *_args, **_kwargs: MemorySnapshot(variables={})
    )
    with app.app_context():
        anchor = _seed_classroom()
        monkeypatch.setattr(
            routes,
            "load_user_aggregate",
            lambda _bid: SimpleNamespace(user_id=anchor.user_bid),
        )
        binding = LiveFollowUpSessionBinding(
            session_bid=uuid.uuid4().hex,
            user_bid=anchor.user_bid,
            shifu_bid=anchor.shifu_bid,
            outline_bid=anchor.outline_item_bid,
            anchor_element_bid=anchor.element_bid,
            progress_record_bid=anchor.progress_record_bid,
            preview_mode=preview_mode,
            origin="https://learn.example.com",
            model=providers.GEMINI_LIVE_MODEL_ID,
            voice_name="Kore",
            language="en-US",
            learning_mode=learning_mode,
            expires_at_epoch=900,
        )
        instruction, turns = routes._build_conversation(
            app, binding=binding, follow_up_info=SimpleNamespace(ask_prompt="")
        )
        assert [(turn.role, turn.text) for turn in turns] == [
            ("assistant", "Earlier explanation"),
            ("user", "My actual answer"),
            ("assistant", "Selected anchor"),
            ("user", "Earlier question"),
            ("assistant", "Earlier reply"),
        ]
        assert routes.load_prompt_template("live_follow_up").strip() in instruction
        assert "PRIVATE MODEL PROMPT" not in instruction


@pytest.mark.parametrize("late_snapshot", [False, True])
def test_recent_follow_up_window_keeps_question_answer_turn_order(
    app: Flask,
    late_snapshot: bool,
) -> None:
    """Run-local counters must not group all questions before all answers."""
    with app.app_context():
        anchor = _seed_classroom(sidecars=False)
        fields = {
            key: getattr(anchor, key)
            for key in (
                "progress_record_bid",
                "user_bid",
                "shifu_bid",
                "outline_item_bid",
            )
        }
        first_ask = ""
        first_answer = None
        with unit_of_work():
            for turn in range(7):
                ask_bid = uuid.uuid4().hex
                if turn == 0:
                    first_ask = ask_bid
                for kind, text, sequence in [
                    ("ask", f"Exact learner request {turn}", 61),
                    ("answer", f"Assistant suggestion {turn}", 62),
                ]:
                    row = make_generated_element(
                        **fields,
                        element_bid=ask_bid if kind == "ask" else uuid.uuid4().hex,
                        run_session_bid=f"run-{turn}",
                        element_type=kind,
                        content_text=text,
                        sequence_number=sequence,
                        run_event_seq=sequence,
                        payload=_serialize_payload(
                            ElementPayloadDTO(
                                anchor_element_bid=anchor.element_bid,
                                ask_element_bid=ask_bid if kind == "answer" else None,
                            )
                        ),
                    )
                    db.session.add(row)
                    db.session.flush()
                    if turn == 0 and kind == "answer":
                        first_answer = row
            if late_snapshot:
                assert first_answer is not None
                first_answer.status = 0
                db.session.add(
                    make_generated_element(
                        **fields,
                        element_bid=first_answer.element_bid,
                        run_session_bid="old-run-late-patch",
                        element_type="answer",
                        content_text="Updated old assistant suggestion",
                        sequence_number=999,
                        run_event_seq=999,
                        payload=_serialize_payload(
                            ElementPayloadDTO(
                                anchor_element_bid=anchor.element_bid,
                                ask_element_bid=first_ask,
                            )
                        ),
                    )
                )
        before = LearnGeneratedElement.query.count()
        history = load_follow_up_history(
            progress_record_bid=anchor.progress_record_bid,
            anchor_element_bid=anchor.element_bid,
            max_history_messages=10,
        )
        expected = [{"role": "assistant", "content": "Selected anchor"}]
        for turn in range(2, 7):
            expected += [
                {"role": "user", "content": f"Exact learner request {turn}"},
                {"role": "assistant", "content": f"Assistant suggestion {turn}"},
            ]
        assert history == expected
        assert LearnGeneratedElement.query.count() == before


@pytest.mark.parametrize(
    ("content", "raw_input", "transport", "expected"),
    [
        ("Compare {{cache}}", None, None, []),
        ("Compare {cache}", "Compare {cache}", None, ["Compare {cache}"]),
        ("Compare {{cache}}", "Compare {{cache}}", None, ["Compare {{cache}}"]),
        ("Original brace-free request", None, None, ["Original brace-free request"]),
        ("trimmed Live transcript", None, "live_voice", []),
        ("trimmed {Live} transcript", None, "live_voice", []),
        (
            "trimmed Live transcript",
            "  raw Live transcript  ",
            "live_voice",
            ["  raw Live transcript  "],
        ),
    ],
)
def test_quote_sources_require_original_sidecar_provenance(
    content: str,
    raw_input: str | None,
    transport: str | None,
    expected: list[str],
) -> None:
    """Ambiguous old escaping is unavailable; current raw metadata preserves literal braces."""
    from flaskr.service.learn.ask.context import build_follow_up_element_history

    quotes = []
    anchor = SimpleNamespace(content_text="Assistant anchor")
    rows = [
        SimpleNamespace(
            element_type="ask",
            content_text=content,
            payload=_serialize_payload(
                ElementPayloadDTO(user_input=raw_input, interaction_mode=transport)
            ),
        ),
        SimpleNamespace(
            element_type="answer", content_text="Assistant suggestion", payload=""
        ),
    ]
    history = build_follow_up_element_history(
        anchor, rows, 10, quotation_messages=quotes
    )
    assert quotes == expected
    assert history == [
        {"role": "assistant", "content": "Assistant anchor"},
        {"role": "user", "content": content},
        {"role": "assistant", "content": "Assistant suggestion"},
    ]
    omitted = []
    build_follow_up_element_history(anchor, rows, 1, quotation_messages=omitted)
    assert omitted == []


def test_synthesized_classroom_values_are_not_exact_quotation_sources(
    app: Flask,
) -> None:
    """A joined teaching-turn answer is useful context, not an original typed sentence."""
    with app.app_context():
        anchor = _seed_classroom(sidecars=False)
        block = LearnGeneratedBlock.query.filter_by(
            generated_block_bid=anchor.generated_block_bid
        ).one()
        from flaskr.service.learn.agent.rewind import turn_record

        with unit_of_work():
            block.block_content_conf = turn_record({}, ["first value", "second value"])
        quotes = []
        history = load_follow_up_history(
            progress_record_bid=anchor.progress_record_bid,
            anchor_element_bid=anchor.element_bid,
            quotation_messages=quotes,
            max_history_messages=10,
        )
        assert any(m["content"] == "first value,second value" for m in history)
        assert quotes == []

"""Bind normal learner submissions to specific deferred questions over HTTP."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from flaskr.api import langfuse_markdownflow
from flaskr.api.langfuse import MockClient
from flaskr.common.cache_provider import InMemoryCacheProvider
from flaskr.dao.uow import unit_of_work
from flaskr.service.learn.agent import lesson_entry, turn_liveness
from flaskr.service.learn.agent.lesson_record import stage_turn_block
from flaskr.service.learn.agent.models import LearnAgentSession
from flaskr.service.learn.agent.session_store import load_agent_session
from flaskr.service.learn.host import run as host_run
from flaskr.service.learn.models import LearnGeneratedBlock, LearnGeneratedElement
from flaskr.service.user.repository import create_user_entity
from flaskr.service.user.utils import generate_token
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from tests.service.learn import published_course

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from types import SimpleNamespace

    from flask import Flask
    from flaskr.service.metering.api import UsageContext
    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.models.function import AgentInfo

runtime_dependencies = published_course.runtime_dependencies


def _questions(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    prompts: tuple[str, ...],
    *,
    choice: bool = False,
    follow_up: tuple[str, ...] = (),
    fail_after: str | None = None,
    rejected_id: str | None = None,
) -> SimpleNamespace:
    course = published_course._seed_course(app)
    with app.app_context(), unit_of_work():
        create_user_entity(
            user_bid=course.user_bid, identify=course.user_bid, nickname="Learner"
        )
    monkeypatch.setattr(langfuse_markdownflow, "get_langfuse_client", MockClient)

    async def model(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        nonlocal fail_after
        calls = [
            part.tool_name
            for message in messages
            for part in message.parts
            if isinstance(part, ToolCallPart)
        ]
        if rejected_id:
            if not calls:
                yield {
                    0: DeltaToolCall(
                        name="interact",
                        tool_call_id=rejected_id,
                        json_args='{"type":"banana","question":"Invalid?"}',
                    )
                }
                return
            calls = calls[1:]
        if "finish" in calls:
            return
        if "interact" in calls and (
            not follow_up or calls.count("interact") >= len(prompts) + len(follow_up)
        ):
            if fail_after is not None:
                partial, fail_after = fail_after, None
                if partial:
                    yield partial
                message = "Injected provider failure"
                raise RuntimeError(message)
            yield "Completed."
            yield {
                0: DeltaToolCall(
                    name="finish", tool_call_id="finish", json_args='{"summary":"Done"}'
                )
            }
            return
        questions = follow_up if calls else prompts
        yield "More teaching." if calls else "Teaching before the questions."
        yield "\n\n" + "\n\n".join(questions)
        yield {
            index: DeltaToolCall(
                name="interact",
                tool_call_id=f"question-{index}",
                json_args=json.dumps(
                    {
                        "type": "single",
                        "question": prompt,
                        "options": [{"display": "Left"}, {"display": "Right"}],
                    }
                    if choice and index == 1
                    else {"type": "text", "question": prompt}
                ),
            )
            for index, prompt in enumerate(questions)
        }

    class Gateway(FunctionModel):
        def set_usage_context(self, _context: UsageContext) -> None:
            pass

    gateway = Gateway(stream_function=model)
    monkeypatch.setattr(lesson_entry, "GatewayModel", lambda *_args, **_kwargs: gateway)
    return course


class _Classroom:
    """Use the same authenticated run and records endpoints as the browser."""

    def __init__(self, app: Flask, course: SimpleNamespace, user_bid: str) -> None:
        with app.app_context(), unit_of_work():
            self.headers = {"Token": generate_token(app, user_bid)}
        self.client = app.test_client()
        self.path = f"/api/learn/shifu/{course.course_bid}/{{}}/{course.outline_bid}"

    def run(self, answer: str = "", **options: object) -> list[dict]:
        response = self.client.put(
            self.path.format("run"),
            headers=self.headers,
            buffered=True,
            json={"input_type": "normal", "input": {"input": [answer]}, **options},
        )
        assert response.status_code == 200
        if response.is_json:
            assert response.get_json()["code"] != 0
            return [response.get_json()]
        return [
            json.loads(line.removeprefix("data: "))
            for line in response.get_data(as_text=True).splitlines()
            if line.startswith("data: ")
        ]

    def controls(self) -> list[dict]:
        response = self.client.get(self.path.format("records"), headers=self.headers)
        return [
            e
            for e in response.get_json()["data"]["elements"]
            if e["element_type"] == "interaction"
        ]

    def answers(self) -> dict[str, str | None]:
        return {
            e["element_bid"]: json.loads(raw)["inputText"]
            if (raw := e["payload"].get("user_input"))
            else None
            for e in self.controls()
        }


@pytest.mark.usefixtures("runtime_dependencies")
@pytest.mark.parametrize("order", [(1, 0), (1, 0, 2), (0, 1, 2), (2, 1, 0)])
def test_answer_selected_classroom_question(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    order: tuple[int, ...],
) -> None:
    """Only the chosen question accepts each PUT, even with identical prompts."""
    course = _questions(app, monkeypatch, ("Same?",) * len(order))
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    ids = list(learner.answers())
    assert len(ids) == len(order)
    expected = dict.fromkeys(ids)
    for i in order:
        value = f"Answer {i}"
        events = learner.run(value, answer_element_bid=ids[i])
        expected[ids[i]] = value
        assert learner.answers() == expected
        assert events[-1]["type"] == "done"
        assert events[-1]["is_terminal"]
        if i != order[-1]:
            assert len(events) == 1
            session = load_agent_session(app, course.user_bid, course.outline_bid)
            assert value in session.answers[f"question-{i}"]
    assert any(
        e["type"] == "outline_item_update" and e["content"]["status"] == "completed"
        for e in events
    )
    assert learner.run("Stale", answer_element_bid=ids[0])[0]["type"] == "error"
    assert learner.answers() == expected

    # A true edit restores the accepting turn, even when that turn answered
    # a question out of order. Only answers after that turn are rolled back.
    edit = order[-2]
    learner.run("Updated", reload_element_bid=ids[edit])
    expected[ids[edit]] = "Updated"
    expected[ids[order[-1]]] = None
    assert learner.answers() == expected
    learner.run("Updated again", answer_element_bid=ids[order[-1]])
    expected[ids[order[-1]]] = "Updated again"
    assert learner.answers() == expected


@pytest.mark.usefixtures("runtime_dependencies")
def test_invalid_or_stale_target_never_answers_the_next_question(
    app: Flask, monkeypatch: pytest.MonkeyPatch, mock_redis_client: object
) -> None:
    course = _questions(app, monkeypatch, ("First?", "Second?"))
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    other_user = uuid4().hex
    with app.app_context(), unit_of_work():
        create_user_entity(user_bid=other_user, identify=other_user, nickname="Other")
    other = _Classroom(app, course, other_user)
    other.run()
    foreign_id = next(iter(other.answers()))
    learner = _Classroom(app, course, course.user_bid)
    opening = learner.run()
    first, second = learner.answers()
    block = next(e["generated_block_bid"] for e in opening if e["type"] == "element")
    for invalid in (foreign_id, block, "unknown"):
        assert learner.run("Wrong", answer_element_bid=invalid)[0]["type"] == "error"
    for options in (
        {"answer_element_bid": " "},
        {"answer_element_bid": second, "input_type": "ask"},
        {"answer_element_bid": second, "reload_element_bid": first},
    ):
        assert learner.run("Wrong", **options)[0]["code"] != 0
    assert learner.answers() == {first: None, second: None}
    learner.run("B", answer_element_bid=second)
    assert learner.run("Retry", answer_element_bid=second)[0]["type"] == "error"
    assert learner.answers() == {first: None, second: "B"}
    # An older client may still answer the next question with no identifier.
    learner.run("A")
    assert learner.answers() == {first: "A", second: "B"}


@pytest.mark.usefixtures("runtime_dependencies")
def test_choice_target_rejects_unusable_text_without_duplicating_the_control(
    app: Flask, monkeypatch: pytest.MonkeyPatch, mock_redis_client: object
) -> None:
    course = _questions(app, monkeypatch, ("Explain?", "Which way?"), choice=True)
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    assert (
        learner.run("Invalid option", answer_element_bid=second)[0]["type"] == "error"
    )
    assert learner.answers() == {first: None, second: None}
    learner.run("Right", answer_element_bid=second)
    learner.run("A reason", answer_element_bid=first)
    text, choice = learner.controls()
    assert json.loads(text["payload"]["user_input"])["inputText"] == "A reason"
    assert json.loads(choice["payload"]["user_input"])["selectedValues"] == ["Right"]


@pytest.mark.usefixtures("runtime_dependencies")
def test_reused_tool_ids_do_not_merge_distinct_rounds_of_questions(
    app: Flask, monkeypatch: pytest.MonkeyPatch, mock_redis_client: object
) -> None:
    course = _questions(
        app,
        monkeypatch,
        ("First?", "Second?"),
        follow_up=("Next detail?", "Other plans?"),
    )
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    learner.run("B", answer_element_bid=second)
    learner.run("A", answer_element_bid=first)
    answers = learner.answers()
    assert list(answers.values()) == ["A", "B", None, None]
    _, _, third, fourth = answers
    assert learner.run("Stale", answer_element_bid=first)[0]["type"] == "error"
    learner.run("C", answer_element_bid=third)
    learner.run("D", answer_element_bid=fourth)
    assert learner.answers() == {first: "A", second: "B", third: "C", fourth: "D"}


@pytest.mark.usefixtures("runtime_dependencies")
@pytest.mark.parametrize(
    ("partial", "visible"),
    [
        ("", False),
        ("<memory>Private detail</memory>", False),
        ("Visible feedback on both answers.", True),
    ],
)
def test_retry_last_sibling_only_before_feedback_is_delivered(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    partial: str,
    visible: bool,
) -> None:
    course = _questions(app, monkeypatch, ("First?", "Second?"), fail_after=partial)
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    learner.run("A", answer_element_bid=first)
    failed = learner.run("B", answer_element_bid=second)
    assert any(e["type"] == "error" for e in failed)
    if visible:
        assert any(
            e["type"] == "element" and partial in e["content"]["content"]
            for e in failed
        )
        assert learner.answers() == {first: "A", second: "B"}
        assert learner.run("Stale", answer_element_bid=second)[0]["type"] == "error"
        return

    assert not any(
        e["type"] == "element" and e["content"].get("content", "").strip()
        for e in failed
    )
    assert learner.answers() == {first: "A", second: None}
    assert learner.run("Stale", answer_element_bid=first)[0]["type"] == "error"
    retried = learner.run("Revised B", answer_element_bid=second)
    assert any(
        e["type"] == "outline_item_update" and e["content"]["status"] == "completed"
        for e in retried
    )
    assert learner.answers() == {first: "A", second: "Revised B"}


@pytest.mark.usefixtures("runtime_dependencies")
@pytest.mark.parametrize(
    "evidence",
    [
        "legacy",
        "rejected_call",
        "reused_id",
        "unrelated_retry",
        "swapped_ids",
        "bad_queue",
        "bad_boundary",
        "mismatched_id",
        "null_id",
        "missing_ids_bad_control",
        "explicitly_invalid_ids",
    ],
)
def test_legacy_turn_requires_the_original_deferred_calls_without_a_session_id(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    evidence: str,
) -> None:
    rejected_id = {
        "rejected_call": "invalid",
        "reused_id": "question-0",
        "unrelated_retry": "invalid",
    }.get(evidence)
    course = _questions(
        app, monkeypatch, ("First?", "Second?"), rejected_id=rejected_id
    )
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    with app.app_context(), unit_of_work():
        block = LearnGeneratedBlock.query.filter_by(
            user_bid=course.user_bid, status=1, deleted=0
        ).one()
        document = json.loads(block.block_content_conf)
        record = document["agent_turn"]
        checkpoint = record["checkpoint"]
        del checkpoint["session_id"]
        if evidence == "unrelated_retry":
            session = LearnAgentSession.query.filter_by(user_bid=course.user_bid).one()
            stored = json.loads(session.session_data)
            retry = next(
                part
                for message in stored["messages"]
                for part in message["parts"]
                if part.get("part_kind") == "retry-prompt"
            )
            retry["tool_name"] = "remember"
            session.session_data = json.dumps(stored)
        elif evidence == "swapped_ids":
            record["question_ids"].reverse()
        elif evidence == "bad_queue":
            record["question_ids"][0] = "unrelated"
        elif evidence == "bad_boundary":
            checkpoint["messages"] = 999
        elif evidence == "mismatched_id":
            checkpoint["session_id"] = "other-session"
        elif evidence == "null_id":
            checkpoint["session_id"] = None
        elif evidence == "missing_ids_bad_control":
            del record["question_ids"], record["answered_question_id"]
            # A mismatch in the sibling must invalidate the entire inferred mapping.
            LearnGeneratedElement.query.filter_by(element_bid=first).update(
                {"content_text": "?[Left|Right]"}
            )
        elif evidence == "explicitly_invalid_ids":
            record["question_ids"] = None
        block.block_content_conf = json.dumps(document)

    events = learner.run("B", answer_element_bid=second)
    if evidence not in ("legacy", "rejected_call", "reused_id"):
        assert events[0]["type"] == "error"
        assert learner.answers() == {first: None, second: None}
        return
    assert learner.answers() == {first: None, second: "B"}
    learner.run("A", answer_element_bid=first)
    assert learner.answers() == {first: "A", second: "B"}


def _remove_opening_ids(
    app: Flask, course: SimpleNamespace, *, keep_question_ids: bool = False
) -> str:
    with app.app_context(), unit_of_work():
        block = LearnGeneratedBlock.query.filter_by(
            user_bid=course.user_bid, status=1, deleted=0
        ).one()
        document = json.loads(block.block_content_conf)
        record = document["agent_turn"]
        del record["checkpoint"]["session_id"]
        if not keep_question_ids:
            del record["question_ids"], record["answered_question_id"]
        block.block_content_conf = json.dumps(document)
        return block.progress_record_bid


@pytest.mark.usefixtures("runtime_dependencies")
@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_pre_identity_controls_are_recovered_from_the_deferred_queue(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    order: tuple[int, int],
) -> None:
    course = _questions(app, monkeypatch, ("Same?", "Same?"))
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    ids = list(learner.answers())
    _remove_opening_ids(app, course)
    expected = dict.fromkeys(ids)
    for i in order:
        expected[ids[i]] = f"Answer {i}"
        learner.run(expected[ids[i]], answer_element_bid=ids[i])
        assert learner.answers() == expected


@pytest.mark.usefixtures("runtime_dependencies")
def test_answer_edit_keeps_original_position_when_an_earlier_control_is_inactive(
    app: Flask, monkeypatch: pytest.MonkeyPatch, mock_redis_client: object
) -> None:
    course = _questions(app, monkeypatch, ("Same?", "Same?"))
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    learner.run("A", answer_element_bid=first)
    learner.run("B", answer_element_bid=second)
    with app.app_context(), unit_of_work():
        LearnGeneratedElement.query.filter_by(element_bid=first).update({"status": 0})
    events = learner.run("Edited", reload_element_bid=second)
    assert any(
        e["type"] == "outline_item_update" and e["content"]["status"] == "completed"
        for e in events
    )
    with app.app_context(), unit_of_work():
        LearnGeneratedElement.query.filter_by(element_bid=first).update({"status": 1})
    assert learner.answers() == {first: "A", second: "Edited"}


@pytest.mark.usefixtures("runtime_dependencies")
def test_legacy_answer_retry_waits_for_the_empty_turn_to_be_abandoned(
    app: Flask, monkeypatch: pytest.MonkeyPatch, mock_redis_client: object
) -> None:
    course = _questions(app, monkeypatch, ("First?", "Second?"))
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    monkeypatch.setattr(turn_liveness, "redis_cache", InMemoryCacheProvider())
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    progress = _remove_opening_ids(app, course)
    interrupted = uuid4().hex
    with app.app_context(), unit_of_work():
        stage_turn_block(
            user_bid=course.user_bid,
            shifu_bid=course.course_bid,
            outline_bid=course.outline_bid,
            progress_record_bid=progress,
            generated_block_bid=interrupted,
            position=0,
        )
    # A young unmarked block or an explicitly live one may still be filled in.
    assert learner.run("Too early", answer_element_bid=second)[0]["type"] == "error"
    with turn_liveness.hold_turn_liveness(app, interrupted):
        assert (
            learner.run("Still live", answer_element_bid=second)[0]["type"] == "error"
        )
    assert learner.answers() == {first: None, second: None}
    learner.run("Retry", answer_element_bid=second)
    assert learner.answers() == {first: None, second: "Retry"}
    with app.app_context():
        assert (
            LearnGeneratedBlock.query.filter_by(generated_block_bid=interrupted)
            .one()
            .status
            == 0
        )


@pytest.mark.usefixtures("runtime_dependencies")
@pytest.mark.parametrize("keep_question_ids", [False, True])
@pytest.mark.parametrize("answer_first", [False, True])
def test_legacy_target_cannot_answer_a_restarted_lesson_with_reused_tool_ids(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    keep_question_ids: bool,
    answer_first: bool,
) -> None:
    course = _questions(app, monkeypatch, ("Same?", "Same?"))
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    progress = _remove_opening_ids(app, course, keep_question_ids=keep_question_ids)
    if answer_first:
        learner.run("A", answer_element_bid=first)
        assert learner.answers() == {first: "A", second: None}

    # A version mismatch starts a new conversation on the same progress record.
    # A previous partial answer, if present, still has the expected turn.
    with app.app_context(), unit_of_work():
        saved = LearnAgentSession.query.filter_by(user_bid=course.user_bid).one()
        saved.pydantic_ai_version = "incompatible-version"
    learner.run()
    with app.app_context():
        blocks = (
            LearnGeneratedBlock.query.filter_by(
                progress_record_bid=progress, status=1, deleted=0
            )
            .order_by(LearnGeneratedBlock.id)
            .all()
        )
        assert [
            json.loads(block.block_content_conf)["agent_turn"]["checkpoint"]["turn"]
            for block in blocks
        ] == ([0, 1, 0] if answer_first else [0, 0])
    restarted = load_agent_session(app, course.user_bid, course.outline_bid)
    assert [q.tool_call_id for q in restarted.pending] == ["question-0", "question-1"]
    assert learner.run("Stale", answer_element_bid=second)[0]["type"] == "error"
    assert not load_agent_session(app, course.user_bid, course.outline_bid).answers
    current = list(learner.answers())[-1]
    assert current != second
    learner.run("Current", answer_element_bid=current)
    assert (
        "Current"
        in load_agent_session(app, course.user_bid, course.outline_bid).answers[
            "question-1"
        ]
    )


@pytest.mark.usefixtures("runtime_dependencies")
@pytest.mark.parametrize("prompts", [("First?", "Second?"), ("Same?", "Same?")])
def test_editing_a_legacy_answer_keeps_one_control_per_pending_question(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: object,
    prompts: tuple[str, str],
) -> None:
    course = _questions(app, monkeypatch, prompts)
    monkeypatch.setattr(host_run, "cache_provider", mock_redis_client)
    learner = _Classroom(app, course, course.user_bid)
    learner.run()
    first, second = learner.answers()
    _remove_opening_ids(app, course)

    learner.run("B", answer_element_bid=second)
    assert learner.answers() == {first: None, second: "B"}
    learner.run("Revised B", reload_element_bid=second)
    controls = learner.controls()
    assert [item["element_bid"] for item in controls] == [first, second]
    assert [item["payload"]["interaction_question"] for item in controls] == list(
        prompts
    )
    assert learner.answers() == {first: None, second: "Revised B"}

    learner.run("A", answer_element_bid=first)
    assert learner.answers() == {first: "A", second: "Revised B"}

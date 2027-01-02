"""Verify agent lesson lookup, course model identity, paid access, and trace closure."""

import json
import uuid
from collections.abc import Callable, Iterator
from decimal import Decimal
from unittest.mock import MagicMock, Mock

import pytest
from flaskr.api.llm import markdownflow_model as gateway_module
from flaskr.api.llm import model_selection
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.learn.agent import langfuse_tracing as course_tracing
from flaskr.service.learn.agent import lesson_entry as entry
from flaskr.service.learn.agent.run_agent import TurnOutcome
from flaskr.service.learn.agent.session_store import load_agent_session
from flaskr.service.learn.exceptions import PaidError
from flaskr.service.learn.learn_dtos import GeneratedType, RunMarkdownFlowDTO
from flaskr.service.learn.llmsetting import LLMSettings
from flaskr.service.metering import UsageContext
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_LEARN,
    BILL_USAGE_SCENE_PREVIEW,
)
from flaskr.service.order.consts import ORDER_STATUS_INIT, ORDER_STATUS_SUCCESS
from flaskr.service.order.models import Order
from flaskr.service.profile import learner_profile
from flaskr.service.profile.api import (
    SYS_USER_BACKGROUND,
    SYS_USER_LANGUAGE,
    SYS_USER_NICKNAME,
)
from flaskr.service.profile.models import VariableValue
from flaskr.service.shifu.consts import UNIT_TYPE_VALUE_NORMAL
from flaskr.service.shifu.models import (
    DraftOutlineItem,
    DraftShifu,
    LogDraftStruct,
    LogPublishedStruct,
    PublishedOutlineItem,
    PublishedShifu,
)
from flaskr.service.shifu.shifu_history_manager import HistoryItem
from flaskr.service.user.repository import create_user_entity, get_user_entity_by_bid
from pydantic_ai.models import ModelRequestParameters

from tests.service.learn.agent.test_gateway_model import FakeChunk
from tests.service.learn.agent.test_memory_integration import _drive


@pytest.mark.parametrize("preview_mode", [False, True])
@pytest.mark.parametrize("learning_mode", ["read", "listen", "classroom"])
def test_all_lesson_models_send_the_current_attempt_and_block_to_the_gateway(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    preview_mode: bool,
    learning_mode: str,
) -> None:
    """Automatic continuation reuses models but must snapshot each opened turn."""
    _entry_with_runner(monkeypatch)
    models: list = []

    def model(*args: object, **kwargs: object) -> object:
        instance = gateway_module.GatewayModel(*args, **kwargs)
        models.append(instance)
        return instance

    monkeypatch.setattr(entry, "GatewayModel", model)
    requests: list[dict] = []

    def chat(**kwargs: object) -> object:
        requests.append(kwargs)
        yield from ()

    monkeypatch.setattr(gateway_module, "chat_llm", chat)
    turn = 0
    attempt = 0

    def run(*_args: object, **kwargs: object) -> object:
        nonlocal turn
        turn += 1
        if callback := kwargs.get("on_turn_opened"):
            callback(f"attempt-{attempt}", f"block-{attempt}-{turn}")
        for instance in models:
            list(instance._stream([], ModelRequestParameters()))
        yield from ()
        return TurnOutcome(reason="end" if turn == 1 else "interaction", taught=True)

    monkeypatch.setattr(entry, "run_agent_lesson", run)
    for attempt in (1, 2):
        models.clear()
        turn = 0
        list(
            entry.agent_lesson_events(
                app,
                user_bid=f"learner-{attempt}",
                shifu_bid="course",
                outline_bid="lesson",
                preview_mode=preview_mode,
                learning_mode=learning_mode,
            )
        )
    assert len(requests) == 8
    for index, request in enumerate(requests):
        attempt = index // 4 + 1
        assert request["usage_context"] == UsageContext(
            user_bid=f"learner-{attempt}",
            shifu_bid="course",
            outline_item_bid="lesson",
            progress_record_bid=f"attempt-{attempt}",
            generated_block_bid=f"block-{attempt}-{index % 4 // 2 + 1}",
            usage_scene=BILL_USAGE_SCENE_PREVIEW
            if preview_mode
            else BILL_USAGE_SCENE_LEARN,
            learning_mode=learning_mode,
        )
    assert [r["generation_name"] for r in requests[:2]] == [
        "teaching",
        "memory_check",
    ]
    for request in requests:
        assert bool(request.get("lesson_stream")) == (
            request["generation_name"] == "teaching"
        )


@pytest.fixture
def lesson(app: object, monkeypatch: object) -> object:
    identity = uuid.uuid4().hex
    monkeypatch.setitem(app.config, "LLM_MODEL_1_ID", "deployment-model")
    monkeypatch.setitem(app.config, "DEFAULT_LLM_TEMPERATURE", 0.4)
    with app.app_context(), unit_of_work():
        for model, name in ((DraftShifu, "draft"), (PublishedShifu, "published")):
            db.session.add(
                model(
                    shifu_bid=identity,
                    title=name,
                    llm=f"{name}-model",
                    llm_temperature=Decimal("0.2"),
                    price=0,
                )
            )
        for model, name in (
            (DraftOutlineItem, "draft"),
            (PublishedOutlineItem, "published"),
        ):
            db.session.add(
                model(
                    shifu_bid=identity,
                    outline_item_bid=identity,
                    content=f"{name} lesson script",
                    type=UNIT_TYPE_VALUE_NORMAL,
                    position=0,
                )
            )
    yield identity
    with app.app_context(), unit_of_work():
        for model in (
            LogDraftStruct,
            LogPublishedStruct,
            Order,
            DraftOutlineItem,
            DraftShifu,
            PublishedOutlineItem,
            PublishedShifu,
        ):
            model.query.filter_by(shifu_bid=identity).delete()


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("multilingual", [False, True])
def test_resolver_reads_language_setting_from_the_selected_course_version(
    app: object, lesson: str, preview: bool, multilingual: bool
) -> None:
    selected = DraftShifu if preview else PublishedShifu
    other = PublishedShifu if preview else DraftShifu
    with app.app_context(), unit_of_work():
        selected.query.filter_by(shifu_bid=lesson).one().use_learner_language = int(
            multilingual
        )
        other.query.filter_by(shifu_bid=lesson).one().use_learner_language = int(
            not multilingual
        )
    with app.app_context():
        resolved_context = Mock()
        resolved = entry._resolve(
            app,
            user_bid="teacher",
            shifu_bid=lesson,
            outline_bid=lesson,
            preview_mode=preview,
            on_resolved=resolved_context,
        )
        assert resolved[-1] is multilingual
        facts = resolved_context.call_args.kwargs
        assert facts["shifu"].id == selected.query.filter_by(shifu_bid=lesson).one().id
        assert facts["outline"].outline_item_bid == lesson
        assert facts["outline_model"] is (
            DraftOutlineItem if preview else PublishedOutlineItem
        )


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("saved", ["2", "", "legacy-model"])
def test_lesson_resolution_preserves_course_selection_and_revision_metadata(
    app: object, lesson: str, preview: bool, saved: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, course_model = entry._models(preview)
    monkeypatch.setattr(
        model_selection,
        "get_configured_model_slots",
        lambda: [{"index": "2", "model": "provider-model"}],
    )
    with app.app_context(), unit_of_work():
        course = course_model.query.filter_by(shifu_bid=lesson).one()
        course.llm = saved
        record_id = course.id
    with app.app_context():
        script, brief, settings, _revision, _language = entry._resolve(
            app,
            user_bid="learner",
            shifu_bid=lesson,
            outline_bid=lesson,
            preview_mode=preview,
        )
    version = "draft" if preview else "published"
    assert script == f"{version} lesson script"
    assert brief == ""
    assert settings.model == saved
    assert float(settings.temperature) == 0.2
    assert settings.usage_metadata == {
        "model_selection_scope": "course",
        "model_selection_original": saved,
        "model_selection_field": "llm",
        "model_selection_table": course_model.__tablename__,
        "model_selection_record_id": record_id,
        "model_index": "2" if saved == "2" else "1",
        "model_selection_fallback": saved != "2",
        "model_selection_fallback_reason": None
        if saved == "2"
        else ("missing_selection" if saved == "" else "invalid_selection"),
    }


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize(
    "metadata", ["matching", "different-row", "missing-revision", "missing-struct"]
)
def test_lesson_revision_belongs_to_the_physical_row_supplying_the_script(
    app: object, lesson: str, preview: bool, metadata: str
) -> None:
    outline_model, course_model = entry._models(preview)
    struct_model = LogDraftStruct if preview else LogPublishedStruct
    with app.app_context(), unit_of_work():
        outline = outline_model.query.filter_by(shifu_bid=lesson).one()
        course = course_model.query.filter_by(shifu_bid=lesson).one()
        if metadata != "missing-struct":
            db.session.add(
                struct_model(
                    struct_bid=uuid.uuid4().hex,
                    shifu_bid=lesson,
                    struct=HistoryItem(
                        bid=lesson,
                        id=course.id,
                        type="shifu",
                        children=[
                            HistoryItem(
                                bid=lesson,
                                id=outline.id,
                                type="outline",
                                content_revision=None
                                if metadata == "missing-revision"
                                else 41,
                            )
                        ],
                    ).to_json(),
                )
            )
        if metadata == "different-row":
            db.session.add(
                outline_model(
                    shifu_bid=lesson,
                    outline_item_bid=lesson,
                    content="New physical script",
                    type=UNIT_TYPE_VALUE_NORMAL,
                )
            )
    with app.app_context():
        script, _brief, _settings, revision, _language = entry._resolve(
            app,
            user_bid="learner",
            shifu_bid=lesson,
            outline_bid=lesson,
            preview_mode=preview,
        )
    if metadata == "different-row":
        assert script == "New physical script"
    assert revision == (41 if metadata == "matching" else None)


@pytest.mark.parametrize("invalid", ["other-course", "blank-script", "deleted"])
def test_unteachable_lesson_falls_back_without_exposing_another_course_script(
    app: object, lesson: str, invalid: str
) -> None:
    with app.app_context(), unit_of_work():
        row = PublishedOutlineItem.query.filter_by(shifu_bid=lesson).one()
        if invalid == "blank-script":
            row.content = " \n"
        elif invalid == "deleted":
            row.deleted = 1
    with app.app_context(), pytest.raises(entry.LessonNotTeachable):
        entry._resolve(
            app,
            user_bid="learner",
            shifu_bid="another-course" if invalid == "other-course" else lesson,
            outline_bid=lesson,
            preview_mode=False,
        )


@pytest.mark.parametrize("order_kind", ["valid", "other-user", "deleted", "unpaid"])
def test_paid_agent_lesson_requires_the_learners_own_successful_active_order(
    app: object, lesson: str, order_kind: str
) -> None:
    with app.app_context(), unit_of_work():
        PublishedShifu.query.filter_by(shifu_bid=lesson).one().price = Decimal(99)
        db.session.add(
            Order(
                order_bid=uuid.uuid4().hex,
                shifu_bid=lesson,
                user_bid="other" if order_kind == "other-user" else "learner",
                status=ORDER_STATUS_INIT
                if order_kind == "unpaid"
                else ORDER_STATUS_SUCCESS,
                deleted=int(order_kind == "deleted"),
            )
        )
    with app.app_context():
        if order_kind == "valid":
            assert (
                entry._resolve(
                    app,
                    user_bid="learner",
                    shifu_bid=lesson,
                    outline_bid=lesson,
                    preview_mode=False,
                )[0]
                == "published lesson script"
            )
        else:
            with pytest.raises(PaidError):
                entry._resolve(
                    app,
                    user_bid="learner",
                    shifu_bid=lesson,
                    outline_bid=lesson,
                    preview_mode=False,
                )


@pytest.mark.parametrize(
    ("listen", "learning_mode"),
    [
        (False, None),
        (True, None),
        (False, "read"),
        (True, "listen"),
        (False, "classroom"),
    ],
)
@pytest.mark.parametrize("preview_mode", [False, True])
@pytest.mark.parametrize("termination", ["completed", "error", "disconnected"])
def test_agent_turn_always_closes_its_trace_with_the_actual_outcome(
    app: object,
    monkeypatch: object,
    termination: str,
    listen: bool,
    preview_mode: bool,
    learning_mode: str | None,
) -> None:
    monkeypatch.setattr(entry, "_resolve_ordinary_lesson", lambda *_a, **_k: None)
    settings = LLMSettings(
        model="2",
        temperature=0.25,
        usage_metadata={
            "model_selection_scope": "course",
            "model_selection_original": "2",
        },
    )
    monkeypatch.setattr(
        entry, "_resolve", lambda *_a, **_kw: ("script", "", settings, 41, False)
    )
    span = object()
    tracing = MagicMock(model_parent=span)
    tracing.capture.side_effect = lambda events: course_tracing.CourseTrace.capture(
        tracing, events
    )
    monkeypatch.setattr(entry, "CourseTrace", Mock(return_value=tracing))
    finalize = tracing.__exit__
    gateway = Mock(return_value=object())
    request_check = Mock(return_value=object())
    monkeypatch.setattr(entry, "make_request_check", request_check)
    engine = Mock(return_value=object())
    monkeypatch.setattr(entry, "GatewayModel", gateway)
    monkeypatch.setattr(entry, "Engine", engine)
    event = RunMarkdownFlowDTO(
        outline_bid="lesson",
        generated_block_bid="block",
        type=GeneratedType.CONTENT,
        content="Visible answer",
    )

    def produce(*_args: object, **_kwargs: object) -> object:
        yield event
        if termination == "error":
            message = "provider failed"
            raise RuntimeError(message)

    runner = Mock(side_effect=produce)
    monkeypatch.setattr(entry, "run_agent_lesson", runner)
    stream = entry.agent_lesson_events(
        app,
        user_bid="learner",
        shifu_bid="course",
        outline_bid="lesson",
        user_input={"choice": ["a"]},
        listen=listen,
        learning_mode=learning_mode,
        preview_mode=preview_mode,
        heartbeat_interval=0.1,
    )
    assert next(stream) is event
    finalize.assert_not_called()
    if termination == "disconnected":
        stream.close()
    elif termination == "error":
        with pytest.raises(RuntimeError, match="provider failed"):
            next(stream)
    else:
        assert list(stream) == []
    finalize.assert_called_once()
    if termination == "completed":
        assert finalize.call_args.args == (None, None, None)
    else:
        assert finalize.call_args.args[0] is (
            RuntimeError if termination == "error" else GeneratorExit
        )
    tracing.append_output.assert_called_once_with("Visible answer")
    gateway.assert_any_call(
        app,
        "2",
        user_id="learner",
        span=span,
        generation_name="teaching",
        lesson_stream=True,
        usage_metadata=settings.usage_metadata,
        usage_scene=BILL_USAGE_SCENE_PREVIEW
        if preview_mode
        else BILL_USAGE_SCENE_LEARN,
        usage_context=UsageContext(
            user_bid="learner",
            shifu_bid="course",
            outline_item_bid="lesson",
            usage_scene=BILL_USAGE_SCENE_PREVIEW
            if preview_mode
            else BILL_USAGE_SCENE_LEARN,
            learning_mode=learning_mode or ("listen" if listen else "read"),
        ),
    )
    assert gateway.call_count == 2
    gateway.assert_any_call(
        app,
        "2",
        user_id="learner",
        span=span,
        generation_name="memory_check",
        usage_metadata=settings.usage_metadata,
        usage_scene=BILL_USAGE_SCENE_PREVIEW
        if preview_mode
        else BILL_USAGE_SCENE_LEARN,
        usage_context=UsageContext(
            user_bid="learner",
            shifu_bid="course",
            outline_item_bid="lesson",
            usage_scene=BILL_USAGE_SCENE_PREVIEW
            if preview_mode
            else BILL_USAGE_SCENE_LEARN,
            learning_mode=learning_mode or ("listen" if listen else "read"),
        ),
    )
    request_check.assert_called_once_with(gateway.return_value)
    engine.assert_called_once_with(
        gateway.return_value,
        memory_store=None,
        memory_admission=True,
        memory_context_limit=32_768,
        memory_recall=True,
        recall_history_compaction=False,
        exercise_statistics=True,
        feedback_contract=True,
        stream_answer_feedback=True,
        memory_reserved_keys=entry.get_global_profile_keys(),
        allowed_authored_question_keys=entry.get_global_profile_keys(),
        memory_readonly_prefixes=("course:", "share:"),
        memory_request_check=request_check.return_value,
        model_settings={"temperature": 0.25},
        # Without it, a question the controls cannot carry reaches the learner with no controls.
        interaction_check=entry.unrenderable_reason,
        # Without it, the model pauses the lesson where the author wrote no button.
        pauses_from_notation=True,
    )
    runner_kwargs = dict(runner.call_args.kwargs)
    assert callable(runner_kwargs.pop("on_turn_opened"))
    assert runner_kwargs == {
        "engine": engine.return_value,
        "script": "script",
        "teaching_brief": "",
        "user_bid": "learner",
        "shifu_bid": "course",
        "outline_bid": "lesson",
        "user_input": {"choice": ["a"]},
        "listen": listen,
        "preview_mode": preview_mode,
        "content_revision": 41,
        "use_learner_language": False,
        "shifu_model": DraftShifu if preview_mode else PublishedShifu,
        "heartbeat_interval": 0.1,
        "rewind": None,
        "answer_target": None,
        "tracing": tracing,
    }


def _entry_with_runner(monkeypatch: object) -> Mock:
    """Stub everything around the turn and return the mock standing in for the turn itself."""
    monkeypatch.setattr(entry, "_resolve_ordinary_lesson", lambda *_a, **_k: None)
    settings = LLMSettings(model="2", temperature=0.25, usage_metadata={})
    monkeypatch.setattr(
        entry, "_resolve", lambda *_a, **_kw: ("script", "", settings, 41, False)
    )
    tracing = MagicMock()
    tracing.capture.side_effect = lambda events: events
    monkeypatch.setattr(entry, "CourseTrace", Mock(return_value=tracing))
    monkeypatch.setattr(entry, "GatewayModel", Mock(return_value=object()))
    monkeypatch.setattr(entry, "make_request_check", Mock(return_value=object()))
    monkeypatch.setattr(entry, "Engine", Mock(return_value=object()))
    runner = Mock(side_effect=lambda *_a, **_kw: iter(()))
    monkeypatch.setattr(entry, "run_agent_lesson", runner)
    return runner


@pytest.mark.parametrize(
    ("question", "field", "answer", "authored"),
    [
        (SYS_USER_NICKNAME, "nickname", "Taylor", True),
        (SYS_USER_LANGUAGE, "language", "fr-FR", True),
        (SYS_USER_BACKGROUND, "learner_profile", "I teach geometry.", True),
        (SYS_USER_NICKNAME, "nickname", "Taylor", False),
    ],
)
@pytest.mark.parametrize("preview_mode", [False, True], ids=["published", "preview"])
def test_authored_system_answers_use_the_same_account_memory_in_both_modes(
    app: object,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    field: str,
    answer: str,
    preview_mode: bool,
    authored: bool,
) -> None:
    """An authored system binding updates the account in preview and published lessons."""
    user, course, outline = (uuid.uuid4().hex for _ in range(3))
    script = (
        f"?[{{{{{question}}}}}...Enter your answer]"
        if authored
        else "?[...Enter your answer]"
    )
    engine, runner = entry.Engine, entry.run_agent_lesson
    _entry_with_runner(monkeypatch)
    settings = LLMSettings(model="2", temperature=0.25, usage_metadata={})
    monkeypatch.setattr(
        entry, "_resolve", lambda *_a, **_kw: (script, "", settings, None, False)
    )
    entry.CourseTrace.return_value.observe.side_effect = lambda events: events
    monkeypatch.setattr(entry, "GatewayModel", gateway_module.GatewayModel)
    monkeypatch.setattr(entry, "Engine", engine)
    monkeypatch.setattr(
        entry, "run_agent_lesson", lambda *a, **kw: runner(*a, **kw, iter_turn=_drive)
    )
    monkeypatch.setattr(learner_profile, "check_text_content", lambda *_a: True)
    phase = 0

    def chat(**_kwargs: object) -> Iterator[FakeChunk]:
        nonlocal phase
        phase += 1
        assert phase <= 2
        if phase == 1:
            yield FakeChunk(result=f"{question}\n")
            name = "interact"
            args = {
                "type": "text",
                "question": question,
                "placeholder": "Enter your answer",
            }
        else:
            name = "finish"
            args = {
                "summary": "Lesson finished",
                "feedback": {
                    "phase": "accepted",
                    "answer_id": "call-1",
                    "submission_quote": answer,
                    "reason": "The learner supplied the requested account field.",
                },
            }
        yield FakeChunk(
            tool_call_deltas=[
                {
                    "index": 0,
                    "id": f"call-{phase}",
                    "name": name,
                    "arguments": json.dumps(args),
                }
            ]
        )
        yield FakeChunk(finish_reason="tool_calls")

    monkeypatch.setattr(gateway_module, "chat_llm", chat)
    with app.app_context():
        with unit_of_work():
            learner = create_user_entity(user_bid=user, identify=user, nickname="Alex")
            original = getattr(learner, field)
        params = {
            "user_bid": user,
            "shifu_bid": course,
            "outline_bid": outline,
            "preview_mode": preview_mode,
        }
        events = list(entry.agent_lesson_events(app, **params))
        assert (
            any(event.type == GeneratedType.INTERACTION for event in events) == authored
        )
        if authored:
            events = list(entry.agent_lesson_events(app, user_input=answer, **params))
            # A valid finish can complete the lesson without an added prose request.
            assert phase == 2
            assert any(event.type == GeneratedType.DONE for event in events)
            assert not any(event.type == GeneratedType.CONTENT for event in events)
            session = load_agent_session(app, user, outline)
            assert session is not None
            assert session.all_memory()[question] == answer
        db.session.remove()
        assert getattr(get_user_entity_by_bid(user), field) == (
            answer if authored else original
        )
        rows = VariableValue.query.filter_by(user_bid=user, key=question).all()
        assert [(row.shifu_bid, row.value) for row in rows] == (
            [("", answer)] if authored else []
        )


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("listen", [False, True])
def test_entry_passes_multilingual_setting_to_every_lesson_mode(
    app: object, monkeypatch: object, preview: bool, listen: bool
) -> None:
    runner = _entry_with_runner(monkeypatch)
    monkeypatch.setattr(
        entry,
        "_resolve",
        lambda *_a, **_k: (
            "script",
            "",
            LLMSettings(model="1", temperature=0.0),
            None,
            True,
        ),
    )
    list(
        entry.agent_lesson_events(
            app,
            user_bid="learner",
            shifu_bid="course",
            outline_bid="lesson",
            preview_mode=preview,
            listen=listen,
        )
    )
    assert runner.call_args.kwargs["use_learner_language"] is True


def _reload(app: object, **kwargs: object) -> list:
    return list(
        entry.agent_lesson_events(
            app,
            user_bid="learner",
            shifu_bid="course",
            outline_bid="lesson",
            reload_generated_block_bid="block-1",
            **kwargs,
        )
    )


def test_failed_engine_turn_surfaces_an_error_instead_of_ending_silently(
    app: object, monkeypatch: object
) -> None:
    runner = _entry_with_runner(monkeypatch)

    def failed_turn(*_args: object, **_kwargs: object) -> object:
        yield from ()
        return TurnOutcome(reason=None, taught=False)

    runner.side_effect = failed_turn

    with pytest.raises(AppError):
        list(
            entry.agent_lesson_events(
                app,
                user_bid="learner",
                shifu_bid="course",
                outline_bid="lesson",
            )
        )


@pytest.mark.parametrize("preview_mode", [False, True], ids=["learner", "preview"])
def test_a_model_failure_in_a_turn_reaches_the_alert_stream(
    app: object, monkeypatch: object, preview_mode: bool
) -> None:
    """The learner sees the unknown error (shown as "unavailable"); alerting sees ERROR."""
    runner = _entry_with_runner(monkeypatch)

    def failed_turn(*_args: object, **_kwargs: object) -> object:
        yield from ()
        return TurnOutcome(
            reason=None,
            taught=False,
            error_code="provider_error",
            error_type="FeedbackRepairError",
            error_reason="repair_exhausted",
        )

    runner.side_effect = failed_turn
    errors: list[tuple] = []
    monkeypatch.setattr(app.logger, "error", lambda *args, **_k: errors.append(args))
    with pytest.raises(AppError) as exc:
        list(
            entry.agent_lesson_events(
                app,
                user_bid="learner",
                shifu_bid="course",
                outline_bid="lesson",
                preview_mode=preview_mode,
            )
        )
    assert exc.value.code == ERROR_CODE["server.common.unknownError"]
    assert len(errors) == 1
    rendered = errors[0][0] % errors[0][1:]
    assert rendered.startswith("lesson turn failed in the engine")
    assert "engine_code=provider_error" in rendered
    assert "engine_error=FeedbackRepairError" in rendered
    assert "engine_reason=repair_exhausted" in rendered
    assert errors[0][1:] == (
        "course",
        "lesson",
        preview_mode,
        "provider_error",
        "FeedbackRepairError",
        "repair_exhausted",
    )


def test_an_input_budget_stop_is_not_alerted(app: object, monkeypatch: object) -> None:
    runner = _entry_with_runner(monkeypatch)

    def failed_turn(*_args: object, **_kwargs: object) -> object:
        yield from ()
        return TurnOutcome(
            reason=None, taught=False, error_code="input_budget_exceeded"
        )

    runner.side_effect = failed_turn
    errors: list[tuple] = []
    monkeypatch.setattr(app.logger, "error", lambda *args, **_k: errors.append(args))
    with pytest.raises(AppError):
        list(
            entry.agent_lesson_events(
                app, user_bid="learner", shifu_bid="course", outline_bid="lesson"
            )
        )
    assert errors == []


def test_failed_turn_a_reset_discarded_is_marked_for_the_stream(
    app: object, monkeypatch: object
) -> None:
    runner = _entry_with_runner(monkeypatch)

    def failed_turn(*_args: object, **_kwargs: object) -> object:
        yield from ()
        return TurnOutcome(reason=None, taught=False, discarded=True)

    runner.side_effect = failed_turn
    with pytest.raises(entry.DiscardedTurnError) as exc:
        list(
            entry.agent_lesson_events(
                app,
                user_bid="learner",
                shifu_bid="course",
                outline_bid="lesson",
            )
        )
    assert exc.value.code == ERROR_CODE["server.common.unknownError"]


@pytest.mark.parametrize("reason", ["end", "interaction", "finished"])
def test_turn_a_reset_discarded_stops_the_lesson_whatever_its_end(
    app: object, monkeypatch: object, reason: str
) -> None:
    """A turn whose save a reset refused is not carried on, even one that ran out of text.

    A "continue" after it would open the learner's new attempt from the old stream.
    """
    runner = _entry_with_runner(monkeypatch)

    outcomes = iter(
        [
            TurnOutcome(reason=reason, taught=True, discarded=True),
            TurnOutcome(reason="interaction", taught=True),
        ]
    )

    def discarded_turn(*_args: object, **_kwargs: object) -> object:
        yield from ()
        return next(outcomes)

    runner.side_effect = discarded_turn
    with pytest.raises(entry.DiscardedTurnError):
        list(
            entry.agent_lesson_events(
                app,
                user_bid="learner",
                shifu_bid="course",
                outline_bid="lesson",
            )
        )
    assert runner.call_count == 1


def test_input_budget_failure_uses_localized_error_after_the_saved_turn(
    app: object,
    monkeypatch: object,
) -> None:
    runner = _entry_with_runner(monkeypatch)

    def failed_turn(*_args: object, **_kwargs: object) -> object:
        yield from ()
        return TurnOutcome(
            reason=None, taught=False, error_code="input_budget_exceeded"
        )

    runner.side_effect = failed_turn
    with pytest.raises(AppError) as exc:
        list(
            entry.agent_lesson_events(
                app,
                user_bid="learner",
                shifu_bid="course",
                outline_bid="lesson",
            )
        )
    assert exc.value.code == ERROR_CODE["server.learn.agentInputBudgetExceeded"]
    assert "server.learn.agentInputBudgetExceeded" not in str(exc.value)
    assert runner.call_count == 1


def test_going_back_hands_the_turn_the_plan_for_where_it_went_back_to(
    app: object, monkeypatch: object
) -> None:
    runner = _entry_with_runner(monkeypatch)
    plan = object()
    asked: dict = {}

    def _plan(**kwargs: object) -> object:
        asked.update(kwargs)
        return plan

    monkeypatch.setattr(entry, "plan_rewind", _plan)
    _reload(app, user_input={"way": ["Right"]})

    assert asked == {
        "user_bid": "learner",
        "outline_bid": "lesson",
        "anchor": "block-1",
        "answering": True,
    }
    assert runner.call_args.kwargs["rewind"] is plan


def test_a_lesson_that_cannot_go_back_says_so_instead_of_running(
    app: object, monkeypatch: object
) -> None:
    from flaskr.service.common.models import AppError
    from flaskr.service.learn.agent.rewind import RewindUnavailableError

    runner = _entry_with_runner(monkeypatch)

    def _unavailable(**_kwargs: object) -> None:
        raise RewindUnavailableError

    monkeypatch.setattr(entry, "plan_rewind", _unavailable)
    with pytest.raises(AppError):
        _reload(app, user_input="")
    runner.assert_not_called()


def test_a_preview_rewinds_the_shared_attempt(app: object, monkeypatch: object) -> None:
    runner = _entry_with_runner(monkeypatch)
    plan = object()
    monkeypatch.setattr(entry, "plan_rewind", Mock(return_value=plan))
    _reload(app, user_input="", preview_mode=True)
    assert runner.call_args.kwargs["rewind"] is plan


def _turn(
    outcomes: list[TurnOutcome | None], calls: list[dict]
) -> Callable[..., object]:
    """Build a turn double: record the call, yield one event, return the next outcome."""

    def produce(*_args: object, **kwargs: object) -> object:
        calls.append(kwargs)
        yield RunMarkdownFlowDTO(
            outline_bid="lesson",
            generated_block_bid=f"block-{len(calls)}",
            type=GeneratedType.CONTENT,
            content="said",
        )
        return outcomes[len(calls) - 1]

    return produce


def test_a_turn_that_ran_out_of_content_is_followed_by_the_next_in_the_same_request(
    app: object, monkeypatch: object
) -> None:
    """The browser never sees a turn's end that is not the lesson's, so the host carries on.

    On the simulation environment (2026-09-24, boundary lessons 3-2 and 3-3) a lesson whose
    model stopped without `finish` stayed "in progress" until the learner opened it again.
    """
    runner = _entry_with_runner(monkeypatch)
    calls: list[dict] = []
    runner.side_effect = _turn(
        [
            TurnOutcome(reason="end", taught=True),
            TurnOutcome(reason="end", taught=True),
            TurnOutcome(reason="interaction", taught=True),
        ],
        calls,
    )

    events = list(
        entry.agent_lesson_events(
            app,
            user_bid="learner",
            shifu_bid="course",
            outline_bid="lesson",
            user_input={"choice": ["a"]},
        )
    )

    assert [e.generated_block_bid for e in events] == ["block-1", "block-2", "block-3"]
    # The learner's input belongs to the first turn; the ones after it are the host's continue.
    assert [c["user_input"] for c in calls] == [{"choice": ["a"]}, None, None]


def test_debug_rewind_does_not_reapply_future_variables_on_automatic_continuation(
    app: object, monkeypatch: object
) -> None:
    """Every replacement turn resumes restored memory without the discarded UI snapshot."""
    runner = _entry_with_runner(monkeypatch)
    calls: list[dict] = []
    runner.side_effect = _turn(
        [
            TurnOutcome(reason="end", taught=True),
            TurnOutcome(reason="end", taught=True),
            TurnOutcome(reason="interaction", taught=True),
        ],
        calls,
    )
    plan = object()
    store = Mock()
    store.plan_rewind.return_value = plan
    browser_variables = {"prefix": "kept", "future_answer": "discard"}

    _reload(
        app,
        preview_mode=True,
        debug_store=store,
        script_override="Unsaved draft",
        preview_variables=browser_variables,
        reload_element_bid="interaction-1",
        user_input={"answer": ["revised"]},
    )

    store.plan_rewind.assert_called_once_with(
        script="Unsaved draft",
        block_bid="block-1",
        answering=True,
        element_bid="interaction-1",
    )
    assert [call["rewind"] for call in calls] == [plan, None, None]
    assert [call["preview_variables"] for call in calls] == [
        browser_variables,
        None,
        None,
    ]


@pytest.mark.parametrize(
    "outcome",
    [
        TurnOutcome(reason="finished", taught=True),
        TurnOutcome(reason="interaction", taught=True),
        # Out of content having said nothing: the model has nothing to add and did not say so.
        TurnOutcome(reason="end", taught=False),
        None,
    ],
)
def test_a_turn_that_waits_ends_or_says_nothing_is_not_followed(
    app: object, monkeypatch: object, outcome: TurnOutcome | None
) -> None:
    runner = _entry_with_runner(monkeypatch)
    calls: list[dict] = []
    runner.side_effect = _turn([outcome, TurnOutcome(reason="end", taught=True)], calls)

    events = list(
        entry.agent_lesson_events(
            app, user_bid="learner", shifu_bid="course", outline_bid="lesson"
        )
    )

    assert len(events) == 1
    assert len(calls) == 1


def test_debug_automatic_continuation_keeps_saved_memory(
    app: object, monkeypatch: object
) -> None:
    """Use browser variables only for the first turn of a Debug request."""
    runner = _entry_with_runner(monkeypatch)
    calls: list[dict] = []
    runner.side_effect = _turn(
        [
            TurnOutcome(reason="end", taught=True),
            TurnOutcome(reason="end", taught=True),
            TurnOutcome(reason="interaction", taught=True),
        ],
        calls,
    )
    browser_variables = {"goal": "learn", "answer": "selected"}

    list(
        entry.agent_lesson_events(
            app,
            user_bid="teacher",
            shifu_bid="course",
            outline_bid="lesson",
            preview_mode=True,
            debug_store=object(),
            script_override="Unsaved draft",
            preview_variables=browser_variables,
            user_input={"answer": ["selected"]},
        )
    )
    assert [call["rewind"] for call in calls] == [None, None, None]
    assert [call["user_input"] for call in calls] == [
        {"answer": ["selected"]},
        None,
        None,
    ]
    assert [call["preview_variables"] for call in calls] == [
        browser_variables,
        None,
        None,
    ]

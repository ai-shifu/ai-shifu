"""Verify billable usage is persisted and queued for settlement."""

from collections.abc import Iterator

import pytest
from flask import Flask
from flaskr import dao
from flaskr.service.metering import UsageContext, record_llm_usage, record_tts_usage
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_DICT,
    BILL_USAGE_SCENE_GATEWAY,
    BILL_USAGE_SCENE_LEARN,
    BILL_USAGE_SCENE_LEGACY_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_SCENE_PROFILE,
    BILL_USAGE_SCENE_PUBLISH,
    BILL_USAGE_SCENE_SYSTEM,
    BILL_USAGE_SCENE_TRYOUT,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
    USAGE_SCENE_NAMES,
    normalize_usage_scene,
    stored_usage_scene_name,
    usage_scene_name,
)
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.metering.scenes import reporting_scene, reporting_scene_expr
from flaskr.service.shifu.models import PublishedShifu
from flaskr.util.uuid import generate_id
from sqlalchemy.exc import OperationalError

_BUILTIN_DEMO_SHIFU_BID = "demo-configured-1"


@pytest.fixture
def metering_app() -> Iterator[Flask]:
    app = Flask(__name__)
    app.testing = True
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": "sqlite:///:memory:",
            "ai_shifu_admin": "sqlite:///:memory:",
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        TZ="UTC",
    )
    dao.db.init_app(app)
    with app.app_context():
        dao.db.create_all()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def test_record_llm_usage_persists(metering_app: object) -> None:
    with metering_app.app_context():
        context = UsageContext(
            user_bid="user-1",
            shifu_bid="shifu-1",
            usage_scene=BILL_USAGE_SCENE_PROD,
        )
        usage_bid = record_llm_usage(
            metering_app,
            context,
            provider="openai",
            model="gpt-test",
            is_stream=True,
            input=10,
            input_cache=4,
            output=20,
            total=30,
            latency_ms=123,
        )
        assert usage_bid
        record = BillUsageRecord.query.filter_by(usage_bid=usage_bid).first()
        assert record is not None
        assert record.usage_type == BILL_USAGE_TYPE_LLM
        assert record.input == 10
        assert record.input_cache == 4
        assert record.output == 20
        assert record.total == 30
        assert record.billable == 1


def test_record_llm_usage_attaches_learning_mode_metadata(
    metering_app: object,
) -> None:
    with metering_app.app_context():
        usage_bid = record_llm_usage(
            metering_app,
            UsageContext(
                user_bid="user-learning-mode-1",
                shifu_bid="shifu-learning-mode-1",
                usage_scene=BILL_USAGE_SCENE_PROD,
                learning_mode="classroom",
            ),
            provider="openai",
            model="gpt-test",
            is_stream=False,
            input=10,
            output=20,
            total=30,
            extra={"usage_source": "lesson"},
        )
        record = BillUsageRecord.query.filter_by(usage_bid=usage_bid).first()

    assert record is not None
    assert record.extra == {
        "usage_source": "lesson",
        "learning_mode": "classroom",
    }


def test_record_llm_usage_enqueues_settlement_for_billable_root_usage(
    metering_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, *, usage_bid: captured.append(usage_bid),
    )

    with metering_app.app_context():
        usage_bid = record_llm_usage(
            metering_app,
            UsageContext(
                user_bid="user-enqueue-1",
                shifu_bid="shifu-enqueue-1",
                usage_scene=BILL_USAGE_SCENE_PROD,
            ),
            provider="openai",
            model="gpt-test",
            is_stream=False,
            input=3,
            output=5,
            total=8,
        )

    assert captured == [usage_bid]


def test_record_tts_usage_preview_defaults_to_billable_on(metering_app: object) -> None:
    with metering_app.app_context():
        context = UsageContext(
            user_bid="user-2",
            shifu_bid="shifu-2",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )
        parent_usage_bid = generate_id(metering_app)
        segment_usage_bid = record_tts_usage(
            metering_app,
            context,
            provider="minimax",
            model="speech-01",
            is_stream=True,
            input=12,
            output=12,
            total=12,
            word_count=12,
            duration_ms=1500,
            latency_ms=50,
            record_level=1,
            parent_usage_bid=parent_usage_bid,
            segment_index=0,
        )
        assert segment_usage_bid

        parent_record_bid = record_tts_usage(
            metering_app,
            context,
            usage_bid=parent_usage_bid,
            provider="minimax",
            model="speech-01",
            is_stream=True,
            input=30,
            output=28,
            total=28,
            word_count=28,
            duration_ms=2000,
            record_level=0,
            segment_count=1,
        )
        assert parent_record_bid == parent_usage_bid

        parent_record = BillUsageRecord.query.filter_by(
            usage_bid=parent_usage_bid
        ).first()
        assert parent_record is not None
        assert parent_record.usage_type == BILL_USAGE_TYPE_TTS
        assert parent_record.billable == 1
        assert parent_record.extra is None
        assert parent_record.record_level == 0
        assert parent_record.segment_count == 1


def test_record_tts_usage_only_enqueues_root_billable_record(
    metering_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, *, usage_bid: captured.append(usage_bid),
    )

    with metering_app.app_context():
        context = UsageContext(
            user_bid="user-tts-enqueue-1",
            shifu_bid="shifu-tts-enqueue-1",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )
        parent_usage_bid = generate_id(metering_app)

        record_tts_usage(
            metering_app,
            context,
            provider="minimax",
            model="speech-01",
            is_stream=True,
            input=10,
            output=10,
            total=10,
            word_count=10,
            duration_ms=1000,
            record_level=1,
            parent_usage_bid=parent_usage_bid,
            segment_index=0,
        )
        record_tts_usage(
            metering_app,
            context,
            usage_bid=parent_usage_bid,
            provider="minimax",
            model="speech-01",
            is_stream=True,
            input=20,
            output=20,
            total=20,
            word_count=20,
            duration_ms=2000,
            record_level=0,
            segment_count=1,
        )

    assert captured == [parent_usage_bid]


def test_record_debug_usage_respects_explicit_non_billable_override(
    metering_app: object,
) -> None:
    with metering_app.app_context():
        context = UsageContext(
            user_bid="user-3",
            shifu_bid="shifu-3",
            usage_scene=BILL_USAGE_SCENE_DEBUG,
            billable=0,
        )
        usage_bid = record_llm_usage(
            metering_app,
            context,
            provider="openai",
            model="gpt-test",
            is_stream=False,
            input=5,
            output=7,
            total=12,
        )
        assert usage_bid
        record = BillUsageRecord.query.filter_by(usage_bid=usage_bid).first()
        assert record is not None
        assert record.billable == 0


def test_record_llm_usage_skips_settlement_enqueue_for_non_billable_usage(
    metering_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, *, usage_bid: captured.append(usage_bid),
    )

    with metering_app.app_context():
        record_llm_usage(
            metering_app,
            UsageContext(
                user_bid="user-override-1",
                shifu_bid="shifu-override-1",
                usage_scene=BILL_USAGE_SCENE_DEBUG,
                billable=0,
            ),
            provider="openai",
            model="gpt-test",
            is_stream=False,
            input=5,
            output=7,
            total=12,
        )

    assert captured == []


def test_record_llm_usage_marks_builtin_demo_course_non_billable(
    metering_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, *, usage_bid: captured.append(usage_bid),
    )
    monkeypatch.setattr(
        "flaskr.service.shifu.demo_courses.get_dynamic_config",
        lambda key, default="": (
            _BUILTIN_DEMO_SHIFU_BID if key == "DEMO_SHIFU_BID" else default
        ),
    )

    with metering_app.app_context():
        usage_bid = record_llm_usage(
            metering_app,
            UsageContext(
                user_bid="user-demo-llm-1",
                shifu_bid=_BUILTIN_DEMO_SHIFU_BID,
                usage_scene=BILL_USAGE_SCENE_PROD,
            ),
            provider="openai",
            model="gpt-test",
            is_stream=False,
            input=8,
            output=13,
            total=21,
        )
        record = BillUsageRecord.query.filter_by(usage_bid=usage_bid).first()

    assert record is not None
    assert record.billable == 0
    assert captured == []


def test_a_failed_demo_lookup_still_records_billable_usage(
    metering_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, *, usage_bid: captured.append(usage_bid),
    )

    def _lookup_fails(_app: object, _shifu_bid: str) -> bool:
        message = "course table unavailable"
        raise RuntimeError(message)

    monkeypatch.setattr(
        "flaskr.service.metering.recorder.is_builtin_demo_shifu", _lookup_fails
    )

    with metering_app.app_context():
        usage_bid = record_llm_usage(
            metering_app,
            UsageContext(
                user_bid="user-lookup-failure",
                shifu_bid="course-1",
                usage_scene=BILL_USAGE_SCENE_PROD,
            ),
            provider="openai",
            model="gpt-test",
            is_stream=True,
            input=8,
            output=13,
            total=21,
        )
        record = BillUsageRecord.query.filter_by(usage_bid=usage_bid).first()

    assert record is not None
    assert record.billable == 1
    assert captured == [usage_bid]


_CONNECTION_LOST = OperationalError("SELECT 1", {}, ConnectionError())


def _record_course_usage(app: Flask) -> str:
    return record_llm_usage(
        app,
        UsageContext(user_bid="learner", shifu_bid="course-1"),
        provider="openai",
        model="gpt-test",
        is_stream=True,
        input=8,
        output=13,
        total=21,
    )


def test_a_database_error_on_the_caller_session_still_propagates(
    metering_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hiding it would only move the failure to the caller's next commit."""

    def _lookup_fails(_app: object, _shifu_bid: str) -> bool:
        raise _CONNECTION_LOST

    monkeypatch.setattr(
        "flaskr.service.metering.recorder.is_builtin_demo_shifu", _lookup_fails
    )
    with metering_app.app_context(), pytest.raises(OperationalError):
        _record_course_usage(metering_app)


@pytest.mark.parametrize(
    "error",
    [_CONNECTION_LOST, RuntimeError("course table unavailable")],
    ids=["database", "ordinary"],
)
def test_a_lookup_error_on_a_fresh_session_records_billable_usage(
    metering_app: Flask, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """A native caller owns no session, so the lookup's failure stays local."""
    from concurrent.futures import ThreadPoolExecutor

    def _lookup_fails(_app: object, _shifu_bid: str) -> bool:
        raise error

    monkeypatch.setattr(
        "flaskr.service.metering.recorder.is_builtin_demo_shifu", _lookup_fails
    )
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, **_kwargs: None,
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        usage_bid = executor.submit(_record_course_usage, metering_app).result(
            timeout=10
        )
    row = BillUsageRecord.query.filter_by(usage_bid=usage_bid).one()
    assert row.billable == 1


def test_record_tts_usage_marks_builtin_demo_course_non_billable(
    metering_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, *, usage_bid: captured.append(usage_bid),
    )
    monkeypatch.setattr(
        "flaskr.service.shifu.demo_courses.get_dynamic_config",
        lambda key, default="": (
            _BUILTIN_DEMO_SHIFU_BID if key == "DEMO_SHIFU_BID" else default
        ),
    )

    with metering_app.app_context():
        usage_bid = record_tts_usage(
            metering_app,
            UsageContext(
                user_bid="user-demo-tts-1",
                shifu_bid=_BUILTIN_DEMO_SHIFU_BID,
                usage_scene=BILL_USAGE_SCENE_PREVIEW,
                audio_bid="audio-demo-1",
            ),
            provider="minimax",
            model="speech-01",
            is_stream=True,
            input=18,
            output=18,
            total=18,
            word_count=18,
            duration_ms=1200,
            record_level=0,
            segment_count=1,
        )
        record = BillUsageRecord.query.filter_by(usage_bid=usage_bid).first()

    assert record is not None
    assert record.billable == 0
    assert captured == []


def test_persist_cleanup_targets_failed_session_inside_context(
    app: object, monkeypatch: object
) -> None:
    """The autonomous unit of work cleans up INSIDE the pushed context (targeting the session that failed) and classifies the failure: ordinary errors roll back, protocol interrupts invalidate."""
    from flask import current_app
    from flaskr import dao
    from flaskr.service.metering import recorder as recorder_module
    from sqlalchemy.exc import ResourceClosedError

    events = []

    def _fake_cleanup(exc: object, *, source: object, session: object = None) -> object:
        # Must be called while the pushed app context is active.
        _ = (source, session)
        events.append((type(exc).__name__, current_app._get_current_object() is app))
        return "cleaned"

    monkeypatch.setattr(dao, "cleanup_session_after", _fake_cleanup)

    class _FailingSession:
        def add(self, _record: object) -> None:
            pass

        def commit(self) -> None:
            message = "desynced"
            raise ResourceClosedError(message)

    monkeypatch.setattr(dao, "db", type("D", (), {"session": _FailingSession()}))
    monkeypatch.setattr(
        recorder_module, "db", type("D", (), {"session": _FailingSession()})
    )

    ok = recorder_module._persist_usage_record(app, object())

    assert ok is False
    assert events == [("ResourceClosedError", True)]


def test_persist_invalidates_on_base_exception_interrupt(
    app: object, monkeypatch: object
) -> None:
    from flaskr import dao
    from flaskr.service.metering import recorder as recorder_module

    invalidations = []
    monkeypatch.setattr(
        dao,
        "invalidate_session",
        lambda *, source, _session=None: invalidations.append(source) or True,
    )

    class _Interrupt(BaseException):
        pass

    class _InterruptedSession:
        def add(self, _record: object) -> None:
            pass

        def commit(self) -> None:
            raise _Interrupt

    monkeypatch.setattr(dao, "db", type("D", (), {"session": _InterruptedSession()}))
    monkeypatch.setattr(
        recorder_module, "db", type("D", (), {"session": _InterruptedSession()})
    )

    with pytest.raises(_Interrupt):
        recorder_module._persist_usage_record(app, object())

    # The unit of work discards the connection first; the app-context
    # teardown then invalidates again as defense in depth.
    assert invalidations[0] == "unit_of_work interrupt"


@pytest.mark.parametrize("kind", ["llm", "tts"])
@pytest.mark.parametrize("course_kind", ["ordinary", "title_demo", "configured_demo"])
def test_native_usage_classifies_cold_course_without_a_caller_context(
    metering_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    course_kind: str,
) -> None:
    """Cold real database/config reads must work on the engine's native thread."""
    from concurrent.futures import ThreadPoolExecutor

    from flask import has_app_context
    from flaskr.dao.uow import unit_of_work
    from flaskr.service.shifu import demo_courses

    course = f"native-{course_kind}-{kind}"
    queued: list[str] = []
    monkeypatch.setattr(demo_courses, "_demo_metadata_cache", {})

    def configured(key: str, default: str = "") -> str:
        """Require a real context for configuration-backed demo classification."""
        assert has_app_context()
        return (
            course
            if course_kind == "configured_demo" and key == "DEMO_EN_SHIFU_BID"
            else default
        )

    monkeypatch.setattr(demo_courses, "get_dynamic_config", configured)
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda _app, *, usage_bid: queued.append(usage_bid),
    )
    with unit_of_work():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid=course,
                title="AI-Shifu Creation Guide"
                if course_kind == "title_demo"
                else "Regular course",
                created_user_bid="system" if course_kind == "title_demo" else "teacher",
            )
        )

    def record() -> str:
        """Persist usage from a native thread and verify temporary scope cleanup."""
        assert not has_app_context()
        context = UsageContext(user_bid="native-learner", shifu_bid=course)
        common = {
            "provider": "test",
            "model": "test-model",
            "is_stream": True,
            "input": 8,
            "output": 13,
            "total": 21,
        }
        if kind == "llm":
            usage_bid = record_llm_usage(metering_app, context, **common)
        else:
            usage_bid = record_tts_usage(
                metering_app, context, word_count=13, duration_ms=100, **common
            )
        assert not has_app_context()
        return usage_bid

    with ThreadPoolExecutor(max_workers=1) as executor:
        usage_bid = executor.submit(record).result(timeout=10)
    row = BillUsageRecord.query.filter_by(usage_bid=usage_bid).one()
    assert row.shifu_bid == course
    assert row.billable == int(course_kind == "ordinary")
    assert queued == ([usage_bid] if course_kind == "ordinary" else [])


def test_classification_reuses_the_caller_session_without_committing(
    metering_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Request-owned pending writes and callbacks stay in their original transaction."""
    from flaskr.dao.uow import on_commit, unit_of_work
    from flaskr.service.metering.recorder import _resolve_billable
    from flaskr.service.shifu import demo_courses

    monkeypatch.setattr(demo_courses, "_demo_metadata_cache", {})
    monkeypatch.setattr(
        demo_courses, "get_dynamic_config", lambda _key, default="": default
    )
    session = dao.db.session()
    callbacks: list[str] = []

    def abort_caller() -> None:
        """Classify pending rows without committing the caller's transaction."""
        with unit_of_work():
            dao.db.session.add(
                PublishedShifu(shifu_bid="pending-caller-course", title="Pending")
            )
            dao.db.session.add(
                PublishedShifu(
                    shifu_bid="pending-title-demo",
                    title="AI-Shifu Creation Guide",
                    created_user_bid="system",
                )
            )
            on_commit(lambda: callbacks.append("committed"))
            assert (
                _resolve_billable(
                    metering_app,
                    context=UsageContext(shifu_bid="pending-title-demo"),
                )
                == 0
            )
            assert (
                _resolve_billable(
                    metering_app,
                    context=UsageContext(shifu_bid="ordinary-unpublished-course"),
                )
                == 1
            )
            assert dao.db.session() is session
            message = "abort caller"
            raise RuntimeError(message)

    with pytest.raises(RuntimeError, match="abort caller"):
        abort_caller()
    assert (
        PublishedShifu.query.filter_by(shifu_bid="pending-caller-course").first()
        is None
    )
    assert callbacks == []
    assert (
        PublishedShifu.query.filter_by(shifu_bid="pending-title-demo").first() is None
    )


def test_usage_dictionary_and_write_codes_are_exclusively_current() -> None:
    assert set(BILL_USAGE_SCENE_DICT.values()) == set(USAGE_SCENE_NAMES)
    assert list(USAGE_SCENE_NAMES.values()) == [
        "learn",
        "preview",
        "debug",
        "tryout",
        "publish",
        "profile",
        "gateway",
        "system",
    ]
    for code, name in USAGE_SCENE_NAMES.items():
        assert normalize_usage_scene(code, strict=True) == code
        assert usage_scene_name(code) == name
    assert (
        normalize_usage_scene(BILL_USAGE_SCENE_LEGACY_DEBUG) == BILL_USAGE_SCENE_TRYOUT
    )
    assert BILL_USAGE_SCENE_DEBUG == 1209
    assert usage_scene_name("debug") == usage_scene_name(1209) == "debug"
    assert stored_usage_scene_name("debug") == stored_usage_scene_name(1201) == "tryout"
    assert stored_usage_scene_name(1209) == "debug"
    assert usage_scene_name("production") == usage_scene_name("learning") == "learn"
    assert usage_scene_name(9999) == ""


@pytest.mark.usefixtures("metering_app")
def test_historical_scene_is_identical_in_python_and_sql_without_updates() -> None:
    cases = [
        (
            BILL_USAGE_SCENE_LEGACY_DEBUG,
            {"generation_name": "shifu_summary"},
            BILL_USAGE_SCENE_PUBLISH,
        ),
        (
            BILL_USAGE_SCENE_LEGACY_DEBUG,
            {"generation_name": "questionnaire"},
            BILL_USAGE_SCENE_PROFILE,
        ),
        (
            BILL_USAGE_SCENE_LEGACY_DEBUG,
            {"generation_name": "profile.model"},
            BILL_USAGE_SCENE_PROFILE,
        ),
        (
            BILL_USAGE_SCENE_LEGACY_DEBUG,
            {"generation_name": "profile_onboarding_assistant_compiler"},
            BILL_USAGE_SCENE_SYSTEM,
        ),
        (
            BILL_USAGE_SCENE_LEGACY_DEBUG,
            {"generation_name": "profile_onboarding_assistant_localizer"},
            BILL_USAGE_SCENE_SYSTEM,
        ),
        (BILL_USAGE_SCENE_LEGACY_DEBUG, None, BILL_USAGE_SCENE_TRYOUT),
        (
            BILL_USAGE_SCENE_PROD,
            {"generation_name": "agent_model_probe"},
            BILL_USAGE_SCENE_SYSTEM,
        ),
        (
            BILL_USAGE_SCENE_PROD,
            {"generation_name": "agent_memory_quality_read"},
            BILL_USAGE_SCENE_SYSTEM,
        ),
        (
            BILL_USAGE_SCENE_PROD,
            {"generation_name": "learner_profile_optimize"},
            BILL_USAGE_SCENE_PROFILE,
        ),
        (
            BILL_USAGE_SCENE_PROD,
            {"billing_source": "model_gateway"},
            BILL_USAGE_SCENE_GATEWAY,
        ),
        (BILL_USAGE_SCENE_PROD, ["old"], BILL_USAGE_SCENE_LEARN),
        *((code, {}, code) for code in USAGE_SCENE_NAMES),
    ]
    for index, (raw, extra, _) in enumerate(cases):
        dao.db.session.add(
            BillUsageRecord(usage_bid=f"history-{index}", usage_scene=raw, extra=extra)
        )
    dao.db.session.flush()
    result = (
        dao.db.session.query(BillUsageRecord, reporting_scene_expr(BillUsageRecord))
        .order_by(BillUsageRecord.id)
        .all()
    )
    for (record, sql_code), (raw, extra, expected) in zip(result, cases, strict=True):
        assert sql_code == reporting_scene(record) == expected
        assert record.usage_scene == raw
        assert record.extra == extra

"""Exercise the authenticated dictation endpoint with generated PCM and simulated speech."""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import wave
from contextlib import nullcontext
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from typing import TYPE_CHECKING
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from flaskr.api import dictation as adapters
from flaskr.api.dictation import (
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsage,
)
from flaskr.dao import bounded_redis_client, db
from flaskr.dao.uow import unit_of_work
from flaskr.service.billing.admission import admit_creator_usage
from flaskr.service.billing.daily_aggregates import aggregate_daily_usage_metrics
from flaskr.service.billing.read_models import build_billing_ledger_page
from flaskr.service.billing.settlement import settle_bill_usage
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.dashboard.funcs import build_dashboard_course_detail
from flaskr.service.learn import dictation
from flaskr.service.learn.agent.lesson_source import resolve_lesson_source
from flaskr.service.learn.agent.session_store import stage_lesson_attempt_source
from flaskr.service.learn.models import LearnGeneratedElement
from flaskr.service.metering.api import UsageContext, record_llm_usage, record_tts_usage
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.order.consts import LEARN_STATUS_IN_PROGRESS, LEARN_STATUS_RESET
from flaskr.service.shifu.admin_operations.courses_credit_usage import (
    get_operator_course_credit_usages,
)
from flaskr.service.shifu.consts import ASK_MODE_DISABLE, ASK_MODE_ENABLE
from flaskr.service.shifu.models import AiCourseAuth, DraftShifu, PublishedShifu
from flaskr.service.shifu.shifu_publish_funcs import publish_shifu_draft
from flaskr.service.user.repository import create_user_entity
from flaskr.service.user.utils import generate_token
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import event
from werkzeug.serving import make_server

from tests.common.fixtures.model_factories import (
    make_generated_element,
    make_progress_record,
)
from tests.service.learn import published_course

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from flask import Flask
    from werkzeug.test import TestResponse

PCM = b"\x01\x02" * 4_000
runtime_dependencies = published_course.runtime_dependencies

ORIGIN = "https://learn.example.com"


@dataclass
class Lesson:
    """An authenticated learner and active saved control backed by the test app."""

    app: Flask
    course: str
    outline: str
    learner: str
    owner: str
    token: str
    progress: str
    anchor: str
    provider: Mock
    redis: Mock
    preview: bool

    def upload(
        self,
        pcm: bytes = PCM,
        *,
        origin: str = ORIGIN,
        token: str | None = None,
        **fields: object,
    ) -> TestResponse:
        """Send the same multipart fields as the learner client."""
        url = f"/api/learn/shifu/{self.course}/follow-up/{self.outline}/transcription"
        data = {
            "file": (BytesIO(pcm), "synthetic.pcm", "audio/pcm"),
            "anchor_element_bid": self.anchor,
            "preview_mode": str(self.preview).lower(),
            "input_kind": "interaction",
            **fields,
        }
        return self.app.test_client().post(
            url,
            data=data,
            base_url=ORIGIN,
            headers={"Origin": origin, "Token": self.token if token is None else token},
        )


@pytest.fixture
def lesson(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    runtime_dependencies: None,
) -> Lesson:
    _ = runtime_dependencies
    preview = getattr(request, "param", True)
    course = published_course._seed_course(app, publish=False)
    learner, progress, anchor = (uuid4().hex for _ in range(3))
    scope = {
        "shifu_bid": course.course_bid,
        "outline_bid": course.outline_bid,
        "user_bid": learner,
    }
    with app.app_context(), unit_of_work():
        create_user_entity(user_bid=learner, identify=learner, nickname="Learner")
        token = generate_token(app, learner)
        draft = DraftShifu.query.filter_by(shifu_bid=course.course_bid).one()
        draft.dictation_enabled = True
        draft.dictation_model_slot = "2"
        draft.ask_enabled_status = ASK_MODE_DISABLE
        db.session.add(
            AiCourseAuth(
                course_id=course.course_bid, user_id=learner, auth_type="view", status=1
            )
        )
        db.session.add(
            make_progress_record(
                shifu_bid=scope["shifu_bid"],
                outline_item_bid=scope["outline_bid"],
                user_bid=learner,
                progress_record_bid=progress,
                status=LEARN_STATUS_IN_PROGRESS,
            )
        )
        db.session.add(
            make_generated_element(
                shifu_bid=scope["shifu_bid"],
                outline_item_bid=scope["outline_bid"],
                user_bid=learner,
                progress_record_bid=progress,
                element_bid=anchor,
                element_type="interaction",
                is_final=1,
                content_text="?[...Your answer]",
            )
        )
    if not preview:
        publish_shifu_draft(
            app, course.user_bid, course.course_bid, "", sync_summary=True
        )
    with app.app_context(), unit_of_work():
        source = resolve_lesson_source(app, **scope, preview_mode=preview)
        assert stage_lesson_attempt_source(**scope, source=source.source)

    send = Mock(return_value=TranscriptionResult("  Editable text.  "))
    monkeypatch.setitem(
        adapters._ADAPTERS,
        "simulated",
        lambda _read, model: lambda wav, timeout: send(model, wav, timeout),
    )
    monkeypatch.setitem(app.config, "DICTATION_ENABLED", "true")
    monkeypatch.setitem(app.config, "DICTATION_MODEL_1_ID", "simulated/default")
    monkeypatch.setitem(app.config, "DICTATION_MODEL_2_ID", "simulated/selected")
    monkeypatch.setitem(
        app.extensions, "dictation_catalog", app.extensions["dictation_catalog"]
    )
    adapters.register_dictation_catalog(app)
    redis = Mock()
    redis.eval.return_value = 1
    redis.ping.return_value = True
    monkeypatch.setattr(dictation, "get_redis_client", lambda: redis)
    monkeypatch.setattr(dictation, "bounded_redis_client", nullcontext)
    return Lesson(
        app,
        course.course_bid,
        course.outline_bid,
        learner,
        course.user_bid,
        token,
        progress,
        anchor,
        send,
        redis,
        preview,
    )


def test_authentic_lesson_answer_uses_the_course_binding_without_follow_ups(
    lesson: Lesson,
) -> None:
    response = lesson.upload(dictation_model="forged/secret", dictation_model_slot="1")
    assert response.get_json().get("data") == {"text": "Editable text."}, (
        response.get_json()
    )
    assert response.headers["Cache-Control"] == "no-store"
    lesson.provider.assert_called_once()
    model, wav, timeout = lesson.provider.call_args.args
    assert model == "selected"
    assert 29 < timeout <= 30
    with wave.open(BytesIO(wav)) as recording:
        assert recording.getparams()[:4] == (1, 2, 16_000, 4_000)
        assert recording.readframes(4_000) == PCM


def _usage_rows(lesson: Lesson, count: int) -> list[BillUsageRecord]:
    deadline = monotonic() + 2
    while True:
        with lesson.app.app_context():
            rows = BillUsageRecord.query.filter_by(shifu_bid=lesson.course).all()
        if len(rows) >= count or monotonic() >= deadline:
            assert len(rows) == count
            return rows
        sleep(0.01)


def test_stalled_redis_keeps_lesson_history_available_and_blocks_upload(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    from redis import Redis

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(4)
        client = Redis(
            host="127.0.0.1",
            port=listener.getsockname()[1],
            socket_timeout=3,
            lib_name=None,
            lib_version=None,
        )
        monkeypatch.setattr(dictation, "get_redis_client", lambda: client)
        monkeypatch.setattr(dictation, "bounded_redis_client", bounded_redis_client)
        # Use the real Redis pool in this test. The peer accepts the request
        # and holds each unanswered connection until the caller closes it.
        frames = []

        def stall() -> None:
            for _ in range(2):
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(4)
                    data = b""
                    while chunk := connection.recv(8192):
                        data += chunk
                    frames.append(data)

        worker = Thread(target=stall, daemon=True)
        worker.start()
        start = monotonic()
        record = (
            lesson.app.test_client()
            .get(
                f"/api/learn/shifu/{lesson.course}/records/{lesson.outline}?preview_mode=true",
                base_url=ORIGIN,
                headers={"Token": lesson.token},
            )
            .get_json()["data"]
        )
        elapsed = monotonic() - start
        assert record["elements"]
        assert record["dictation_enabled"] is False
        assert elapsed < 2.5
        assert lesson.upload().get_json()["code"] != 0
        worker.join(5)
        assert len(frames) == 2
        assert sum(frame.count(b"EVAL") for frame in frames) == 1
        lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    "lesson", [True, False], indirect=True, ids=["preview", "published"]
)
def test_invocation_records_resolved_context_and_only_reported_usage(
    lesson: Lesson,
) -> None:
    lesson.provider.return_value = TranscriptionResult(
        "SYNTHETIC_PRIVATE_TRANSCRIPT",
        TranscriptionUsage(
            input_tokens=31,
            output_tokens=0,
            input_audio_tokens=29,
            audio_duration_ms=17,
        ),
    )
    response = lesson.upload(dictation_model="forged/model")
    assert response.get_json()["data"] == {"text": "SYNTHETIC_PRIVATE_TRANSCRIPT"}
    (row,) = _usage_rows(lesson, 1)
    assert (row.usage_type, row.record_level, row.billable, row.status) == (
        1103,
        0,
        0,
        0,
    )
    assert row.usage_scene == (1202 if lesson.preview else 1203)
    assert (
        row.user_bid,
        row.shifu_bid,
        row.outline_item_bid,
        row.progress_record_bid,
    ) == (
        lesson.learner,
        lesson.course,
        lesson.outline,
        lesson.progress,
    )
    assert (row.provider, row.model) == ("simulated", "selected")
    assert row.extra == {
        "outcome": "transcribed",
        "reported_usage": {
            "input_tokens": 31,
            "output_tokens": 0,
            "total_tokens": None,
            "input_audio_tokens": 29,
            "input_text_tokens": None,
            "audio_duration_ms": 17,
        },
    }
    assert not row.error_message
    lesson.provider.assert_called_once()
    lesson.redis.eval.assert_called_once()


def test_configured_identifier_longer_than_metering_column_is_preserved(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = "model/version-" + "test" * 30
    monkeypatch.setitem(lesson.app.config, "DICTATION_MODEL_2_ID", f"simulated/{model}")
    adapters.register_dictation_catalog(lesson.app)

    assert lesson.upload().get_json()["data"] == {"text": "Editable text."}
    (row,) = _usage_rows(lesson, 1)
    assert lesson.provider.call_args.args[0] == model
    assert row.model == model[:100]
    assert row.extra["configured_model"] == model


@pytest.mark.parametrize("lesson", [False], indirect=True, ids=["published"])
def test_dictation_does_not_admit_or_charge_course_credits(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = lesson.app
    monkeypatch.setenv("BILL_ENABLED", "true")
    with app.app_context(), pytest.raises(AppError) as rejected:
        admit_creator_usage(app, creator_bid=lesson.owner, shifu_bid=lesson.course)
    assert rejected.value.code == ERROR_CODE["server.billing.creditInsufficient"]
    before = build_dashboard_course_detail(app, lesson.owner, lesson.course)

    lesson.provider.return_value = TranscriptionResult(
        "Editable text.", TranscriptionUsage(total_tokens=99, audio_duration_ms=55)
    )
    assert lesson.upload().get_json()["data"] == {"text": "Editable text."}
    (row,) = _usage_rows(lesson, 1)

    settlement = settle_bill_usage(app, usage_bid=row.usage_bid)
    assert settlement.reason == "non_billable"
    assert settlement.consumed_credits == 0
    assert build_billing_ledger_page(app, lesson.owner).total == 0
    assert (
        get_operator_course_credit_usages(
            app, shifu_bid=lesson.course, page_index=1, page_size=10
        ).total
        == 0
    )
    aggregate = aggregate_daily_usage_metrics(app, shifu_bid=lesson.course)
    assert aggregate.usage_count == 0
    assert aggregate.row_count == 0
    after = build_dashboard_course_detail(app, lesson.owner, lesson.course)
    assert after.learning_mode_metrics == before.learning_mode_metrics

    context = UsageContext(user_bid=lesson.learner, shifu_bid=lesson.course)
    text = record_llm_usage(
        app,
        context,
        provider="text",
        model="test-chat",
        is_stream=True,
        input=3,
        output=2,
        total=5,
    )
    speech = record_tts_usage(
        app,
        context,
        provider="speech",
        model="test-voice",
        is_stream=True,
        input=8,
        output=8,
        total=8,
        word_count=2,
        duration_ms=800,
    )
    assert {
        record.usage_bid: (record.usage_type, record.billable)
        for record in _usage_rows(lesson, 3)
    } == {row.usage_bid: (1103, 0), text: (1101, 1), speech: (1102, 1)}


def test_preview_availability_stays_current_and_respects_deployment_suspension(
    lesson: Lesson,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = f"/api/learn/shifu/{lesson.course}/records/{lesson.outline}?preview_mode=true"

    def read_record() -> dict:
        return (
            lesson.app.test_client()
            .get(
                url,
                base_url=ORIGIN,
                headers={"Token": lesson.token},
            )
            .get_json()["data"]
        )

    record = read_record()
    assert record["dictation_enabled"] is True
    assert record["elements"][0]["is_dictation_anchor"] is True

    lesson.redis.ping.side_effect = RedisConnectionError()
    assert read_record()["dictation_enabled"] is False

    monkeypatch.setitem(lesson.app.config, "DICTATION_ENABLED", "false")
    adapters.register_dictation_catalog(lesson.app)
    assert read_record()["dictation_enabled"] is False
    assert lesson.upload().get_json()["code"] != 0
    lesson.provider.assert_not_called()
    lesson.redis.eval.assert_not_called()


@pytest.mark.parametrize(
    "lesson", [True, False], indirect=True, ids=["preview", "published"]
)
def test_both_inputs_use_one_course_model_with_independent_permissions(
    lesson: Lesson,
) -> None:
    response = lesson.upload(input_kind="follow_up")
    assert response.get_json()["code"] != 0
    lesson.provider.assert_not_called()
    lesson.redis.eval.assert_not_called()

    answer = lesson.upload()
    assert answer.get_json().get("data") == {"text": "Editable text."}

    with lesson.app.app_context(), unit_of_work():
        model = DraftShifu if lesson.preview else PublishedShifu
        course = model.query.filter_by(shifu_bid=lesson.course, deleted=0).one()
        course.ask_enabled_status = ASK_MODE_ENABLE
    response = lesson.upload(input_kind="follow_up")
    assert response.get_json().get("data") == {"text": "Editable text."}, (
        response.get_json()
    )
    assert [call.args[0] for call in lesson.provider.call_args_list] == [
        "selected",
        "selected",
    ]


def _read_publication(lesson: Lesson, suffix: str = "") -> dict:
    response = lesson.app.test_client().get(
        f"/api/learn/shifu/{lesson.course}{suffix}?preview_mode=false",
        base_url=ORIGIN,
        headers={"Token": lesson.token},
    )
    return response.get_json()["data"]


def _publish(lesson: Lesson) -> None:
    publish_shifu_draft(lesson.app, lesson.owner, lesson.course, "", sync_summary=True)


@pytest.mark.parametrize("lesson", [False, True], indirect=True)
@pytest.mark.parametrize("kind", ["interaction", "follow_up"])
def test_upload_reads_the_unchanged_lesson_structure_once(
    lesson: Lesson, kind: str
) -> None:
    with lesson.app.app_context(), unit_of_work():
        engine = db.engine
        course = DraftShifu if lesson.preview else PublishedShifu
        course.query.filter_by(
            shifu_bid=lesson.course
        ).one().ask_enabled_status = ASK_MODE_ENABLE
    reads = []
    outlines = []
    permissions = []

    def capture(
        _connection: object, _cursor: object, statement: str, *_args: object
    ) -> None:
        sql = statement.lower()
        if "shifu_log_draft_structs" in sql or "shifu_log_published_structs" in sql:
            reads.append(sql)
        if "shifu_draft_outline_items" in sql or "shifu_published_outline_items" in sql:
            outlines.append(sql)
        if "ai_course_auth" in sql:
            permissions.append(sql)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        assert lesson.upload(input_kind=kind).get_json()["data"] == {
            "text": "Editable text."
        }
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(reads) == 1
    assert len(outlines) == 1
    assert len(permissions) == int(lesson.preview)
    lesson.provider.assert_called_once()
    lesson.redis.eval.assert_called_once()


def test_follow_up_respects_the_retained_chapter_and_lesson_override(
    lesson: Lesson,
) -> None:
    from flaskr.service.shifu.models import DraftOutlineItem, LogDraftStruct
    from flaskr.service.shifu.shifu_history_manager import HistoryItem

    with lesson.app.app_context(), unit_of_work():
        chapter = DraftOutlineItem(
            shifu_bid=lesson.course,
            outline_item_bid=uuid4().hex,
            ask_enabled_status=ASK_MODE_ENABLE,
        )
        db.session.add(chapter)
        db.session.flush()
        structure = LogDraftStruct.query.filter_by(shifu_bid=lesson.course).one()
        root = HistoryItem.from_json(structure.struct)
        root.children = [
            HistoryItem(
                type="outline",
                id=chapter.id,
                bid=chapter.outline_item_bid,
                children=root.children,
            )
        ]
        structure.struct = root.to_json()
    assert lesson.upload(input_kind="follow_up").get_json()["code"] == 0
    _usage_rows(lesson, 1)
    with lesson.app.app_context(), unit_of_work():
        leaf = DraftOutlineItem.query.filter_by(outline_item_bid=lesson.outline).one()
        leaf.ask_enabled_status = ASK_MODE_DISABLE
    assert lesson.upload(input_kind="follow_up").get_json()["code"] != 0
    lesson.provider.assert_called_once()
    lesson.redis.eval.assert_called_once()


@pytest.mark.parametrize("hidden", ["neither", "latest", "bound"])
def test_structured_lesson_keeps_its_bound_rows_and_checks_visibility(
    lesson: Lesson, hidden: str
) -> None:
    from flaskr.service.shifu.models import DraftOutlineItem

    with lesson.app.app_context(), unit_of_work():
        bound = DraftOutlineItem.query.filter_by(shifu_bid=lesson.course).one()
        bound.hidden = int(hidden == "bound")
        db.session.add_all(
            [
                DraftShifu(
                    shifu_bid=lesson.course,
                    created_user_bid=lesson.owner,
                    dictation_enabled=False,
                ),
                DraftOutlineItem(
                    shifu_bid=lesson.course,
                    outline_item_bid=lesson.outline,
                    hidden=int(hidden == "latest"),
                ),
            ]
        )
    response = lesson.upload().get_json()
    if hidden == "neither":
        assert response.get("data") == {"text": "Editable text."}
        assert lesson.provider.call_args.args[0] == "selected"
    else:
        assert response["code"] == ERROR_CODE["server.shifu.lessonNotFoundInCourse"]
        lesson.provider.assert_not_called()
        lesson.redis.eval.assert_not_called()


@pytest.mark.parametrize("kind", ["interaction", "follow_up"])
def test_published_upload_still_checks_permission_for_a_retained_draft(
    lesson: Lesson, kind: str
) -> None:
    with lesson.app.app_context(), unit_of_work():
        course = DraftShifu.query.filter_by(shifu_bid=lesson.course).one()
        course.ask_enabled_status = ASK_MODE_ENABLE
    _publish(lesson)
    assert lesson.upload(preview_mode="false", input_kind=kind).get_json()["code"] == 0
    _usage_rows(lesson, 1)
    with lesson.app.app_context(), unit_of_work():
        auth = AiCourseAuth.query.filter_by(
            course_id=lesson.course, user_id=lesson.learner
        ).one()
        auth.status = 0
    rejected = lesson.upload(preview_mode="false", input_kind=kind).get_json()
    assert rejected["code"] == ERROR_CODE["server.shifu.noPermission"]
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_called_once()


@pytest.mark.parametrize("lesson", [False], indirect=True)
@pytest.mark.parametrize("kind", ["interaction", "follow_up"])
def test_publication_controls_both_inputs_without_restarting_the_attempt(
    lesson: Lesson, kind: str
) -> None:
    records = f"/records/{lesson.outline}"
    with lesson.app.app_context(), unit_of_work():
        # The pinned attempt permits questions. Later publications disable them.
        original = PublishedShifu.query.filter_by(shifu_bid=lesson.course).one()
        original.ask_enabled_status = ASK_MODE_ENABLE
        draft = DraftShifu.query.filter_by(shifu_bid=lesson.course, deleted=0).one()
        draft.dictation_enabled = False
        draft.dictation_model_slot = "1"

    before = _read_publication(lesson, records)
    assert before["dictation_enabled"] is True
    assert _read_publication(lesson)["dictation_enabled"] is True
    assert (
        lesson.upload(preview_mode="true", input_kind=kind).get_json()["code"]
        == ERROR_CODE["server.learn.dictationDisabled"]
    )
    assert lesson.upload(input_kind=kind).get_json()["code"] == 0
    assert lesson.provider.call_args.args[0] == "selected"
    _usage_rows(lesson, 1)

    _publish(lesson)
    assert _read_publication(lesson)["dictation_enabled"] is False
    disabled = _read_publication(lesson, records)
    assert disabled["dictation_enabled"] is False
    assert disabled["elements"] == before["elements"]
    assert disabled["follow_up_mode"] == before["follow_up_mode"] == "text"
    rejected = lesson.upload(input_kind=kind).get_json()
    assert rejected["code"] == ERROR_CODE["server.learn.dictationDisabled"]
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_called_once()
    _usage_rows(lesson, 1)

    with lesson.app.app_context(), unit_of_work():
        draft = DraftShifu.query.filter_by(shifu_bid=lesson.course, deleted=0).one()
        draft.dictation_enabled = True
    _publish(lesson)
    assert _read_publication(lesson)["dictation_enabled"] is True
    assert _read_publication(lesson, records)["dictation_enabled"] is True
    assert lesson.upload(input_kind=kind).get_json()["code"] == 0
    assert lesson.provider.call_args.args[0] == "default"
    rows = _usage_rows(lesson, 2)
    assert {row.progress_record_bid for row in rows} == {lesson.progress}
    assert {row.model for row in rows} == {"selected", "default"}


@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_unusable_selection_rejects_but_missing_slot_falls_back(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(lesson.app.config, "DICTATION_MODEL_2_ID", "unregistered/model")
    adapters.register_dictation_catalog(lesson.app)
    assert _read_publication(lesson)["dictation_enabled"] is False
    assert (
        _read_publication(lesson, f"/records/{lesson.outline}")["dictation_enabled"]
        is False
    )
    rejected = lesson.upload().get_json()
    assert rejected["code"] == ERROR_CODE["server.learn.dictationUnavailable"]
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()
    _usage_rows(lesson, 0)

    monkeypatch.setitem(lesson.app.config, "DICTATION_MODEL_2_ID", "")
    adapters.register_dictation_catalog(lesson.app)
    assert lesson.upload().get_json()["code"] == 0
    assert lesson.provider.call_args.args[0] == "default"


@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_republishing_during_dispatch_only_changes_the_next_request(
    lesson: Lesson,
) -> None:
    with lesson.app.app_context(), unit_of_work():
        draft = DraftShifu.query.filter_by(shifu_bid=lesson.course, deleted=0).one()
        draft.dictation_model_slot = "1"

    def republish(*_args: object) -> TranscriptionResult:
        _publish(lesson)
        return TranscriptionResult("In flight")

    lesson.provider.side_effect = republish
    assert lesson.upload().get_json()["data"] == {"text": "In flight"}
    assert _usage_rows(lesson, 1)[0].model == "selected"
    lesson.provider.side_effect = None
    assert lesson.upload().get_json()["code"] == 0
    assert [call.args[0] for call in lesson.provider.call_args_list] == [
        "selected",
        "default",
    ]


@pytest.mark.parametrize(
    "fields",
    [
        {"input_kind": "unknown"},
        {"preview_mode": "unexpected"},
        {"anchor_element_bid": "missing"},
        {"origin": "https://unrelated.example"},
        {"token": "forged"},
        {"file": None},
    ],
)
def test_rejected_inputs_do_not_reserve_or_dispatch(
    lesson: Lesson, fields: dict
) -> None:
    assert lesson.upload(**fields).get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()
    _usage_rows(lesson, 0)


@pytest.mark.parametrize(
    "control",
    [
        "?[Tea|Coffee]",
        "?[%{{sys_lesson_feedback_score}}1|2|...Feedback]",
        "?[Login//_sys_login|...Other]",
        "?[Print//_sys_print|...Other]",
    ],
)
def test_answer_requires_an_editable_non_system_input(
    lesson: Lesson, control: str
) -> None:
    with lesson.app.app_context(), unit_of_work():
        row = LearnGeneratedElement.query.filter_by(element_bid=lesson.anchor).one()
        row.content_text = control
    assert lesson.upload().get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("paid", [False, True], ids=["free", "deleted-order"])
@pytest.mark.parametrize("lesson", [False], indirect=True)
def test_full_lesson_dictation_matches_ordinary_access(
    lesson: Lesson, paid: bool
) -> None:
    from flaskr.service.order.consts import ORDER_STATUS_SUCCESS
    from flaskr.service.order.models import Order
    from flaskr.service.shifu.consts import UNIT_TYPE_VALUE_NORMAL
    from flaskr.service.shifu.models import PublishedOutlineItem

    with lesson.app.app_context(), unit_of_work():
        course = PublishedShifu.query.filter_by(
            shifu_bid=lesson.course, deleted=0
        ).one()
        course.price = 10 if paid else 0
        outline = PublishedOutlineItem.query.filter_by(
            shifu_bid=lesson.course, outline_item_bid=lesson.outline, deleted=0
        ).one()
        outline.type = UNIT_TYPE_VALUE_NORMAL
        if paid:
            db.session.add(
                Order(
                    order_bid=uuid4().hex,
                    shifu_bid=lesson.course,
                    user_bid=lesson.learner,
                    status=ORDER_STATUS_SUCCESS,
                    deleted=1,
                )
            )

    response = lesson.upload().get_json()
    if paid:
        assert response["code"] != 0
        lesson.redis.eval.assert_not_called()
        lesson.provider.assert_not_called()
    else:
        assert response.get("data") == {"text": "Editable text."}


@pytest.mark.parametrize(
    "case", ["revoked_preview", "disabled_course", "reset", "completed", "advanced"]
)
def test_a_stale_or_unauthorized_control_cannot_dispatch(
    lesson: Lesson, case: str
) -> None:
    from flaskr.service.learn.agent.rewind import turn_record
    from flaskr.service.learn.models import LearnProgressRecord
    from flaskr.service.order.consts import LEARN_STATUS_COMPLETED
    from flaskr.service.shifu.consts import BLOCK_TYPE_MDCONTENT_VALUE

    from tests.common.fixtures.model_factories import make_generated_block

    with lesson.app.app_context(), unit_of_work():
        if case == "revoked_preview":
            permission = AiCourseAuth.query.filter_by(
                course_id=lesson.course, user_id=lesson.learner
            ).one()
            permission.status = 0
        elif case == "disabled_course":
            course = DraftShifu.query.filter_by(shifu_bid=lesson.course).one()
            course.dictation_enabled = False
        elif case == "advanced":
            anchor = LearnGeneratedElement.query.filter_by(
                element_bid=lesson.anchor
            ).one()
            anchor.generated_block_bid = uuid4().hex
            document = {
                "messages": 0,
                "memory": {},
                "pending": [],
                "answers": {},
                "turn": 1,
                "finished": False,
            }
            scope = {
                "progress_record_bid": lesson.progress,
                "shifu_bid": lesson.course,
                "outline_item_bid": lesson.outline,
                "user_bid": lesson.learner,
                "type": BLOCK_TYPE_MDCONTENT_VALUE,
                "status": 1,
            }
            db.session.add_all(
                [
                    make_generated_block(
                        **scope,
                        generated_block_bid=anchor.generated_block_bid,
                        position=1,
                        block_content_conf=turn_record(document, []),
                    ),
                    make_generated_block(
                        **scope,
                        generated_block_bid=uuid4().hex,
                        position=2,
                        block_content_conf=turn_record(
                            {**document, "messages": 2, "turn": 2},
                            ["Entered elsewhere"],
                        ),
                    ),
                ]
            )
        else:
            progress = LearnProgressRecord.query.filter_by(
                progress_record_bid=lesson.progress
            ).one()
            progress.status = (
                LEARN_STATUS_RESET if case == "reset" else LEARN_STATUS_COMPLETED
            )
    assert lesson.upload().get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    "pcm",
    [b"", PCM[:-2], PCM + b"x", bytes(len(PCM)), PCM * 481],
    ids=["empty", "short", "unaligned", "silence", "too-long"],
)
def test_pcm_must_fit_the_completed_recording_contract(
    lesson: Lesson, pcm: bytes
) -> None:
    assert lesson.upload(pcm).get_json()["code"] != 0
    lesson.redis.eval.assert_not_called()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize("error", [None, RedisConnectionError, RedisTimeoutError])
def test_redis_outage_or_uncertain_admission_never_replays(
    lesson: Lesson,
    error: type[Exception] | None,
) -> None:
    if error is None:
        lesson.redis.eval.return_value = 0
    else:
        lesson.redis.eval.side_effect = error("synthetic")
    key = (
        "server.learn.dictationRateLimited"
        if error is None
        else "server.common.unknownError"
    )
    assert lesson.upload().get_json()["code"] == ERROR_CODE[key]
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_not_called()


@pytest.mark.parametrize(
    ("result", "data", "outcome", "audio_duration_ms"),
    [
        (TranscriptionResult("   "), {"text": ""}, "no_speech", None),
        (
            TranscriptionError("rate_limited", TranscriptionUsage(audio_duration_ms=0)),
            4024,
            "rate_limited",
            0,
        ),
        (
            TranscriptionError("timeout"),
            ERROR_CODE["server.common.unknownError"],
            "timeout",
            None,
        ),
        (
            ValueError("raw provider response SYNTHETIC_PRIVATE_TRANSCRIPT"),
            ERROR_CODE["server.common.unknownError"],
            "unknown",
            None,
        ),
    ],
    ids=["no-speech", "provider-rate-limit", "timeout", "unexpected-error"],
)
def test_provider_terminal_outcomes_use_one_admission_and_one_invocation(
    lesson: Lesson,
    result: TranscriptionResult | Exception,
    data: dict | int,
    outcome: str,
    audio_duration_ms: int | None,
    capfd: pytest.CaptureFixture,
) -> None:
    if isinstance(result, Exception):
        lesson.provider.side_effect = result
    else:
        lesson.provider.return_value = result
    response = lesson.upload()
    assert response.headers["Cache-Control"] == "no-store"
    assert response.get_json()["code" if isinstance(data, int) else "data"] == data
    lesson.redis.eval.assert_called_once()
    assert len(lesson.redis.method_calls) == 1
    lesson.provider.assert_called_once()
    (row,) = _usage_rows(lesson, 1)
    assert row.billable == 0
    assert row.status == (0 if outcome == "no_speech" else 1)
    assert row.extra == {
        "outcome": outcome,
        "reported_usage": {
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "input_audio_tokens": None,
            "input_text_tokens": None,
            "audio_duration_ms": audio_duration_ms,
        },
    }
    assert not row.error_message
    assert "SYNTHETIC_PRIVATE_TRANSCRIPT" not in "".join(capfd.readouterr())


def test_service_deadline_discards_a_late_provider_result(
    lesson: Lesson,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dictation, "_EXECUTION_SECONDS", 0.15)
    entered, release, finished = Event(), Event(), Event()

    def finish_late(*_args: object) -> TranscriptionResult:
        entered.set()
        release.wait(5)
        finished.set()
        return TranscriptionResult(
            "late transcript", TranscriptionUsage(total_tokens=9)
        )

    lesson.provider.side_effect = finish_late
    try:
        start = monotonic()
        response = lesson.upload()
        assert entered.is_set()
        assert not finished.is_set()
        assert monotonic() - start < 2
        assert response.get_json()["code"] == ERROR_CODE["server.common.unknownError"]
        assert "late transcript" not in response.get_data(as_text=True)
        _usage_rows(lesson, 0)
    finally:
        release.set()
        assert finished.wait(2)
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_called_once()
    (row,) = _usage_rows(lesson, 1)
    assert row.extra["outcome"] == "timeout"
    assert row.extra["reported_usage"]["total_tokens"] == 9


def test_worker_start_after_deadline_never_meters_an_uninvoked_provider(
    lesson: Lesson, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets = []

    def defer_worker(*, target: object, **_kwargs: object) -> Mock:
        targets.append(target)
        return Mock()

    monkeypatch.setattr(dictation, "Thread", defer_worker)
    monkeypatch.setattr(dictation, "_EXECUTION_SECONDS", 0.01)

    assert (
        lesson.upload().get_json()["code"] == ERROR_CODE["server.common.unknownError"]
    )
    (worker,) = targets
    worker()
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_not_called()
    _usage_rows(lesson, 0)


def test_slow_failed_metering_never_delays_transcript_or_replays_attempt(
    lesson: Lesson, caplog: pytest.LogCaptureFixture
) -> None:
    with lesson.app.app_context():
        engine = db.engine
    entered, release = Event(), Event()
    writes = []

    def fail_metering(
        _connection: object, _cursor: object, statement: str, *_args: object
    ) -> None:
        if "INSERT INTO bill_usage" in statement:
            writes.append(statement)
            entered.set()
            release.wait(10)
            message = "SYNTHETIC_PRIVATE_SQL_PARAMETERS"
            raise RuntimeError(message)

    diagnostic = "Transcription usage metering persist failed"
    lesson.app.logger.addHandler(caplog.handler)
    event.listen(engine, "before_cursor_execute", fail_metering)
    try:
        try:
            started = monotonic()
            assert lesson.upload().get_json()["data"] == {"text": "Editable text."}
            assert monotonic() - started < 2
            assert entered.wait(2)
        finally:
            release.set()
        deadline = monotonic() + 2
        while diagnostic not in caplog.text and monotonic() < deadline:
            sleep(0.01)
        assert diagnostic in caplog.text
        assert "SYNTHETIC_PRIVATE_SQL_PARAMETERS" not in caplog.text
    finally:
        lesson.app.logger.removeHandler(caplog.handler)
        event.remove(engine, "before_cursor_execute", fail_metering)
    assert len(writes) == 1
    _usage_rows(lesson, 0)
    lesson.redis.eval.assert_called_once()
    lesson.provider.assert_called_once()


@pytest.fixture
def multipart_streams(lesson: Lesson, monkeypatch: pytest.MonkeyPatch) -> list:
    streams = []
    request_cls = lesson.app.request_class
    open_stream = request_cls._get_file_stream

    def capture_stream(request: object, *args: object, **kwargs: object) -> object:
        stream = open_stream(request, *args, **kwargs)
        streams.append(stream)
        return stream

    monkeypatch.setattr(request_cls, "_get_file_stream", capture_stream)
    return streams


@pytest.mark.parametrize("terminal", ["success", "adapter_failure", "input_failure"])
def test_multipart_spool_is_closed_and_bodies_stay_private(
    lesson: Lesson,
    terminal: str,
    multipart_streams: list,
    capfd: pytest.CaptureFixture,
) -> None:
    lesson.provider.return_value = TranscriptionResult("SYNTHETIC_PRIVATE_TRANSCRIPT")
    if terminal == "adapter_failure":
        lesson.provider.side_effect = RuntimeError("SYNTHETIC_PRIVATE_TRANSCRIPT")
    data = b"SYNTHETIC_PRIVATE_PCM!" * 28_000
    if terminal == "input_failure":
        data += b"x"
    response = lesson.upload(data)
    assert (response.get_json()["code"] == 0) == (terminal == "success")
    assert response.headers["Cache-Control"] == "no-store"
    assert len(multipart_streams) == 1
    assert multipart_streams[0]._rolled
    assert multipart_streams[0].closed
    output = "".join(capfd.readouterr())
    assert "SYNTHETIC_PRIVATE_PCM" not in output
    assert "SYNTHETIC_PRIVATE_TRANSCRIPT" not in output


@pytest.mark.parametrize("nginx_config", ["nginx.conf", "nginx.dev.conf"])
def test_authenticated_multipart_and_disconnect_through_nginx(
    lesson: Lesson,
    nginx_config: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    multipart_streams: list,
    capfd: pytest.CaptureFixture,
) -> None:
    """Use a disposable gateway with the ordinary authenticated Flask entrypoint."""
    if os.getenv("RUN_DICTATION_GATEWAY_TESTS") != "1":
        pytest.skip(
            "Set RUN_DICTATION_GATEWAY_TESTS=1 to use local Docker and nginx:latest"
        )
    # The test server listens on loopback and only receives the local gateway.
    monkeypatch.setitem(lesson.app.config, "TRUSTED_PROXY_CIDRS", "127.0.0.1/32")
    monkeypatch.setitem(lesson.app.config, "ENV", "production")
    docker = shutil.which("docker") or str(Path.home() / ".docker/bin/docker")
    upstream = make_server("127.0.0.1", 0, lesson.app, threaded=True)
    gateway_name = f"dictation-test-{uuid4().hex[:12]}"
    config = Path(__file__).resolve().parents[5] / "docker" / nginx_config
    forwarded = tmp_path / "nginx.conf"
    forwarded.write_text(
        config.read_text().replace(":5800", f":{upstream.server_port}")
    )
    server = Thread(target=upstream.serve_forever, daemon=True)
    server.start()

    def run_docker(*args: str) -> str:
        return subprocess.run(
            [docker, *args],
            timeout=45,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    entered, release, completed = Event(), Event(), Event()

    def finish_after_client_leaves(*_args: object) -> TranscriptionResult:
        entered.set()
        release.wait(10)
        completed.set()
        return TranscriptionResult(
            "Synthetic late result.", TranscriptionUsage(input_text_tokens=0)
        )

    try:
        run_docker(
            "run",
            "-d",
            "--pull",
            "never",
            "--name",
            gateway_name,
            "-p",
            "127.0.0.1::8080",
            "--add-host",
            "ai-shifu-api:host-gateway",
            "--add-host",
            "ai-shifu-api-dev:host-gateway",
            "--add-host",
            "ai-shifu-web:host-gateway",
            "--add-host",
            "ai-shifu-web-dev:host-gateway",
            "-v",
            f"{forwarded}:/etc/nginx/nginx.conf:ro",
            "nginx:latest",
        )
        address = run_docker("port", gateway_name, "8080/tcp")
        origin = f"http://{address}"
        port = int(address.rsplit(":", 1)[1])
        url = f"{origin}/api/learn/shifu/{lesson.course}/follow-up/{lesson.outline}/transcription"
        headers = {
            "Origin": origin,
            "Token": lesson.token,
            "Forwarded": "host=unrelated.example",
            "X-Forwarded-Host": "unrelated.example",
            "X-Forwarded-Port": "1",
        }
        fields = {
            "anchor_element_bid": lesson.anchor,
            "preview_mode": "true",
            "input_kind": "interaction",
        }
        with httpx.Client(timeout=10) as client:
            for retry in range(20):
                try:
                    client.get(f"{origin}/api/health")
                    break
                except httpx.ConnectError:
                    if retry == 19:
                        raise
                    sleep(0.25)

            for pcm in (PCM * 70, PCM * 480):
                response = client.post(
                    url,
                    headers=headers,
                    data=fields,
                    files={"file": ("clip.pcm", pcm, "audio/pcm")},
                )
                assert response.json().get("data") == {"text": "Editable text."}, (
                    response.text
                )
                assert response.headers["Cache-Control"] == "no-store"

            response = client.post(
                url,
                headers=headers,
                data=fields,
                files={"file": ("clip.pcm", PCM * 490, "audio/pcm")},
            )
            assert response.status_code == 413
            assert response.headers["Cache-Control"] == "no-store"
            assert lesson.provider.call_count == 2
            assert lesson.redis.eval.call_count == 2

            def assert_spools_clean(count: int) -> None:
                assert len(multipart_streams) == count
                assert all(
                    stream._rolled and stream.closed for stream in multipart_streams
                )
                assert (
                    run_docker(
                        "exec",
                        gateway_name,
                        "find",
                        "/var/cache/nginx/client_temp",
                        "-type",
                        "f",
                    )
                    == ""
                )

            assert_spools_clean(2)
            private_pcm = b"SYNTHETIC_PRIVATE_PCM!" * 28_000

            def assert_rejected_upload(pcm: bytes, spool_count: int) -> None:
                response = client.post(
                    url,
                    headers=headers,
                    data=fields,
                    files={"file": ("clip.pcm", pcm, "audio/pcm")},
                )
                assert response.json()["code"] != 0
                assert response.headers["Cache-Control"] == "no-store"
                assert_spools_clean(spool_count)

            assert_rejected_upload(private_pcm + b"x", 3)
            lesson.provider.side_effect = RuntimeError("SYNTHETIC_PRIVATE_TRANSCRIPT")
            assert_rejected_upload(private_pcm, 4)

            from flaskr.api.dictation.openai import bind_openai

            transport_closed = Event()
            dispatched = []

            class StallingBody(httpx.AsyncByteStream):
                async def __aiter__(self) -> AsyncIterator[bytes]:
                    yield b" "
                    await asyncio.sleep(20)

                async def aclose(self) -> None:
                    transport_closed.set()

            async def send(
                _transport: httpx.AsyncHTTPTransport, request: httpx.Request
            ) -> httpx.Response:
                dispatched.append(request.url)
                return httpx.Response(200, stream=StallingBody())

            transcribe = bind_openai(
                {
                    "OPENAI_API_KEY": "synthetic-key",
                    "OPENAI_BASE_URL": "https://speech.invalid/v1",
                }.get,
                "synthetic-model",
            )
            assert transcribe is not None
            monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
            with monkeypatch.context() as deadline:
                deadline.setattr(dictation, "_EXECUTION_SECONDS", 0.4)
                lesson.provider.side_effect = lambda _model, wav, budget: transcribe(
                    wav, budget
                )
                assert_rejected_upload(private_pcm, 5)
            assert lesson.provider.call_count == lesson.redis.eval.call_count == 4
            assert transport_closed.wait(2)
            assert len(dispatched) == 1
            assert sorted(row.extra["outcome"] for row in _usage_rows(lesson, 4)) == [
                "timeout",
                "transcribed",
                "transcribed",
                "unknown",
            ]

            def abort_upload(*, after_dispatch: bool) -> None:
                upload = client.build_request(
                    "POST",
                    url,
                    headers=headers,
                    data=fields,
                    files={"file": ("clip.pcm", PCM * 480, "audio/pcm")},
                )
                body = upload.read()
                lines = [
                    f"POST {upload.url.raw_path.decode()} HTTP/1.1",
                    *(f"{key}: {value}" for key, value in upload.headers.items()),
                    "",
                    "",
                ]
                with socket.create_connection(
                    ("127.0.0.1", port), timeout=5
                ) as connection:
                    connection.sendall("\r\n".join(lines).encode("ascii"))
                    connection.sendall(body if after_dispatch else body[:640_000])
                    if after_dispatch:
                        assert entered.wait(5)

            lesson.provider.side_effect = finish_after_client_leaves
            abort_upload(after_dispatch=False)
            abort_upload(after_dispatch=True)
            release.set()
            assert completed.wait(5)
            assert lesson.provider.call_count == lesson.redis.eval.call_count == 5
            rows = _usage_rows(lesson, 5)
            assert sum(row.extra["outcome"] == "transcribed" for row in rows) == 3
            assert (
                sum(
                    row.extra["reported_usage"].get("input_text_tokens") == 0
                    for row in rows
                )
                == 1
            )
            assert_spools_clean(6)

        output = "".join(capfd.readouterr()) + run_docker("logs", gateway_name)
        assert "SYNTHETIC_PRIVATE_PCM" not in output
        assert "SYNTHETIC_PRIVATE_TRANSCRIPT" not in output
    finally:
        release.set()
        subprocess.run(
            [docker, "rm", "-fv", gateway_name],
            check=False,
            timeout=45,
            capture_output=True,
        )
        upstream.shutdown()
        upstream.server_close()
        server.join(timeout=5)

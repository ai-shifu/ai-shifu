"""Run the same access cases through lesson entry, text Ask and Live Ask."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.learn import live_ask_routes
from flaskr.service.learn.agent import lesson_entry
from flaskr.service.learn.agent.lesson_source import resolve_requested_lesson_source
from flaskr.service.learn.agent.session_store import stage_lesson_attempt_source
from flaskr.service.learn.ask import ask_run
from flaskr.service.learn.learn_funcs import get_outline_item_tree
from flaskr.service.order.consts import (
    LEARN_STATUS_IN_PROGRESS,
    ORDER_STATUS_SUCCESS,
    ORDER_STATUS_TO_BE_PAID,
)
from flaskr.service.order.models import Order
from flaskr.service.shifu.consts import (
    UNIT_TYPE_VALUE_GUEST,
    UNIT_TYPE_VALUE_NORMAL,
    UNIT_TYPE_VALUE_TRIAL,
)
from flaskr.service.shifu.models import (
    AiCourseAuth,
    DraftOutlineItem,
    DraftShifu,
    LogDraftStruct,
    LogPublishedStruct,
    PublishedOutlineItem,
    PublishedShifu,
)
from flaskr.service.shifu.shifu_history_manager import HistoryItem

from tests.common.fixtures.model_factories import make_progress_record

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask import Flask

UNKNOWN_LESSON_TYPE = 499
NOT_FOUND = "server.shifu.lessonNotFoundInCourse"
NOT_PAID = "server.order.courseNotPaid"
NO_PERMISSION = "server.shifu.noPermission"


class _AdmittedError(Exception):
    """The entry point passed its access checks and went on to its own work."""


@dataclass(frozen=True)
class _Course:
    course_bid: str
    chapter_bid: str
    lesson_bid: str
    user_bid: str


def _version(
    course: _Course,
    *,
    preview: bool = False,
    price: int = 0,
    lesson_type: int = UNIT_TYPE_VALUE_NORMAL,
    hidden: str | None = None,
) -> None:
    """Add one version of a course that holds a lesson inside a chapter."""
    course_model, outline_model, struct_model = (
        (DraftShifu, DraftOutlineItem, LogDraftStruct)
        if preview
        else (PublishedShifu, PublishedOutlineItem, LogPublishedStruct)
    )
    with unit_of_work():
        row = course_model(
            shifu_bid=course.course_bid,
            title="Course",
            price=price,
            created_user_bid="teacher",
        )
        chapter = outline_model(
            shifu_bid=course.course_bid,
            outline_item_bid=course.chapter_bid,
            title="Chapter",
            type=lesson_type,
            hidden=int(hidden == "chapter"),
        )
        lesson = outline_model(
            shifu_bid=course.course_bid,
            outline_item_bid=course.lesson_bid,
            parent_bid=course.chapter_bid,
            title="Lesson",
            content="Teach this.",
            type=lesson_type,
            hidden=int(hidden == "lesson"),
        )
        db.session.add_all([row, chapter, lesson])
        db.session.flush()
        structure = HistoryItem(
            bid=course.course_bid,
            id=row.id,
            type="shifu",
            children=[
                HistoryItem(
                    bid=course.chapter_bid,
                    id=chapter.id,
                    type="outline",
                    children=[
                        HistoryItem(
                            bid=course.lesson_bid,
                            id=lesson.id,
                            type="outline",
                            children=[],
                        )
                    ],
                )
            ],
        )
        db.session.add(
            struct_model(
                struct_bid=uuid4().hex,
                shifu_bid=course.course_bid,
                struct=structure.to_json(),
            )
        )


def _order(
    course: _Course, *, status: int = ORDER_STATUS_SUCCESS, deleted: int = 0
) -> None:
    with unit_of_work():
        db.session.add(
            Order(
                order_bid=uuid4().hex,
                shifu_bid=course.course_bid,
                user_bid=course.user_bid,
                status=status,
                deleted=deleted,
            )
        )


def _enter_lesson(app: Flask, course: _Course, preview: bool) -> None:
    next(
        lesson_entry.agent_lesson_events(
            app,
            user_bid=course.user_bid,
            shifu_bid=course.course_bid,
            outline_bid=course.lesson_bid,
            preview_mode=preview,
        )
    )


def _ask_by_text(app: Flask, course: _Course, preview: bool) -> None:
    next(
        ask_run.ask_events(
            app,
            user_bid=course.user_bid,
            shifu_bid=course.course_bid,
            outline_bid=course.lesson_bid,
            user_input={"input": "Explain this"},
            reload_generated_block_bid=None,
            reload_element_bid=None,
            listen=False,
            learning_mode="read",
            preview_mode=preview,
            stop_event=None,
        )
    )


def _ask_by_voice(app: Flask, course: _Course, preview: bool) -> None:
    live_ask_routes._require_course_access(
        app,
        shifu_bid=course.course_bid,
        outline_bid=course.lesson_bid,
        user_bid=course.user_bid,
        preview_mode=preview,
    )
    raise _AdmittedError


@pytest.fixture(params=[_enter_lesson, _ask_by_text, _ask_by_voice])
def enter(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Callable[[Flask, _Course, bool], None]:
    """Stop each entry point at the first step that follows its access checks."""

    def admitted(*_args: object, **_kwargs: object) -> None:
        raise _AdmittedError

    monkeypatch.setattr(lesson_entry, "CourseTrace", admitted)
    monkeypatch.setattr(ask_run, "_resolve_anchor", admitted)
    monkeypatch.setattr(ask_run, "get_langfuse_client", lambda: None)
    monkeypatch.setattr(ask_run, "finalize_langfuse_trace", lambda **_kwargs: None)
    monkeypatch.setattr(
        ask_run,
        "load_user_aggregate",
        lambda user_bid: SimpleNamespace(user_id=user_bid, mobile="", email=""),
    )
    return request.param


@pytest.fixture
def course() -> _Course:
    return _Course(*(uuid4().hex for _ in range(4)))


def _expect(
    enter: Callable[[Flask, _Course, bool], None],
    app: Flask,
    course: _Course,
    refusal: str | None,
    *,
    preview: bool = False,
) -> None:
    if refusal is None:
        with pytest.raises(_AdmittedError):
            enter(app, course, preview)
        return
    with pytest.raises(AppError) as error:
        enter(app, course, preview)
    assert error.value.code == ERROR_CODE[refusal]


@pytest.mark.parametrize(
    ("price", "lesson_type", "order", "refusal"),
    [
        pytest.param(0, UNIT_TYPE_VALUE_NORMAL, None, None, id="free"),
        pytest.param(0, UNKNOWN_LESSON_TYPE, None, None, id="free-unknown-type"),
        pytest.param(9, UNIT_TYPE_VALUE_NORMAL, None, NOT_PAID, id="paid-no-order"),
        pytest.param(9, UNIT_TYPE_VALUE_NORMAL, {}, None, id="paid-bought"),
        pytest.param(
            9,
            UNIT_TYPE_VALUE_NORMAL,
            {"status": ORDER_STATUS_TO_BE_PAID},
            NOT_PAID,
            id="paid-unfinished-order",
        ),
        pytest.param(
            9, UNIT_TYPE_VALUE_NORMAL, {"deleted": 1}, NOT_PAID, id="paid-deleted-order"
        ),
        pytest.param(9, UNIT_TYPE_VALUE_TRIAL, None, None, id="paid-trial"),
        pytest.param(9, UNIT_TYPE_VALUE_GUEST, None, None, id="paid-guest"),
        pytest.param(9, UNKNOWN_LESSON_TYPE, None, NOT_PAID, id="paid-unknown-type"),
    ],
)
def test_every_entry_point_makes_the_same_purchase_decision(
    app: Flask,
    course: _Course,
    enter: Callable[[Flask, _Course, bool], None],
    price: int,
    lesson_type: int,
    order: dict[str, int] | None,
    refusal: str | None,
) -> None:
    with app.app_context():
        _version(course, price=price, lesson_type=lesson_type)
        if order is not None:
            _order(course, **order)
        _expect(enter, app, course, refusal)


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("hidden", ["chapter", "lesson"])
def test_no_entry_point_opens_a_lesson_the_catalog_hides(
    app: Flask,
    course: _Course,
    enter: Callable[[Flask, _Course, bool], None],
    hidden: str,
    preview: bool,
) -> None:
    with app.app_context():
        _version(course, preview=preview, price=9, hidden=hidden)
        _order(course)
        _allow_preview(course)
        _expect(enter, app, course, NOT_FOUND, preview=preview)


def test_no_entry_point_opens_a_lesson_of_another_course(
    app: Flask, course: _Course, enter: Callable[[Flask, _Course, bool], None]
) -> None:
    other = _Course(*(uuid4().hex for _ in range(4)))
    with app.app_context():
        _version(course)
        _version(other)
        mixed = _Course(
            course.course_bid, course.chapter_bid, other.lesson_bid, course.user_bid
        )
        _expect(enter, app, mixed, NOT_FOUND)


def _allow_preview(course: _Course) -> None:
    with unit_of_work():
        db.session.add(
            AiCourseAuth(
                course_id=course.course_bid,
                user_id=course.user_bid,
                auth_type="view",
                status=1,
            )
        )


@pytest.mark.parametrize("allowed", [True, False])
def test_preview_needs_permission_instead_of_a_purchase(
    app: Flask,
    course: _Course,
    enter: Callable[[Flask, _Course, bool], None],
    allowed: bool,
) -> None:
    with app.app_context():
        _version(course, preview=True, price=9)
        if allowed:
            _allow_preview(course)
        _expect(enter, app, course, None if allowed else NO_PERMISSION, preview=True)


def test_a_resumed_attempt_is_checked_against_the_current_course(
    app: Flask, course: _Course, enter: Callable[[Flask, _Course, bool], None]
) -> None:
    """A lesson started as a trial needs a purchase once the course sells it."""
    with app.app_context():
        _version(course, price=9, lesson_type=UNIT_TYPE_VALUE_TRIAL)
        scope = {"shifu_bid": course.course_bid, "outline_bid": course.lesson_bid}
        trial = resolve_requested_lesson_source(**scope, preview_mode=False)
        with unit_of_work():
            db.session.add(
                make_progress_record(
                    progress_record_bid=uuid4().hex,
                    shifu_bid=course.course_bid,
                    outline_item_bid=course.lesson_bid,
                    user_bid=course.user_bid,
                    status=LEARN_STATUS_IN_PROGRESS,
                )
            )
            db.session.flush()
            assert stage_lesson_attempt_source(
                user_bid=course.user_bid, **scope, source=trial.source
            )
        _expect(enter, app, course, None)

        _version(course, price=9)
        _expect(enter, app, course, NOT_PAID)
        _order(course)
        _expect(enter, app, course, None)


def test_a_free_course_still_reports_no_purchase_in_the_catalog(
    app: Flask, course: _Course
) -> None:
    with app.app_context():
        _version(course)
        catalog = get_outline_item_tree(
            app, course.course_bid, course.user_bid, preview_mode=False
        )
        assert catalog.outline_items[0].children[0].is_paid is False


def test_live_refuses_an_unpaid_lesson_with_the_localized_message(
    app: Flask, course: _Course
) -> None:
    with app.app_context():
        _version(course, price=9)
        with pytest.raises(AppError) as error:
            _ask_by_voice(app, course, preview=False)
    assert error.value.message != NOT_PAID

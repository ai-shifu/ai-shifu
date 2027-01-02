"""Decide whether a learner may open the lesson a request names.

Lesson entry, text Ask and Live Ask share this rule, so a learner who can study a lesson gets
the same answer when asking about it. Checks that belong to one feature stay with that feature.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.common.models import raise_error
from flaskr.service.learn.agent.lesson_source import resolve_requested_lesson_source
from flaskr.service.learn.exceptions import PaidError
from flaskr.service.order.consts import ORDER_STATUS_SUCCESS
from flaskr.service.order.models import Order
from flaskr.service.shifu.api import find_node_with_parents
from flaskr.service.shifu.consts import UNIT_TYPE_VALUE_GUEST, UNIT_TYPE_VALUE_TRIAL

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.service.learn.agent.lesson_source import ResolvedLessonSource
    from flaskr.service.shifu.models import (
        DraftOutlineItem,
        DraftShifu,
        PublishedOutlineItem,
        PublishedShifu,
    )

# A type missing here, including an unknown one, needs a purchase in a paid course.
_OPEN_LESSON_TYPES = frozenset({UNIT_TYPE_VALUE_TRIAL, UNIT_TYPE_VALUE_GUEST})


def require_requested_lesson_access(
    app: Flask, *, user_bid: str, shifu_bid: str, outline_bid: str, preview_mode: bool
) -> None:
    """Check the current requested course, whatever version a resumed attempt uses."""
    requested = resolve_requested_lesson_source(
        shifu_bid=shifu_bid, outline_bid=outline_bid, preview_mode=preview_mode
    )
    require_lesson_access(app, requested, user_bid=user_bid)


def require_lesson_access(
    app: Flask, requested: ResolvedLessonSource, *, user_bid: str
) -> None:
    """Refuse a lesson the catalog hides, or one that needs a purchase.

    `requested` must come from `resolve_requested_lesson_source`, which already refuses a
    hidden lesson. Preview permission is checked where the draft is requested.
    """
    _require_visible_chapters(requested)
    if not requested.source.preview_mode:
        require_purchase(
            app, user_bid=user_bid, shifu=requested.course, outline=requested.outline
        )


def require_purchase(
    app: Flask,
    *,
    user_bid: str,
    shifu: DraftShifu | PublishedShifu,
    outline: DraftOutlineItem | PublishedOutlineItem,
) -> None:
    """Refuse a full lesson of a paid course the learner has not bought."""
    if outline.type in _OPEN_LESSON_TYPES or (shifu.price or 0) <= 0:
        return
    if not _has_bought(user_bid=user_bid, shifu_bid=shifu.shifu_bid):
        app.logger.info(
            "refusing an unpaid lesson: user_bid=%s shifu_bid=%s",
            user_bid,
            shifu.shifu_bid,
        )
        raise PaidError


def _require_visible_chapters(requested: ResolvedLessonSource) -> None:
    """Refuse a lesson under a chapter that the catalog leaves out."""
    if requested.structure is None:
        return
    outline = requested.outline
    path = find_node_with_parents(requested.structure, outline.outline_item_bid) or []
    chapters = {node.id: node.bid for node in path[1:-1]}
    if not chapters:
        return
    model = type(outline)
    rows = model.query.with_entities(model.id, model.outline_item_bid).filter(
        model.id.in_(chapters),
        model.shifu_bid == outline.shifu_bid,
        model.deleted == 0,
        model.hidden == 0,
    )
    if dict(rows.all()) != chapters:
        raise_error("server.shifu.lessonNotFoundInCourse")


def _has_bought(*, user_bid: str, shifu_bid: str) -> bool:
    """Whether this learner holds a successful order for this course."""
    return (
        Order.query.filter(
            Order.user_bid == user_bid,
            Order.shifu_bid == shifu_bid,
            Order.status == ORDER_STATUS_SUCCESS,
            Order.deleted == 0,
        ).first()
        is not None
    )

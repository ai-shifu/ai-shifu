"""Apply the CLI flat import contract and its idempotency receipt atomically."""

import hashlib
import json
from typing import Annotated

from flaskr.dao import db, retry_on_deadlock
from flaskr.dao.uow import unit_of_work
from flaskr.service.shifu import shifu_draft_funcs as drafts
from flaskr.service.shifu import shifu_outline_funcs as outlines
from flaskr.service.shifu.models import CourseMcpReceipt
from flaskr.service.shifu.shifu_history_manager import get_shifu_history
from flaskr.service.user.api import lock_user_for_auth
from pydantic import BaseModel, ConfigDict, Field

from .catalog import (
    ID,
    Revision,
    ToolError,
    _patch,
    _save_body,
    app,
    check_revision,
    tool,
    user,
)
from .oauth import site


class FlatCourse(BaseModel):
    """Accept CLI build and platform export shapes; only content fields are imported."""

    model_config = ConfigDict(strict=True)
    title: Annotated[str, Field(min_length=1, max_length=100)]
    description: Annotated[str, Field(max_length=500)] = ""
    course_prompt: str | None = None
    llm_system_prompt: str | None = None


class FlatOutline(BaseModel):
    """One ordered chapter or lesson in the CLI interchange format."""

    model_config = ConfigDict(strict=True)
    title: Annotated[str, Field(min_length=1, max_length=100)]
    outline_item_bid: str | None = None
    parent_bid: str | None = None
    content: str = ""


class CourseFile(BaseModel):
    """Validate the authored course and its complete outline before any write."""

    model_config = ConfigDict(strict=True)
    shifu: FlatCourse
    outline_items: Annotated[list[FlatOutline], Field(max_length=1000)]


def _validate(course: CourseFile) -> None:
    info = course.shifu
    if not info.title.strip() or any(
        not node.title.strip() for node in course.outline_items
    ):
        msg = "empty_title"
        raise ToolError(msg)
    prompt_key = next(
        (
            k
            for k in ("course_prompt", "llm_system_prompt")
            if k in info.model_fields_set
        ),
        None,
    )
    if prompt_key and getattr(info, prompt_key) is None:
        msg = "invalid_course_prompt"
        raise ToolError(msg)
    ids = [n.outline_item_bid for n in course.outline_items if n.outline_item_bid]
    roots = {
        n.outline_item_bid
        for n in course.outline_items
        if not n.parent_bid and n.outline_item_bid
    }
    if (
        any(not item.strip() for item in ids)
        or len(set(ids)) != len(ids)
        or any(n.parent_bid and n.parent_bid not in roots for n in course.outline_items)
    ):
        msg = "invalid_outline_hierarchy"
        raise ToolError(msg)


def _write(course: CourseFile, bid: str) -> None:
    info = course.shifu
    prompt = (
        info.course_prompt
        if "course_prompt" in info.model_fields_set
        else info.llm_system_prompt
    )
    _patch(
        bid,
        {"name": info.title, "description": info.description, "system_prompt": prompt},
        None,
    )
    # The history tree uses the caller's DB session, including default nodes created in this transaction.
    old = get_shifu_history(app(), bid, for_update=True)

    # delete_unit removes a root and its descendants in the caller's transaction.
    for node in old.children or []:
        outlines.delete_unit(app(), user(), bid, node.bid)
    mapped = {}
    for node in sorted(course.outline_items, key=lambda item: bool(item.parent_bid)):
        created = outlines.create_outline(
            app(), user(), bid, mapped.get(node.parent_bid, ""), node.title
        )
        if node.outline_item_bid:
            mapped[node.outline_item_bid] = created.bid
        if node.content:
            _save_body(bid, created.bid, node.content)


@retry_on_deadlock()
def _import(
    course: CourseFile, request_id: str, target: str | None, base_revision: int | None
) -> dict:
    _validate(course)
    origin = site(app())
    key = hashlib.sha256(
        json.dumps([origin, user(), request_id], ensure_ascii=True).encode()
    ).hexdigest()
    fingerprint = hashlib.sha256(
        json.dumps(
            [target, base_revision, course.model_dump(exclude_unset=True)],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    with unit_of_work():
        # Serialize retries before any write, including for previously unseen request keys.
        if not lock_user_for_auth(user()):
            msg = "account_unavailable"
            raise ToolError(msg)
        prior = CourseMcpReceipt.query.filter_by(key=key).with_for_update().first()
        if prior:
            if prior.digest != fingerprint:
                msg = "idempotency_key_conflict"
                raise ToolError(msg)
            bid = prior.shifu_bid
        else:
            if target:
                bid = target
                check_revision(bid, base_revision)
            else:
                bid = drafts.create_shifu_draft(
                    app(), user(), course.shifu.title, course.shifu.description, ""
                ).bid
            _write(course, bid)
            db.session.add(CourseMcpReceipt(key=key, digest=fingerprint, shifu_bid=bid))
    return {
        "shifu_bid": bid,
        "status": "complete",
        "preview_url": origin + "/c/" + bid + "?preview=true",
    }


@tool("courses:write")
def create_course_draft(course: CourseFile, request_id: ID) -> dict:
    """Create one complete unpublished draft from CLI import JSON; reuse request_id when retrying."""
    return _import(course, request_id, None, None)


@tool("courses:write", "edit")
def import_course_content(
    shifu_bid: ID,
    course: CourseFile,
    request_id: ID,
    base_revision: Revision | None = None,
) -> dict:
    """Replace a draft outline and content, with an optional known revision and a retry-safe request id."""
    return _import(course, request_id, shifu_bid, base_revision)

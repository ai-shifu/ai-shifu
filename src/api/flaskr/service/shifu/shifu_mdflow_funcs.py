"""Translate course content to and from MarkdownFlow."""

from datetime import timedelta
from typing import TypedDict

from flask import Flask
from flaskr.dao import db, retry_on_deadlock, uow
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.check_risk.funcs import check_text_with_risk_control
from flaskr.service.common import raise_error
from flaskr.service.profile.profile_manage import (
    add_profile_item_quick_internal,
    get_profile_item_definition_list,
)
from flaskr.service.shifu.dtos import MdflowDTOParseResult
from flaskr.service.shifu.models import DraftOutlineItem
from flaskr.service.shifu.outline_write_lock import lock_shifu_for_outline_write
from flaskr.service.shifu.question_validation import (
    assert_course_question_names_allowed,
    assert_no_new_system_declarations,
)
from flaskr.service.shifu.shifu_history_manager import (
    get_outline_content_with_revision,
    get_shifu_draft_meta,
    get_shifu_draft_revision,
    get_shifu_history,
    iter_outline_item_versions_desc,
    mask_contact_identifier,
    normalize_outline_content,
    outline_content_revisions,
    save_outline_history,
)
from flaskr.service.user.models import UserInfo
from flaskr.util.datetime import now_utc
from markdownflow import MarkdownFlowDocument


def get_shifu_mdflow(app: Flask, shifu_bid: str, outline_bid: str) -> str:
    """Get shifu mdflow."""
    with app.app_context():
        outline_item = (
            DraftOutlineItem.query.filter(
                DraftOutlineItem.shifu_bid == shifu_bid,
                DraftOutlineItem.outline_item_bid == outline_bid,
            )
            .order_by(DraftOutlineItem.id.desc())
            .first()
        )
        if not outline_item:
            raise_error("server.shifu.outlineItemNotFound")
        return outline_item.content


class MdflowDraft(TypedDict):
    """Pair a lesson draft body with its revision."""

    content: str
    revision: int


def get_shifu_mdflow_draft(app: Flask, shifu_bid: str, outline_bid: str) -> MdflowDraft:
    """Get shifu mdflow together with the revision to save it against."""
    draft = get_outline_content_with_revision(app, shifu_bid, outline_bid)
    if draft is None:
        raise_error("server.shifu.outlineItemNotFound")
    content, revision = draft
    return {"content": content, "revision": revision}


class DraftConflictResult(TypedDict):
    """Capture the outcome of draft conflict."""

    conflict: bool
    meta: dict


class DraftSaveResult(TypedDict):
    """Capture the outcome of draft save."""

    conflict: bool
    new_revision: int


DraftSaveResponse = DraftConflictResult | DraftSaveResult

LESSON_HISTORY_MAX_VERSIONS = 500
LESSON_HISTORY_MAX_DAYS = 180


def cleanup_outline_history_versions(
    app: Flask,
    shifu_bid: str,
    outline_bid: str,
    keep_versions: int = LESSON_HISTORY_MAX_VERSIONS,
    keep_days: int = LESSON_HISTORY_MAX_DAYS,
) -> None:
    """Keep outline version history bounded.

    - trim to around `keep_versions` latest non-deleted versions
    - trim to around `keep_days` days of non-deleted versions
    To keep outline-level revision stable for metadata-only updates, this
    cleanup always preserves both the latest version and the current
    content-anchor version. Therefore, actual retained rows can exceed strict
    limits by protected anchor rows.
    """
    latest_version = (
        DraftOutlineItem.query.filter(
            DraftOutlineItem.shifu_bid == shifu_bid,
            DraftOutlineItem.outline_item_bid == outline_bid,
            DraftOutlineItem.deleted == 0,
        )
        .order_by(DraftOutlineItem.id.desc())
        .first()
    )
    if not latest_version:
        return

    latest_id = int(latest_version.id)
    content_revision = outline_content_revisions(get_shifu_history(app, shifu_bid)).get(
        outline_bid
    )
    if content_revision is None:
        # Legacy structures have no recorded anchor. Keep the prior recovery
        # strategy until an authoring write establishes one.
        latest_content = normalize_outline_content(latest_version.content)
        content_revision = latest_id
        for version in iter_outline_item_versions_desc(shifu_bid, outline_bid):
            if version.id == latest_version.id:
                continue
            if normalize_outline_content(version.content) != latest_content:
                break
            content_revision = int(version.id)
    # Once recorded, the revision is authoritative. A deleted intermediate
    # version must not turn A -> B -> A into the earlier A's revision.
    protected_ids = {latest_id, content_revision}

    cutoff_time = now_utc() - timedelta(days=max(1, keep_days))
    to_mark_deleted_ids: set[int] = set()

    # Trim by age.
    expired_query = DraftOutlineItem.query.filter(
        DraftOutlineItem.shifu_bid == shifu_bid,
        DraftOutlineItem.outline_item_bid == outline_bid,
        DraftOutlineItem.deleted == 0,
        DraftOutlineItem.updated_at < cutoff_time,
    )
    if protected_ids:
        expired_query = expired_query.filter(~DraftOutlineItem.id.in_(protected_ids))
    expired_ids = expired_query.with_entities(DraftOutlineItem.id).all()
    to_mark_deleted_ids.update(int(item.id) for item in expired_ids)

    # Trim by max count.
    overflow_query = DraftOutlineItem.query.filter(
        DraftOutlineItem.shifu_bid == shifu_bid,
        DraftOutlineItem.outline_item_bid == outline_bid,
        DraftOutlineItem.deleted == 0,
    )
    if protected_ids:
        overflow_query = overflow_query.filter(~DraftOutlineItem.id.in_(protected_ids))
    overflow_ids = (
        overflow_query.order_by(DraftOutlineItem.id.desc())
        .offset(max(1, keep_versions) - 1)
        .with_entities(DraftOutlineItem.id)
        .all()
    )
    to_mark_deleted_ids.update(int(item.id) for item in overflow_ids)

    if not to_mark_deleted_ids:
        return

    DraftOutlineItem.query.filter(DraftOutlineItem.id.in_(to_mark_deleted_ids)).update(
        {
            DraftOutlineItem.deleted: 1,
        },
        synchronize_session=False,
    )


def save_shifu_mdflow(
    app: Flask,
    user_id: str,
    shifu_bid: str,
    outline_bid: str,
    content: str,
    base_revision: int | None = None,
    *,
    _restored_version: DraftOutlineItem | None = None,
    strict_revision: bool = False,
    _prechecked_content: str | None = None,
) -> DraftSaveResponse:
    """Save shifu mdflow."""
    content = content or ""
    with app_context_scope(app):
        lock_latest = isinstance(base_revision, int) and base_revision >= 0

        def _current_conflict(*, locked: bool = False) -> DraftConflictResult | None:
            latest_meta = (
                get_shifu_draft_meta(app, shifu_bid, outline_bid, for_update=True)
                if strict_revision and locked
                else get_shifu_draft_meta(app, shifu_bid, outline_bid)
            )
            if int(latest_meta.get("deleted", 0) or 0) == 1:
                return {"conflict": True, "meta": latest_meta}
            if lock_latest:
                latest_revision = int(latest_meta.get("revision", 0) or 0)
                updated_user_bid = (latest_meta.get("updated_user") or {}).get(
                    "user_bid"
                ) or ""
                if strict_revision:
                    if latest_revision != base_revision:
                        return {"conflict": True, "meta": latest_meta}
                elif latest_revision > base_revision and (
                    not updated_user_bid or updated_user_bid != user_id
                ):
                    return {"conflict": True, "meta": latest_meta}
            return None

        preflight_outline = (
            DraftOutlineItem.query.filter(
                DraftOutlineItem.shifu_bid == shifu_bid,
                DraftOutlineItem.outline_item_bid == outline_bid,
            )
            .order_by(DraftOutlineItem.id.desc())
            .first()
        )
        if not preflight_outline:
            raise_error("server.shifu.outlineItemNotFound")
        conflict = _current_conflict()
        if conflict:
            return conflict

        markdown_flow = MarkdownFlowDocument(content)
        assert_course_question_names_allowed(markdown_flow)
        assert_no_new_system_declarations(
            content, (_restored_version or preflight_outline).content or ""
        )

        # Risk control writes and commits its own audit row, so it must run before
        # the outline write lock is acquired. The locked transaction below always
        # re-reads the latest outline version after this possible commit.
        if _prechecked_content is not None:
            if _prechecked_content != content:
                raise_error("server.common.operationFailed")
        elif normalize_outline_content(
            preflight_outline.content
        ) != normalize_outline_content(content):
            check_text_with_risk_control(
                app, preflight_outline.outline_item_bid, user_id, content
            )

        @retry_on_deadlock()
        def _save_txn() -> DraftSaveResponse:
            # The closure owns the outermost unit of work, so a deadlock retry
            # re-runs the whole locked transaction from scratch.
            with unit_of_work():
                return _save_locked()

        def _save() -> DraftSaveResponse:
            if uow.in_unit_of_work():
                # A caller already owns the transaction: retrying here would
                # roll back its staged writes and re-run only this save, so
                # run once and let a deadlock propagate to that owner.
                return _save_locked()
            return _save_txn()

        def _save_locked() -> DraftSaveResponse:
            lock_shifu_for_outline_write(shifu_bid)
            conflict = _current_conflict(locked=True)
            if conflict:
                return conflict

            outline_item: DraftOutlineItem = (
                DraftOutlineItem.query.filter(
                    DraftOutlineItem.shifu_bid == shifu_bid,
                    DraftOutlineItem.outline_item_bid == outline_bid,
                )
                .order_by(DraftOutlineItem.id.desc())
                .with_for_update()
                .first()
            )
            if not outline_item:
                raise_error("server.shifu.outlineItemNotFound")
            if outline_item.deleted == 1:
                return {
                    "conflict": True,
                    "meta": get_shifu_draft_meta(app, shifu_bid, outline_bid),
                }

            new_revision = None
            if normalize_outline_content(
                outline_item.content
            ) != normalize_outline_content(content):
                # Recheck against the committed revision after taking the write lock.
                assert_no_new_system_declarations(
                    content, (_restored_version or outline_item).content or ""
                )
                new_outline: DraftOutlineItem = outline_item.clone()
                new_outline.content = content
                new_outline.updated_user_bid = user_id
                new_outline.updated_at = now_utc()
                db.session.add(new_outline)
                db.session.flush()
                blocks = markdown_flow.get_all_blocks()
                variable_definitions = get_profile_item_definition_list(app, shifu_bid)

                variables = markdown_flow.extract_variables()
                for variable in variables:
                    # Legacy system markers never declare course-owned questions.
                    if variable.startswith("sys_"):
                        continue
                    exist_variable = next(
                        (v for v in variable_definitions if v.profile_key == variable),
                        None,
                    )
                    if not exist_variable:
                        # Use the *_internal variant so this shared helper does
                        # not commit mid-transaction; the outer save owns the
                        # commit, keeping the write atomic and retry-safe.
                        add_profile_item_quick_internal(
                            app, shifu_bid, variable, user_id
                        )
                save_outline_history(
                    app,
                    user_id,
                    shifu_bid,
                    outline_bid,
                    new_outline.id,
                    len(blocks),
                    content_revision=int(new_outline.id),
                )
                cleanup_outline_history_versions(
                    app,
                    shifu_bid,
                    outline_bid,
                )
                new_revision = int(new_outline.id)
            return {
                "conflict": False,
                "new_revision": new_revision
                if new_revision is not None
                else get_shifu_draft_revision(app, shifu_bid, outline_bid),
            }

        return _save()


def parse_shifu_mdflow(
    app: Flask, shifu_bid: str, outline_bid: str, data: str | None = None
) -> MdflowDTOParseResult:
    """Parse shifu mdflow."""
    with app.app_context():
        outline_item = (
            DraftOutlineItem.query.filter(
                DraftOutlineItem.shifu_bid == shifu_bid,
                DraftOutlineItem.outline_item_bid == outline_bid,
            )
            .order_by(DraftOutlineItem.id.desc())
            .first()
        )
        if not outline_item:
            raise_error("server.shifu.outlineItemNotFound")
        mdflow = outline_item.content
        if data:
            mdflow = data
        markdown_flow = MarkdownFlowDocument(mdflow)
        assert_course_question_names_allowed(markdown_flow)
        if data:
            assert_no_new_system_declarations(data, outline_item.content or "")
        blocks = markdown_flow.get_all_blocks()

        raw_variables = markdown_flow.extract_variables() or []
        profile_definitions = get_profile_item_definition_list(
            app, outline_item.shifu_bid
        )
        definition_keys = [
            item.profile_key for item in profile_definitions if item.profile_key
        ]

        dedup_vars: list[str] = []
        seen = set()
        for key in raw_variables + definition_keys:
            if not key or key in seen:
                continue
            dedup_vars.append(key)
            seen.add(key)

        return MdflowDTOParseResult(variables=dedup_vars, blocks_count=len(blocks))


def get_shifu_mdflow_history(
    app: Flask,
    shifu_bid: str,
    outline_bid: str,
    limit: int = 100,
) -> dict:
    """Get lesson content history for a specific outline.

    Only keep versions where markdown content actually changed.
    """
    with app.app_context():
        safe_limit = max(1, min(limit, 200))
        changed_versions: list[DraftOutlineItem] = []
        segment_content: str | None = None
        segment_oldest: DraftOutlineItem | None = None

        for version in iter_outline_item_versions_desc(shifu_bid, outline_bid):
            current_content = version.content or ""
            if segment_content is None:
                segment_content = current_content
                segment_oldest = version
                continue
            if current_content == segment_content:
                segment_oldest = version
                continue

            if segment_oldest is not None:
                changed_versions.append(segment_oldest)
                if len(changed_versions) >= safe_limit:
                    break
            segment_content = current_content
            segment_oldest = version

        if segment_oldest is not None and len(changed_versions) < safe_limit:
            changed_versions.append(segment_oldest)

        if not changed_versions:
            return {"items": []}

        user_bids = {
            item.updated_user_bid for item in changed_versions if item.updated_user_bid
        }
        user_map = {}
        if user_bids:
            users = UserInfo.query.filter(
                UserInfo.user_bid.in_(user_bids),
                UserInfo.deleted == 0,
            ).all()
            user_map = {user.user_bid: user for user in users}

        items = []
        for item in changed_versions:
            user = user_map.get(item.updated_user_bid)
            masked_identifier = (
                mask_contact_identifier(user.user_identify)
                if user and user.user_identify
                else ""
            )
            user_name = (
                (user.nickname if user and user.nickname else "")
                or masked_identifier
                or item.updated_user_bid
            )
            items.append(
                {
                    "version_id": int(item.id),
                    "updated_at": item.updated_at,
                    "updated_user_bid": item.updated_user_bid,
                    "updated_user_name": user_name,
                }
            )

        return {"items": items}


def get_shifu_mdflow_history_version_detail(
    app: Flask,
    shifu_bid: str,
    outline_bid: str,
    version_id: int,
) -> dict:
    """Get lesson content detail for a specific history version."""
    with app.app_context():
        version = DraftOutlineItem.query.filter(
            DraftOutlineItem.id == version_id,
            DraftOutlineItem.shifu_bid == shifu_bid,
            DraftOutlineItem.outline_item_bid == outline_bid,
            DraftOutlineItem.deleted == 0,
        ).first()
        if not version:
            raise_error("server.shifu.outlineItemNotFound")

        user_name = version.updated_user_bid
        if version.updated_user_bid:
            user = (
                UserInfo.query.filter(
                    UserInfo.user_bid == version.updated_user_bid,
                    UserInfo.deleted == 0,
                )
                .order_by(UserInfo.id.desc())
                .first()
            )
            if user:
                masked_identifier = (
                    mask_contact_identifier(user.user_identify)
                    if user.user_identify
                    else ""
                )
                user_name = (
                    (user.nickname or "")
                    or masked_identifier
                    or version.updated_user_bid
                )

        return {
            "version_id": int(version.id),
            "content": version.content or "",
            "updated_at": version.updated_at,
            "updated_user_bid": version.updated_user_bid,
            "updated_user_name": user_name or "",
        }


def restore_shifu_mdflow_history_version(
    app: Flask,
    user_id: str,
    shifu_bid: str,
    outline_bid: str,
    version_id: int,
    base_revision: int | None = None,
) -> dict:
    """Restore lesson content to the selected historical version."""
    with app.app_context():
        target_version = (
            DraftOutlineItem.query.filter(
                DraftOutlineItem.id == version_id,
                DraftOutlineItem.shifu_bid == shifu_bid,
                DraftOutlineItem.outline_item_bid == outline_bid,
                DraftOutlineItem.deleted == 0,
            )
            .order_by(DraftOutlineItem.id.desc())
            .first()
        )
        if not target_version:
            raise_error("server.shifu.outlineItemNotFound")

        latest_outline = (
            DraftOutlineItem.query.filter(
                DraftOutlineItem.shifu_bid == shifu_bid,
                DraftOutlineItem.outline_item_bid == outline_bid,
            )
            .order_by(DraftOutlineItem.id.desc())
            .first()
        )
        if not latest_outline:
            raise_error("server.shifu.outlineItemNotFound")
        if int(latest_outline.deleted or 0) == 1:
            return {
                "lesson_deleted": True,
                "restored": False,
                "new_revision": get_shifu_draft_revision(app, shifu_bid, outline_bid),
            }

        target_content = target_version.content or ""
        current_content = latest_outline.content or ""
        if normalize_outline_content(target_content) == normalize_outline_content(
            current_content
        ):
            return {
                "restored": False,
                "new_revision": get_shifu_draft_revision(app, shifu_bid, outline_bid),
            }

        effective_base_revision = (
            base_revision
            if isinstance(base_revision, int) and base_revision >= 0
            else get_shifu_draft_revision(app, shifu_bid, outline_bid)
        )
        result = save_shifu_mdflow(
            app,
            user_id,
            shifu_bid,
            outline_bid,
            target_content,
            base_revision=effective_base_revision,
            _restored_version=target_version,
        )
        if result.get("conflict"):
            return {"conflict": True, "meta": result.get("meta")}
        return {
            "restored": True,
            "new_revision": result.get("new_revision"),
        }

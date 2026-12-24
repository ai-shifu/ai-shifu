"""Enforce course authoring and administration permissions."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from flaskr.dao import db
from flaskr.service.shifu.models import AiCourseAuth, DraftShifu, PublishedShifu

if TYPE_CHECKING:
    from flask import Flask

DEFAULT_SHIFU_PERMISSIONS = {"view", "edit", "publish"}


def _normalize_auth_types(raw_value: object) -> set[str]:
    """Normalize raw auth_type value to a set of trimmed strings."""
    if raw_value is None:
        return set()
    if isinstance(raw_value, (set, list, tuple)):
        return {str(item) for item in raw_value if str(item).strip()}
    if isinstance(raw_value, str):
        trimmed = raw_value.strip()
        if not trimmed:
            return set()
        try:
            parsed = json.loads(trimmed)
        except json.JSONDecodeError:
            return {trimmed}
        if isinstance(parsed, (list, tuple, set)):
            return {str(item) for item in parsed if str(item).strip()}
        if isinstance(parsed, str):
            return {parsed} if parsed.strip() else set()
        return set()
    return set()


def _auth_types_to_permissions(auth_types: set[str]) -> set[str]:
    """Map stored auth_type values (strings or numeric codes) to normalized permissions.

    Codes: 1=view, 2=edit, 4=publish.
    """
    perms: set[str] = set()
    for item in auth_types:
        lowered = item.lower()
        if lowered in {"view", "read", "readonly"} or lowered == "1":
            perms.add("view")
        if lowered in {"edit", "write"} or lowered == "2":
            perms.update({"view", "edit"})
        if lowered in {"publish", "4"}:
            perms.add("publish")
    return perms


def has_active_shifu_collaboration(user_bid: str, shifu_bid: str) -> bool:
    """Check a single live staff grant, including legacy permission codes."""
    if not user_bid or not shifu_bid:
        return False
    auth = AiCourseAuth.query.filter_by(
        course_id=shifu_bid, user_id=user_bid, status=1
    ).first()
    return auth is not None and bool(
        _auth_types_to_permissions(_normalize_auth_types(auth.auth_type))
    )


def get_user_shifu_permissions(app: Flask, user_id: str) -> dict[str, set[str]]:
    """Load all shifu permission sets for a user (owner + shared)."""
    with app.app_context():
        permission_map: dict[str, set[str]] = {}

        created_shifus = (
            db.session.query(DraftShifu.shifu_bid)
            .filter(
                DraftShifu.created_user_bid == user_id,
                DraftShifu.deleted == 0,
            )
            .distinct()
            .all()
        )
        for (shifu_bid,) in created_shifus:
            if shifu_bid:
                permission_map[shifu_bid] = set(DEFAULT_SHIFU_PERMISSIONS)

        published_shifus = (
            db.session.query(PublishedShifu.shifu_bid)
            .filter(
                PublishedShifu.created_user_bid == user_id,
                PublishedShifu.deleted == 0,
            )
            .distinct()
            .all()
        )
        for (shifu_bid,) in published_shifus:
            if shifu_bid:
                permission_map[shifu_bid] = set(DEFAULT_SHIFU_PERMISSIONS)

        shared_auths = AiCourseAuth.query.filter(
            AiCourseAuth.user_id == user_id,
            AiCourseAuth.status == 1,
        ).all()
        for auth in shared_auths:
            shifu_bid = auth.course_id
            if not shifu_bid or shifu_bid in permission_map:
                continue
            auth_types = _normalize_auth_types(auth.auth_type)
            permission_map.setdefault(shifu_bid, set()).update(
                _auth_types_to_permissions(auth_types) or auth_types
            )

        return permission_map

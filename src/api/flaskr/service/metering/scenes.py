"""Read historical usage in the current reporting vocabulary without rewriting it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import case

from .consts import (
    BILL_USAGE_SCENE_GATEWAY,
    BILL_USAGE_SCENE_LEARN,
    BILL_USAGE_SCENE_LEGACY_DEBUG,
    BILL_USAGE_SCENE_PROFILE,
    BILL_USAGE_SCENE_PUBLISH,
    BILL_USAGE_SCENE_SYSTEM,
    BILL_USAGE_SCENE_TRYOUT,
    normalize_usage_scene,
)

if TYPE_CHECKING:
    from sqlalchemy.sql.elements import ColumnElement

    from .models import BillUsageRecord

# These are historical producer identifiers, never a source of prices or payers.
_DEBUG_OPERATIONS = {
    "shifu_summary": BILL_USAGE_SCENE_PUBLISH,
    "profile_onboarding_assistant_compiler": BILL_USAGE_SCENE_SYSTEM,
    "profile_onboarding_assistant_localizer": BILL_USAGE_SCENE_SYSTEM,
    "questionnaire": BILL_USAGE_SCENE_PROFILE,
    "profile.model": BILL_USAGE_SCENE_PROFILE,
}
_LEARN_OPERATIONS = {
    "learner_profile_optimize": BILL_USAGE_SCENE_PROFILE,
    "agent_model_probe": BILL_USAGE_SCENE_SYSTEM,
}
_EVALUATION_PREFIX = "agent_memory_quality_"


def reporting_scene(usage: BillUsageRecord) -> int:
    """Recover known producers on old rows and retain ambiguous coarse labels."""
    raw = int(usage.usage_scene or 0)
    extra = usage.extra if isinstance(usage.extra, dict) else {}
    name = str(extra.get("generation_name") or "")
    if raw in (0, BILL_USAGE_SCENE_LEGACY_DEBUG):
        return _DEBUG_OPERATIONS.get(name, BILL_USAGE_SCENE_TRYOUT)
    if raw in (2, BILL_USAGE_SCENE_LEARN):
        if extra.get("billing_source") == "model_gateway":
            return BILL_USAGE_SCENE_GATEWAY
        if name.startswith(_EVALUATION_PREFIX):
            return BILL_USAGE_SCENE_SYSTEM
        return _LEARN_OPERATIONS.get(name, BILL_USAGE_SCENE_LEARN)
    return normalize_usage_scene(raw, default=raw)


def reporting_scene_expr(usage: type[BillUsageRecord]) -> ColumnElement[int]:
    """Match reporting_scene in SQL before filtering, grouping and pagination."""
    raw = usage.usage_scene
    name = usage.extra["generation_name"].as_string()
    source = usage.extra["billing_source"].as_string()
    return case(
        (
            raw.in_((0, BILL_USAGE_SCENE_LEGACY_DEBUG)),
            case(_DEBUG_OPERATIONS, value=name, else_=BILL_USAGE_SCENE_TRYOUT),
        ),
        (
            raw.in_((2, BILL_USAGE_SCENE_LEARN)),
            case(
                (source == "model_gateway", BILL_USAGE_SCENE_GATEWAY),
                (
                    name.startswith(_EVALUATION_PREFIX, autoescape=True),
                    BILL_USAGE_SCENE_SYSTEM,
                ),
                else_=case(_LEARN_OPERATIONS, value=name, else_=BILL_USAGE_SCENE_LEARN),
            ),
        ),
        (raw == 1, normalize_usage_scene(1)),
        else_=raw,
    )

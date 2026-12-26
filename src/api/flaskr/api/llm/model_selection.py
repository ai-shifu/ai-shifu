"""Resolve stable course model numbers without rewriting saved selections."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.common.config import get_config
from flaskr.common.numbered_models import (
    DEFAULT_MODEL_INDEX,
    MODEL_INDEXES,
    NumberedSelection,
    NumberedSlot,
    read_numbered_slots,
    select_numbered_slot,
)
from flaskr.service.common.models import ERROR_CODE, AppError, raise_error

if TYPE_CHECKING:
    from flask import Flask


def _slot_config(key: str) -> str:
    # Numbered slots are environment settings; absent optional slots must not
    # trigger database or cache lookups.
    return str(get_config(key, "") or "").strip()


def get_default_llm_model(app: Flask | None = None) -> str:
    """Read model 1's physical ID for default LLM calls.

    Use a supplied app's snapshot when available, otherwise process config.
    """
    key = f"LLM_MODEL_{DEFAULT_MODEL_INDEX}_ID"
    if app is None:
        return _slot_config(key)
    return str(app.config.get(key, "") or "").strip()


def get_configured_model_slots() -> list[NumberedSlot]:
    """Read bound slots, using their model IDs when display names are absent."""
    return read_numbered_slots("LLM_MODEL", _slot_config)


def course_model_selection(model: object) -> NumberedSelection:
    """Describe the effective course selection without resolving its provider."""
    configured = {slot["index"] for slot in get_configured_model_slots()}
    return select_numbered_slot(model, configured)


def normalize_course_model(model: object, field: str = "model") -> str:
    """Normalize an explicitly saved text choice without changing stored reads."""
    _ = field
    return str(course_model_selection(model)["index"])


def selection_model(
    record: object, *, ask: bool | None = None, follow_up: bool = False
) -> str:
    """Read the original saved selection without contacting a provider."""
    if ask is None:
        ask = follow_up
    field = "ask_llm" if ask else "llm"
    return str(getattr(record, field, "") or "")


def selection_metadata(
    record: object, *, ask: bool | None = None, follow_up: bool = False
) -> dict:
    """Carry original selection and revision identity through usage recording."""
    from flaskr.service.learn.live_ask_config import is_live_ask_model

    if ask is None:
        ask = follow_up
    field = "ask_llm" if ask else "llm"
    model = selection_model(record, ask=ask)
    values = {
        "model_selection_scope": "course",
        "model_selection_original": model,
        "model_selection_field": field,
        "model_selection_table": getattr(record, "__tablename__", ""),
        "model_selection_record_id": getattr(record, "id", None),
    }
    if ask and is_live_ask_model(model):
        values["model_selection_scope"] = "live"
        return values
    selection = course_model_selection(model)
    values.update(
        model_index=selection["index"],
        model_selection_fallback=selection["fallback"],
        model_selection_fallback_reason=selection["fallback_reason"],
    )
    return values


def resolve_model_slot(index: object) -> str:
    """Resolve one bound numbered slot, rejecting unusable text routes."""
    from flaskr.api.llm import (
        get_litellm_params_and_model,
        get_model_generation_methods,
    )
    from flaskr.service.learn.live_ask_config import is_live_ask_model

    slot = next(
        (slot for slot in get_configured_model_slots() if slot["index"] == index),
        None,
    )
    if slot is None:
        raise_error("server.llm.modelSelectionNotConfigured")
    model = slot["model"]
    capabilities = get_model_generation_methods(model)
    if (
        model in MODEL_INDEXES
        or is_live_ask_model(model)
        or (capabilities and "generateContent" not in capabilities)
    ):
        raise_error("server.llm.modelUnavailable")
    try:
        params, invoke_model, provider = get_litellm_params_and_model(model)
    except AppError as exc:
        if exc.code != ERROR_CODE["server.llm.specifiedLlmNotConfigured"]:
            raise
        # Provider diagnostics can contain physical identities; keep them internal.
        raise_error("server.llm.modelUnavailable")
    # ``gemini/<live model>`` names a Live-only model even without metadata.
    if not params or (provider == "gemini" and is_live_ask_model(invoke_model)):
        raise_error("server.llm.modelUnavailable")
    return model


def resolve_course_selection(
    model: object, metadata: dict | None = None
) -> tuple[str, dict]:
    """Snapshot a course call after applying the default-number compatibility rule."""
    values = dict(metadata or {})
    if (
        values.get("model_selection_scope") == "course"
        and values.get("model_index") in MODEL_INDEXES
        and values.get("resolved_model")
        and model == values["resolved_model"]
    ):
        return str(model), values
    selection = course_model_selection(model)
    values.update(
        model_selection_scope="course",
        model_selection_original=model,
        model_index=selection["index"],
        model_selection_fallback=selection["fallback"],
        model_selection_fallback_reason=selection["fallback_reason"],
    )
    resolved = resolve_model_slot(selection["index"])
    values["resolved_model"] = resolved
    return resolved, values


def resolve_selection(model: str, metadata: dict | None = None) -> tuple[str, dict]:
    """Resolve scoped course selections while preserving generic physical IDs."""
    values = dict(metadata or {})
    if values.get("model_selection_scope") == "course":
        return resolve_course_selection(model, values)
    selected = str(model or "").strip()
    if not selected:
        raise_error("server.llm.modelSelectionNotConfigured")
    values["resolved_model"] = selected
    return selected, values

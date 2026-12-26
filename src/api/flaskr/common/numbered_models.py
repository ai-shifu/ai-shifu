"""Shared rules for capability-specific numbered model catalogs."""

from collections.abc import Callable, Collection
from typing import Literal, TypedDict

MODEL_INDEXES = tuple(str(index) for index in range(1, 10))
DEFAULT_MODEL_INDEX = MODEL_INDEXES[0]
ConfigReader = Callable[[str], object]
FallbackReason = Literal["unconfigured_index", "missing_selection", "invalid_selection"]


class NumberedSlot(TypedDict):
    """A configured numbered slot before provider readiness checks."""

    index: str
    display_name: str
    model: str


class NumberedSelection(TypedDict):
    """Effective slot and the reason for using the default."""

    index: str
    fallback: bool
    fallback_reason: FallbackReason | None


def read_numbered_slots(prefix: str, read: ConfigReader) -> list[NumberedSlot]:
    """Read ordered bindings with an ID, using the ID when the label is blank."""
    slots = []
    for index in MODEL_INDEXES:
        name = str(read(f"{prefix}_{index}_NAME") or "").strip()
        model = str(read(f"{prefix}_{index}_ID") or "").strip()
        if model:
            slots.append(
                NumberedSlot(index=index, display_name=name or model, model=model)
            )
    return slots


def select_numbered_slot(
    model: object, configured: Collection[str]
) -> NumberedSelection:
    """Select against configured slots independently of provider readiness."""
    selected = model.strip() if isinstance(model, str) else ""
    if selected in configured:
        return {"index": selected, "fallback": False, "fallback_reason": None}
    reason: FallbackReason
    if selected in MODEL_INDEXES:
        reason = "unconfigured_index"
    elif model is None or (isinstance(model, str) and not selected):
        reason = "missing_selection"
    else:
        reason = "invalid_selection"
    return {"index": DEFAULT_MODEL_INDEX, "fallback": True, "fallback_reason": reason}

"""Expose stable cross-service usage metering operations."""

from __future__ import annotations

from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_LEGACY_DEBUG,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_TYPE_LLM,
)
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.metering.recorder import (
    UsageContext,
    record_llm_usage,
    record_transcription_usage,
    record_tts_usage,
)
from flaskr.service.metering.scenes import reporting_scene, reporting_scene_expr

__all__ = [
    "BillUsageRecord",
    "UsageContext",
    "has_account_payer",
    "record_llm_usage",
    "record_transcription_usage",
    "record_tts_usage",
    "reporting_scene",
    "reporting_scene_expr",
]


def has_account_payer(usage: object) -> bool:
    """Read the server-owned account binding on a standalone metering record."""

    def field(name: str) -> object:
        return (
            usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        )

    extra = field("extra")
    gateway = (
        isinstance(extra, dict)
        and extra.get("billing_source") == "model_gateway"
        and str(field("usage_type")) == str(BILL_USAGE_TYPE_LLM)
    )
    if isinstance(extra, dict) and "billing_payer" in extra:
        return gateway and extra["billing_payer"] == "account"

    # Pre-split records lack an explicit account binding. Decode only the two
    # old storage formats so pending debits and historical reports keep their
    # payer. The legacy 1201 code can no longer be written by the recorder.
    # The old resolver treated a missing or numeric zero value as unbound.
    old_code = str(field("usage_scene") or "").strip()
    if old_code in ("0", str(BILL_USAGE_SCENE_LEGACY_DEBUG)):
        return True
    return gateway and old_code in ("2", str(BILL_USAGE_SCENE_PROD))

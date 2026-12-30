"""Read-only price coverage check for the shared catalog rollout."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
)
from flaskr.service.metering.models import BillUsageRecord

from .charges import build_usage_metric_charges
from .consts import CREDIT_USAGE_RATE_STATUS_ACTIVE
from .models import CreditUsageRate

if TYPE_CHECKING:
    from datetime import datetime


def find_shared_rate_gaps(*, at: datetime) -> list[dict[str, str | int]]:
    """Flag positive legacy rates that would lose coverage at the given time."""
    rates = CreditUsageRate.query.filter(
        CreditUsageRate.deleted == 0,
        CreditUsageRate.status == CREDIT_USAGE_RATE_STATUS_ACTIVE,
        CreditUsageRate.usage_type.in_((BILL_USAGE_TYPE_LLM, BILL_USAGE_TYPE_TTS)),
        CreditUsageRate.usage_scene.in_(
            (BILL_USAGE_SCENE_DEBUG, BILL_USAGE_SCENE_PREVIEW)
        ),
        CreditUsageRate.credits_per_unit > 0,
        CreditUsageRate.effective_from <= at,
        (CreditUsageRate.effective_to.is_(None)) | (CreditUsageRate.effective_to > at),
    )
    keys = {
        (r.usage_type, r.provider, r.model, r.usage_scene, r.billing_metric)
        for r in rates
    }
    gaps = []
    quotes = {}
    for kind, provider, model, scene, metric in sorted(keys):
        identity = (kind, provider, model)
        if identity not in quotes:
            # Probe all three token metrics or the single selected speech metric.
            usage = BillUsageRecord(
                usage_type=kind,
                provider=provider,
                model=model,
                usage_scene=BILL_USAGE_SCENE_PROD,
                input=2,
                input_cache=1,
                output=1,
            )
            quotes[identity] = build_usage_metric_charges(usage, settlement_at=at)
        # Speech can switch between requests and characters. Check the unit
        # price since an individual token can legitimately round to zero.
        price = next(
            (
                charge.credits_per_unit
                for charge in quotes[identity]
                if kind == BILL_USAGE_TYPE_TTS or charge.billing_metric == metric
            ),
            None,
        )
        if price is None or price == 0:
            gaps.append(
                {
                    "usage_scene": scene,
                    "usage_type": kind,
                    "provider": provider,
                    "model": model,
                    "billing_metric": metric,
                    "reason": "missing" if price is None else "zero",
                }
            )
    return gaps

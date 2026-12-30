"""Read-only checks for gaps in the shared catalog before rollout."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from flaskr.service.metering.consts import BILL_USAGE_TYPE_LLM, BILL_USAGE_TYPE_TTS
from flaskr.service.metering.models import BillUsageRecord

from .charges import build_usage_metric_charges, usage_metric_amounts
from .consts import CREDIT_USAGE_RATE_STATUS_ACTIVE
from .models import CreditUsageRate
from .rate_references import resolve_llm_rate_identity

if TYPE_CHECKING:
    from datetime import datetime


def _model_id(kind: int, provider: str, model: str) -> str:
    """Probe the routed LLM id when a local name also names another provider's model."""
    if (
        kind == BILL_USAGE_TYPE_LLM
        and provider != "*"
        and model != "*"
        and not model.startswith(f"{provider}/")
    ):
        qualified = f"{provider}/{model}"
        resolved, candidates = resolve_llm_rate_identity(qualified)
        if resolved and model in candidates:
            return qualified
    return model


def _configured_probes(models: set[str]) -> set[tuple[int, str, str, str]]:
    """Quote the original slot ID while reporting the matching catalog name."""
    from flaskr.api.llm.model_selection import get_configured_model_slots

    probes = set()
    for slot in get_configured_model_slots():
        routed = slot["model"]
        provider, candidates = resolve_llm_rate_identity(routed)
        # A slot can disappear from the eligible list even with an empty catalog.
        probes.update(
            (BILL_USAGE_TYPE_LLM, provider, name, routed)
            for name in models.intersection(candidates) or {routed}
        )
    return probes


def find_rate_gaps(*, at: datetime) -> list[dict[str, str | int]]:
    """Check declared prices and configured LLM slots without creating usage."""
    # Inventory only. A catalog can contain paid models hidden by the gateway
    # when a required price is missing. Never pass a stored price to settlement.
    kinds = (BILL_USAGE_TYPE_LLM, BILL_USAGE_TYPE_TTS)
    rows = CreditUsageRate.query.with_entities(
        CreditUsageRate.usage_type,
        CreditUsageRate.provider,
        CreditUsageRate.model,
        CreditUsageRate.billing_metric,
        CreditUsageRate.credits_per_unit,
    ).filter(
        CreditUsageRate.deleted == 0,
        CreditUsageRate.status == CREDIT_USAGE_RATE_STATUS_ACTIVE,
        CreditUsageRate.usage_type.in_(kinds),
        CreditUsageRate.effective_from <= at,
        (CreditUsageRate.effective_to.is_(None)) | (CreditUsageRate.effective_to > at),
    )
    paid: dict[tuple[int, str, str], set[int]] = defaultdict(set)
    declared: dict[tuple[int, str, str], set[int]] = defaultdict(set)
    for kind, provider, model, metric, price in rows:
        key = (kind, provider, model)
        declared[key].add(metric)
        if price > 0:
            paid[key].add(metric)

    # Test the intersection too: a free provider/* may mask a paid */model.
    catalog = set(declared)
    for kind in kinds:
        providers = {p for k, p, m in catalog if k == kind and m == "*" and p != "*"}
        models = {m for k, p, m in catalog if k == kind and p == "*" and m != "*"}
        catalog.update((kind, p, m) for p in providers for m in models)
    # Configured aliases can have either an exact or a wildcard provider.
    # Keep the slot ID so it is resolved exactly as it is during settlement.
    configured = _configured_probes(
        {m for k, _, m in catalog if k == BILL_USAGE_TYPE_LLM}
    )
    configured_ids = {(k, p, m) for k, p, m, routed in configured if m == routed}
    probes = configured | {(*key, _model_id(*key)) for key in catalog - configured_ids}
    gaps = []
    for kind, provider, model, routed in sorted(probes):
        paid_metrics = set()
        for p in {provider, "*"}:
            for m in {model, "*"}:
                paid_metrics.update(paid.get((kind, p, m), ()))
        usage = BillUsageRecord(
            usage_type=kind,
            provider=provider,
            model=routed,
            input=2,
            input_cache=1 if kind == BILL_USAGE_TYPE_LLM else 0,
            output=1,
        )
        # Free prices count for gateway eligibility. Only known paid metrics
        # must stay positive, including those covered by a wildcard.
        required = paid_metrics.union(declared.get((kind, provider, model), ()))
        if (kind, provider, model, routed) in configured:
            required.update(usage_metric_amounts(usage))
        if not required:
            continue
        charges = build_usage_metric_charges(usage, settlement_at=at)
        prices = {c.billing_metric: c.credits_per_unit for c in charges}
        for metric in sorted(required):
            # A paid speech request may legitimately switch to character billing.
            price = (
                next(iter(prices.values()), None)
                if kind == BILL_USAGE_TYPE_TTS
                else prices.get(metric)
            )
            if price is None or (metric in paid_metrics and price <= 0):
                gaps.append(
                    {
                        "usage_type": kind,
                        "provider": provider,
                        "model": model,
                        "billing_metric": metric,
                        "reason": "missing" if price is None else "zero",
                    }
                )
    return gaps

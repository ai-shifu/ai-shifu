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
from .rate_references import resolve_llm_rate_identity

if TYPE_CHECKING:
    from datetime import datetime
    from decimal import Decimal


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
    if not models:
        return set()
    from flaskr.api.llm.model_selection import get_configured_model_slots

    probes = set()
    for slot in get_configured_model_slots():
        routed = slot["model"]
        provider, candidates = resolve_llm_rate_identity(routed)
        if provider:
            probes.update(
                (BILL_USAGE_TYPE_LLM, provider, name, routed)
                for name in models.intersection(candidates)
            )
    return probes


def _quote(
    kind: int, provider: str, model: str, scene: int, at: datetime
) -> dict[int, Decimal]:
    # A transient quote selects shared pricing. A non-null id and no marker
    # simulate a persisted pre-rollout record. Neither probe enters a session.
    probe = BillUsageRecord(
        id=None if scene == BILL_USAGE_SCENE_PROD else 0,
        usage_type=kind,
        provider=provider,
        model=model,
        usage_scene=scene,
        input=2,
        input_cache=1,
        output=1,
    )
    return {
        charge.billing_metric: charge.credits_per_unit
        for charge in build_usage_metric_charges(probe, settlement_at=at)
    }


def find_shared_rate_gaps(*, at: datetime) -> list[dict[str, str | int]]:
    """Flag positive legacy rates that would lose coverage at the given time."""
    legacy = (BILL_USAGE_SCENE_DEBUG, BILL_USAGE_SCENE_PREVIEW)
    kinds = (BILL_USAGE_TYPE_LLM, BILL_USAGE_TYPE_TTS)
    identities = (
        CreditUsageRate.query.with_entities(
            CreditUsageRate.usage_type, CreditUsageRate.provider, CreditUsageRate.model
        )
        .filter(
            CreditUsageRate.deleted == 0,
            CreditUsageRate.status == CREDIT_USAGE_RATE_STATUS_ACTIVE,
            CreditUsageRate.usage_type.in_(kinds),
            CreditUsageRate.usage_scene.in_((*legacy, BILL_USAGE_SCENE_PROD)),
            CreditUsageRate.effective_from <= at,
            (CreditUsageRate.effective_to.is_(None))
            | (CreditUsageRate.effective_to > at),
        )
        .distinct()
    )
    # Include production-only overrides and intersections across scenes.
    # For example, voice/* can mask */special only at voice/special.
    catalog = {(kind, provider, model) for kind, provider, model in identities}
    probes: set[tuple[int, str, str, str]] = set()
    for kind in kinds:
        providers = {p for k, p, m in catalog if k == kind and m == "*" and p != "*"}
        models = {m for k, p, m in catalog if k == kind and p == "*" and m != "*"}
        catalog.update((kind, p, m) for p in providers for m in models)
        if kind == BILL_USAGE_TYPE_LLM:
            probes.update(_configured_probes(models))

    # Only catalog names need qualification. Routing an alias like qwen/qwen-max
    # a second time as dashscope/qwen/qwen-max would quote a different model.
    configured_ids = {(k, p, m) for k, p, m, routed in probes if m == routed}
    probes.update((*key, _model_id(*key)) for key in catalog - configured_ids)

    gaps = []
    for kind, provider, model, routed in sorted(probes):
        prod = _quote(kind, provider, routed, BILL_USAGE_SCENE_PROD, at)
        for scene in legacy:
            previous = _quote(kind, provider, routed, scene, at)
            for metric, old_price in previous.items():
                if old_price <= 0:
                    continue
                # Speech can switch between requests and characters. Compare unit
                # prices since an individual token can legitimately round to zero.
                price = (
                    next(iter(prod.values()), None)
                    if kind == BILL_USAGE_TYPE_TTS
                    else prod.get(metric)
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

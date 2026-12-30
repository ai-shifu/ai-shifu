"""Shared usage charge calculation helpers for billing settlement/reporting."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
    USAGE_RATE_SCENE_KEY,
)
from flaskr.service.metering.models import BillUsageRecord
from flaskr.util.datetime import NAIVE_DATETIME_MIN, now_utc

from .consts import (
    BILLING_METRIC_LABELS,
    BILLING_METRIC_LLM_CACHE_TOKENS,
    BILLING_METRIC_LLM_INPUT_TOKENS,
    BILLING_METRIC_LLM_OUTPUT_TOKENS,
    BILLING_METRIC_TTS_INPUT_CHARS,
    BILLING_METRIC_TTS_OUTPUT_CHARS,
    BILLING_METRIC_TTS_REQUEST_COUNT,
    CREDIT_ROUNDING_MODE_CEIL,
    CREDIT_ROUNDING_MODE_FLOOR,
    CREDIT_ROUNDING_MODE_ROUND,
    CREDIT_USAGE_RATE_STATUS_ACTIVE,
    RENAMED_LLM_BILLING_PROVIDERS,
    TTS_REQUEST_SEED_BID,
)
from .models import CreditUsageRate
from .primitives import (
    credit_decimal_to_number,
    decimal_to_number,
    quantize_credit_amount,
    to_decimal,
)
from .rate_references import legacy_llm_rate_aliases, resolve_llm_rate_identity

if TYPE_CHECKING:
    from datetime import datetime

_ZERO = Decimal(0)


_ROUNDING_LABELS = {
    CREDIT_ROUNDING_MODE_CEIL: "ceil",
    CREDIT_ROUNDING_MODE_FLOOR: "floor",
    CREDIT_ROUNDING_MODE_ROUND: "round",
}
_USAGE_TYPE_RATE_METRICS = {
    BILL_USAGE_TYPE_LLM: (
        BILLING_METRIC_LLM_INPUT_TOKENS,
        BILLING_METRIC_LLM_CACHE_TOKENS,
        BILLING_METRIC_LLM_OUTPUT_TOKENS,
    ),
    BILL_USAGE_TYPE_TTS: (
        BILLING_METRIC_TTS_REQUEST_COUNT,
        BILLING_METRIC_TTS_OUTPUT_CHARS,
        BILLING_METRIC_TTS_INPUT_CHARS,
    ),
}


@dataclass(slots=True, frozen=True)
class UsageMetricCharge:
    """Describe credits charged for one usage metric."""

    billing_metric: int
    metric_label: str
    raw_amount: int
    unit_size: int
    credits_per_unit: Decimal
    rounding_mode: int
    rounded_units: Decimal
    consumed_credits: Decimal

    def __getitem__(self, key: str) -> object:
        """Return an attribute value by key."""
        return getattr(self, key)


@dataclass(slots=True, frozen=True)
class UsageMetricBreakdownItem:
    """Represent one breakdown item for usage metric."""

    billing_metric: str
    billing_metric_code: int
    raw_amount: int
    unit_size: int
    rounded_units: Decimal
    credits_per_unit: Decimal
    rounding_mode: str
    consumed_credits: Decimal

    def to_metadata_json(self) -> dict[str, object]:
        """Serialize this value as JSON-compatible metadata."""
        return {
            "billing_metric": self.billing_metric,
            "billing_metric_code": int(self.billing_metric_code),
            "raw_amount": int(self.raw_amount),
            "unit_size": int(self.unit_size),
            "rounded_units": decimal_to_number(self.rounded_units),
            "credits_per_unit": credit_decimal_to_number(self.credits_per_unit),
            "rounding_mode": self.rounding_mode,
            "consumed_credits": credit_decimal_to_number(self.consumed_credits),
        }


@dataclass(slots=True, frozen=True)
class UsageBucketMetricBreakdownItem:
    """Represent one breakdown item for usage bucket metric."""

    billing_metric: str
    billing_metric_code: int
    consumed_credits: Decimal

    def to_metadata_json(self) -> dict[str, object]:
        """Serialize this value as JSON-compatible metadata."""
        return {
            "billing_metric": self.billing_metric,
            "billing_metric_code": int(self.billing_metric_code),
            "consumed_credits": credit_decimal_to_number(self.consumed_credits),
        }


@dataclass(slots=True, frozen=True)
class UsageBucketBreakdownItem:
    """Represent one breakdown item for usage bucket."""

    wallet_bucket_bid: str
    bucket_category: str
    source_type: str
    source_bid: str
    consumed_credits: Decimal
    effective_from: str | None = None
    effective_to: str | None = None
    metric_breakdown: list[UsageBucketMetricBreakdownItem] = field(default_factory=list)

    def to_metadata_json(self) -> dict[str, object]:
        """Serialize this value as JSON-compatible metadata."""
        return {
            "wallet_bucket_bid": self.wallet_bucket_bid,
            "bucket_category": self.bucket_category,
            "source_type": self.source_type,
            "source_bid": self.source_bid,
            "consumed_credits": credit_decimal_to_number(self.consumed_credits),
            "effective_from": self.effective_from,
            "effective_to": self.effective_to,
            "metric_breakdown": [
                item.to_metadata_json() for item in self.metric_breakdown
            ],
        }


@dataclass(slots=True, frozen=True)
class UsageEntryMetadata:
    """Carry metadata for usage entry."""

    usage_bid: str
    usage_record_id: int
    usage_scene: int
    usage_type: int
    provider: str
    model: str
    metric_breakdown: list[UsageMetricBreakdownItem]
    bucket_breakdown: list[UsageBucketBreakdownItem] = field(default_factory=list)

    def to_metadata_json(self) -> dict[str, object]:
        """Serialize this value as JSON-compatible metadata."""
        return {
            "usage_bid": self.usage_bid,
            "usage_record_id": self.usage_record_id,
            "usage_scene": self.usage_scene,
            "usage_type": self.usage_type,
            "provider": self.provider,
            "model": self.model,
            "metric_breakdown": [
                item.to_metadata_json() for item in self.metric_breakdown
            ],
            "bucket_breakdown": [
                item.to_metadata_json() for item in self.bucket_breakdown
            ],
        }


def has_complete_llm_rates(model: str) -> bool:
    """Check gateway model eligibility using the existing production rate rules."""
    usage = BillUsageRecord(
        usage_type=BILL_USAGE_TYPE_LLM,
        usage_scene=BILL_USAGE_SCENE_PROD,
        provider="",
        model=model,
        input=2,
        input_cache=1,
        output=1,
        total=3,
    )
    metrics = {
        int(charge.billing_metric)
        for charge in build_usage_metric_charges(usage, settlement_at=now_utc())
    }
    return {
        BILLING_METRIC_LLM_INPUT_TOKENS,
        BILLING_METRIC_LLM_CACHE_TOKENS,
        BILLING_METRIC_LLM_OUTPUT_TOKENS,
    }.issubset(metrics)


def build_usage_metric_charges(
    usage: BillUsageRecord,
    *,
    settlement_at: datetime,
) -> list[UsageMetricCharge]:
    """Build usage metric charges."""
    usage_type = int(usage.usage_type or 0)
    if usage_type == BILL_USAGE_TYPE_LLM:
        uncached_input = max(
            int(usage.input or 0) - int(usage.input_cache or 0),
            0,
        )
        return [
            charge
            for charge in (
                build_metric_charge(
                    usage,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    raw_amount=uncached_input,
                    settlement_at=settlement_at,
                ),
                build_metric_charge(
                    usage,
                    billing_metric=BILLING_METRIC_LLM_CACHE_TOKENS,
                    raw_amount=int(usage.input_cache or 0),
                    settlement_at=settlement_at,
                ),
                build_metric_charge(
                    usage,
                    billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
                    raw_amount=int(usage.output or 0),
                    settlement_at=settlement_at,
                ),
            )
            if charge is not None
        ]

    if usage_type == BILL_USAGE_TYPE_TTS:
        charges: list[UsageMetricCharge] = []
        placeholder = None
        for billing_metric, raw_amount in (
            (BILLING_METRIC_TTS_REQUEST_COUNT, 1),
            (BILLING_METRIC_TTS_OUTPUT_CHARS, int(usage.output or 0)),
            (BILLING_METRIC_TTS_INPUT_CHARS, int(usage.input or 0)),
        ):
            if (
                billing_metric == BILLING_METRIC_TTS_REQUEST_COUNT
                and _uses_shared_rates(usage)
            ):
                rate = load_usage_rate(
                    usage=usage,
                    billing_metric=billing_metric,
                    settlement_at=settlement_at,
                )
                if rate is None:
                    continue
                request = _charge_for_rate(rate, billing_metric, raw_amount)
                if (
                    rate.rate_bid == TTS_REQUEST_SEED_BID
                    and rate.provider == rate.model == "*"
                    and request.credits_per_unit == _ZERO
                ):
                    placeholder = request
                    continue
                return [request]

            # Historical usage follows the original metric selection, including
            # its first-match rule. The common builder skips empty amounts.
            charge = build_metric_charge(
                usage,
                billing_metric=billing_metric,
                raw_amount=raw_amount,
                settlement_at=settlement_at,
            )
            if charge is None:
                continue
            charges.append(charge)
            if to_decimal(charge.consumed_credits) > _ZERO:
                break
        if not charges and placeholder is not None:
            return [placeholder]
        return charges[:1]

    return []


def _uses_shared_rates(usage: BillUsageRecord) -> bool:
    """Quotes and newly recorded usage use the shared catalog."""
    if usage.id is None:
        return True
    extra = usage.extra
    return (
        isinstance(extra, dict)
        and extra.get(USAGE_RATE_SCENE_KEY) == BILL_USAGE_SCENE_PROD
    )


def _rate_scene(usage: BillUsageRecord) -> int:
    if _uses_shared_rates(usage):
        return BILL_USAGE_SCENE_PROD
    return int(usage.usage_scene or 0)


def _load_usage_rate_cached(
    *,
    usage: BillUsageRecord,
    billing_metric: int,
    settlement_at: datetime,
    rate_cache: dict[tuple[int, str, str, int, int, datetime], CreditUsageRate | None]
    | None = None,
) -> CreditUsageRate | None:
    if rate_cache is None:
        return load_usage_rate(
            usage=usage,
            billing_metric=billing_metric,
            settlement_at=settlement_at,
        )
    key = (
        int(usage.usage_type or 0),
        str(usage.provider or "").strip(),
        str(usage.model or "").strip(),
        _rate_scene(usage),
        int(billing_metric),
        settlement_at,
    )
    if key not in rate_cache:
        rate_cache[key] = load_usage_rate(
            usage=usage,
            billing_metric=billing_metric,
            settlement_at=settlement_at,
        )
    return rate_cache[key]


def build_metric_charge(
    usage: BillUsageRecord,
    *,
    billing_metric: int,
    raw_amount: int,
    settlement_at: datetime,
    rate_cache: dict[tuple[int, str, str, int, int, datetime], CreditUsageRate | None]
    | None = None,
) -> UsageMetricCharge | None:
    """Build metric charge."""
    if raw_amount <= 0:
        return None
    rate = _load_usage_rate_cached(
        usage=usage,
        billing_metric=billing_metric,
        settlement_at=settlement_at,
        rate_cache=rate_cache,
    )
    if rate is None:
        return None

    return _charge_for_rate(rate, billing_metric, raw_amount)


def _charge_for_rate(
    rate: CreditUsageRate, billing_metric: int, raw_amount: int
) -> UsageMetricCharge:
    rounded_units = round_usage_units(
        raw_amount=raw_amount,
        unit_size=int(rate.unit_size or 1),
        rounding_mode=int(rate.rounding_mode or CREDIT_ROUNDING_MODE_CEIL),
    )
    consumed_credits = quantize_credit_amount(
        rounded_units * to_decimal(rate.credits_per_unit)
    )
    return UsageMetricCharge(
        billing_metric=int(rate.billing_metric or billing_metric),
        metric_label=BILLING_METRIC_LABELS.get(billing_metric, str(billing_metric)),
        raw_amount=raw_amount,
        unit_size=int(rate.unit_size or 1),
        credits_per_unit=to_decimal(rate.credits_per_unit),
        rounding_mode=int(rate.rounding_mode or CREDIT_ROUNDING_MODE_CEIL),
        rounded_units=rounded_units,
        consumed_credits=consumed_credits,
    )


def load_usage_rate(
    *,
    usage: BillUsageRecord,
    billing_metric: int,
    settlement_at: datetime,
) -> CreditUsageRate | None:
    """Load usage rate."""
    provider = str(usage.provider or "").strip()
    model = str(usage.model or "").strip()
    model_candidates = [model] if model else [""]
    # A record written before a provider rename stores the old name. Its
    # renamed provider, or the provider its model id resolves to today, is the
    # fallback identity and wins over a leftover row under the old name.
    fallback_provider = ""
    if int(usage.usage_type or 0) == BILL_USAGE_TYPE_LLM:
        fallback_provider = RENAMED_LLM_BILLING_PROVIDERS.get(provider, "")
    if int(usage.usage_type or 0) == BILL_USAGE_TYPE_LLM and model:
        resolved_provider, resolved_models = resolve_llm_rate_identity(model)
        if not provider and resolved_provider:
            provider = resolved_provider
        elif (
            resolved_provider
            and resolved_provider != provider
            and not fallback_provider
        ):
            fallback_provider = resolved_provider
        model_candidates = []
        for candidate in [*resolved_models, model]:
            normalized = str(candidate or "").strip()
            if normalized and normalized not in model_candidates:
                model_candidates.append(normalized)
        if not model_candidates:
            model_candidates = [model]
    # Rate rows not yet migrated to LiteLLM names still bill this usage, so
    # this release settles correctly before and after the migration.
    legacy_providers: set[str] = set()
    if int(usage.usage_type or 0) == BILL_USAGE_TYPE_LLM:
        legacy_providers, legacy_models = legacy_llm_rate_aliases(
            {provider, fallback_provider}, model_candidates
        )
        model_candidates.extend(legacy_models)
    usage_scene = _rate_scene(usage)
    rows = (
        CreditUsageRate.query.filter(
            CreditUsageRate.deleted == 0,
            CreditUsageRate.status == CREDIT_USAGE_RATE_STATUS_ACTIVE,
        )
        .filter(CreditUsageRate.usage_type == int(usage.usage_type or 0))
        .filter(CreditUsageRate.usage_scene == usage_scene)
        .filter(CreditUsageRate.billing_metric == billing_metric)
        .order_by(CreditUsageRate.effective_from.desc(), CreditUsageRate.id.desc())
        .all()
    )
    candidates = [
        row
        for row in rows
        if row.effective_from <= settlement_at
        and (row.effective_to is None or row.effective_to > settlement_at)
        and row.provider
        in ({provider, fallback_provider, "*"} | legacy_providers) - {""}
        and row.model in set(model_candidates).union({"*"})
    ]
    if not candidates:
        return None
    model_priority = {
        candidate: len(model_candidates) - index
        for index, candidate in enumerate(model_candidates)
    }
    candidates.sort(
        key=lambda row: (
            bool(fallback_provider) and row.provider == fallback_provider,
            row.provider == provider,
            # Rank an unmigrated row as its renamed row would rank, above "*".
            row.provider in legacy_providers,
            row.model in set(model_candidates),
            model_priority.get(row.model, 0),
            row.effective_from or NAIVE_DATETIME_MIN,
            int(row.id or 0),
        ),
        reverse=True,
    )
    return candidates[0]


def _rate_unit_cost(rate: CreditUsageRate | None) -> Decimal:
    if rate is None:
        return _ZERO
    unit_size = max(int(rate.unit_size or 1), 1)
    return to_decimal(rate.credits_per_unit) / Decimal(str(unit_size))


def _format_multiplier(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.01"))
    if rounded == rounded.to_integral_value():
        # Whole numbers must not lose trailing zeros: stripping "30" to "3".
        text = str(int(rounded))
    else:
        text = format(rounded.normalize(), "f").rstrip("0").rstrip(".")
    return f"{text or '0'}x"


def resolve_credit_multiplier_label(
    *,
    usage_type: int,
    provider: str,
    model: str,
    usage_scene: int = BILL_USAGE_SCENE_PROD,
    settlement_at: datetime | None = None,
    billing_metrics: tuple[int, ...] | None = None,
    rate_cache: dict[tuple[int, str, str, int, int, datetime], CreditUsageRate | None]
    | None = None,
) -> str | None:
    """Resolve credit multiplier label."""
    metrics = billing_metrics or _USAGE_TYPE_RATE_METRICS.get(int(usage_type or 0), ())
    if not metrics:
        return None

    at = settlement_at or now_utc()
    usage = BillUsageRecord(
        usage_type=int(usage_type),
        provider=str(provider or "").strip(),
        model=str(model or "").strip(),
        usage_scene=int(usage_scene or BILL_USAGE_SCENE_PROD),
    )
    baseline_usage = BillUsageRecord(
        usage_type=int(usage_type),
        provider="",
        model="",
        usage_scene=int(usage_scene or BILL_USAGE_SCENE_PROD),
    )
    ratios: list[Decimal] = []

    for metric in metrics:
        baseline_rate = _load_usage_rate_cached(
            usage=baseline_usage,
            billing_metric=metric,
            settlement_at=at,
            rate_cache=rate_cache,
        )
        baseline_cost = _rate_unit_cost(baseline_rate)
        if baseline_cost <= _ZERO:
            continue

        rate = _load_usage_rate_cached(
            usage=usage,
            billing_metric=metric,
            settlement_at=at,
            rate_cache=rate_cache,
        )
        actual_cost = _rate_unit_cost(rate or baseline_rate)
        if actual_cost <= _ZERO:
            continue
        ratios.append(actual_cost / baseline_cost)

    if not ratios:
        return None

    low = min(ratios)
    high = max(ratios)
    if (high - low).copy_abs() < Decimal("0.005"):
        return _format_multiplier(high)
    return f"{_format_multiplier(low)}-{_format_multiplier(high)}"


def round_usage_units(
    *,
    raw_amount: int,
    unit_size: int,
    rounding_mode: int,
) -> Decimal:
    """Round usage units."""
    normalized_unit_size = max(int(unit_size or 1), 1)
    quotient = Decimal(str(raw_amount)) / Decimal(str(normalized_unit_size))
    if rounding_mode == CREDIT_ROUNDING_MODE_FLOOR:
        return quotient.to_integral_value(rounding=ROUND_FLOOR)
    if rounding_mode == CREDIT_ROUNDING_MODE_ROUND:
        return quotient.to_integral_value(rounding=ROUND_HALF_UP)
    return quotient.to_integral_value(rounding=ROUND_CEILING)


def build_usage_entry_metadata(
    *,
    usage: BillUsageRecord,
    charges: list[UsageMetricCharge],
    bucket_breakdown: list[UsageBucketBreakdownItem] | None = None,
) -> UsageEntryMetadata:
    """Build usage entry metadata."""
    return UsageEntryMetadata(
        usage_bid=usage.usage_bid,
        usage_record_id=int(usage.id or 0),
        usage_scene=int(usage.usage_scene or 0),
        usage_type=int(usage.usage_type or 0),
        provider=str(usage.provider or ""),
        model=str(usage.model or ""),
        metric_breakdown=[
            UsageMetricBreakdownItem(
                billing_metric=charge.metric_label,
                billing_metric_code=int(charge.billing_metric),
                raw_amount=int(charge.raw_amount),
                unit_size=int(charge.unit_size),
                rounded_units=charge.rounded_units,
                credits_per_unit=charge.credits_per_unit,
                rounding_mode=_ROUNDING_LABELS.get(
                    int(charge.rounding_mode or CREDIT_ROUNDING_MODE_CEIL),
                    "ceil",
                ),
                consumed_credits=charge.consumed_credits,
            )
            for charge in charges
        ],
        bucket_breakdown=list(bucket_breakdown or []),
    )

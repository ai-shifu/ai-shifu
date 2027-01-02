"""Shared low-level billing primitives for scalar, JSON, and datetime coercion."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from flaskr.common.config import get_config as get_common_config
from flaskr.service.common.models import raise_param_error
from flaskr.service.metering.consts import (
    stored_usage_scene_name,
    usage_scene_name,
)
from flaskr.util.datetime import to_naive_utc, to_utc_iso

from .consts import BILL_CONFIG_KEY_ENABLED
from .value_objects import JsonObjectMap

# The ledger unit is fixed: wallets, buckets and ledger entries hold amounts in
# whole units of 0.01 credit. Usage rates keep their own, finer scale.
CREDIT_LEDGER_SCALE = 2
CREDIT_LEDGER_UNIT = Decimal(1).scaleb(-CREDIT_LEDGER_SCALE)
# Exclusive bound: the credit columns are DECIMAL(20, 10), ten integer digits.
CREDIT_AMOUNT_LIMIT = Decimal(10) ** 10
DEFAULT_BILL_ENABLED = False


def normalize_bid(value: object) -> str:
    """Normalize BID."""
    return str(value or "").strip()


def to_decimal(value: object) -> Decimal:
    """Convert a value to the billing Decimal representation."""
    if isinstance(value, Decimal):
        return value
    if value in (None, ""):
        return Decimal(0)
    return Decimal(str(value))


def safe_int(value: object) -> int | None:
    """Convert a value to an integer, returning None when invalid."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def is_billing_enabled(*, default: bool = DEFAULT_BILL_ENABLED) -> bool:
    """Return whether billing enabled."""
    raw_value = get_common_config(BILL_CONFIG_KEY_ENABLED, default)
    return coerce_bool(raw_value, default=default)


def quantize_credit_amount(value: object) -> Decimal:
    """Round a credit amount half up to the ledger unit."""
    return to_decimal(value).quantize(CREDIT_LEDGER_UNIT, rounding=ROUND_HALF_UP)


def parse_credit_amount(
    value: object,
    *,
    field: str,
    signed: bool = False,
) -> Decimal:
    """Validate a credit amount entered by a person and return it in ledger units.

    The amount must be finite, non-zero, a whole number of ledger units and
    small enough for the credit columns. Nothing is rounded: an amount that
    does not meet the rules is a parameter error on ``field``. Negative
    amounts are accepted only when ``signed`` is true.
    """
    if value is None or isinstance(value, bool):
        raise_param_error(field)
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except InvalidOperation:
        raise_param_error(field)
    if not amount.is_finite() or amount == 0:
        raise_param_error(field)
    if amount < 0 and not signed:
        raise_param_error(field)
    # Compared, not computed: arithmetic on a huge exponent overflows the
    # decimal context, and quantizing is only safe once the amount fits.
    if not -CREDIT_AMOUNT_LIMIT < amount < CREDIT_AMOUNT_LIMIT:
        raise_param_error(field)
    normalized = quantize_credit_amount(amount)
    if normalized != amount:
        raise_param_error(field)
    return normalized


def credit_decimal_to_number(value: object) -> int | float:
    """Convert a credit Decimal to an API-safe number."""
    normalized = quantize_credit_amount(value)
    if normalized == normalized.to_integral():
        return int(normalized)
    return float(normalized)


def decimal_to_number(value: object) -> int | float:
    """Convert a numeric value to an API-safe integer or float."""
    if value is None:
        return 0
    if isinstance(value, Decimal):
        if value == value.to_integral():
            return int(value)
        return float(value)
    if isinstance(value, (int, float)):
        return value
    try:
        normalized = Decimal(str(value))
    except Exception:
        return 0
    if normalized == normalized.to_integral():
        return int(normalized)
    return float(normalized)


def coerce_bool(value: object, *, default: bool = False) -> bool:
    """Coerce bool."""
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = str(value or "").strip().lower()
    return normalized in {"1", "true", "yes", "on"}


def parse_bool_param(value: object, field_name: str) -> bool:
    """Read a request value as a boolean, or reject the field it came in."""
    if isinstance(value, bool):
        return value
    normalized = str(value or "").strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise_param_error(field_name)
    return None


def safe_to_positive_int(value: object, *, default: int) -> int:
    """Return a positive integer or the supplied default."""
    candidate = safe_int(value)
    if candidate is None or candidate <= 0:
        return default
    return candidate


def coerce_datetime(value: object) -> datetime | None:
    """Coerce datetime."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return to_naive_utc(value)
    if isinstance(value, (int, float)):
        if value <= 0:
            return None
        return to_naive_utc(datetime.fromtimestamp(value, UTC))
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        epoch_seconds = int(text)
        if epoch_seconds <= 0:
            return None
        return to_naive_utc(datetime.fromtimestamp(epoch_seconds, UTC))
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return to_naive_utc(parsed)


def normalize_mysql_datetime(value: datetime) -> datetime:
    """Normalize to MySQL DATETIME(0)'s default fractional-second rounding."""
    if value.microsecond >= 500_000:
        value = value + timedelta(seconds=1)
    return value.replace(microsecond=0)


def parse_json_object(value: object) -> dict[str, object]:
    """Parse a JSON object, returning an empty dict when missing or invalid."""
    try:
        payload = json.loads(str(value or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def normalize_json_value(value: object) -> object:
    """Normalize JSON value."""
    if isinstance(value, Decimal):
        return decimal_to_number(value)
    if isinstance(value, datetime):
        return to_utc_iso(value)
    if isinstance(value, list):
        return [normalize_json_value(item) for item in value]
    if isinstance(value, JsonObjectMap):
        payload = JsonObjectMap(
            values={str(key): normalize_json_value(item) for key, item in value.items()}
        )
        usage_scene = payload.get("usage_scene")
        if isinstance(usage_scene, (int, str)):
            payload["usage_scene"] = usage_scene_name(usage_scene) or str(usage_scene)
        return payload
    if isinstance(value, dict):
        payload = JsonObjectMap(
            values={str(key): normalize_json_value(item) for key, item in value.items()}
        )
        usage_scene = payload.get("usage_scene")
        if isinstance(usage_scene, (int, str)):
            payload["usage_scene"] = usage_scene_name(usage_scene) or str(usage_scene)
        return payload
    return value


def normalize_ledger_metadata(value: object) -> dict[str, object]:
    """Decode a stored snapshot once, before live reporting metadata is applied."""
    metadata = normalize_json_object(value).to_metadata_json()
    if isinstance(value, dict) and "usage_scene" in value:
        scene = stored_usage_scene_name(value["usage_scene"])
        if scene:
            metadata["usage_scene"] = scene
    return metadata


def normalize_json_object(value: object) -> JsonObjectMap:
    """Normalize JSON object."""
    normalized = normalize_json_value(value)
    if isinstance(normalized, JsonObjectMap):
        return normalized
    return JsonObjectMap()

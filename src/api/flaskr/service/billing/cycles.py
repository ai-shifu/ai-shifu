"""Billing cycle arithmetic: where a cycle ends for a product and a start time.

Provider-managed cycles (Stripe) use calendar months and years. Self-managed
cycles (manual payment and platform-issued plans) end at the last second of a
day in the self-managed billing time zone.
"""

from __future__ import annotations

import calendar
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from flaskr.util.datetime import to_naive_utc

from .consts import (
    BILLING_INTERVAL_DAY,
    BILLING_INTERVAL_MONTH,
    BILLING_INTERVAL_YEAR,
)

if TYPE_CHECKING:
    from .models import BillingProduct

_SELF_MANAGED_CYCLE_TIMEZONE = ZoneInfo("Asia/Shanghai")


def calculate_billing_cycle_end(
    product: BillingProduct,
    *,
    cycle_start_at: datetime,
) -> datetime | None:
    """Calculate billing cycle end."""
    interval = int(product.billing_interval or 0)
    interval_count = max(int(product.billing_interval_count or 0), 0)
    if interval_count <= 0:
        return None
    if interval == BILLING_INTERVAL_DAY:
        return cycle_start_at + timedelta(days=interval_count)
    if interval == BILLING_INTERVAL_MONTH:
        return add_months(cycle_start_at, interval_count)
    if interval == BILLING_INTERVAL_YEAR:
        return add_years(cycle_start_at, interval_count)
    return None


def calculate_self_managed_billing_cycle_end(
    product: BillingProduct,
    *,
    cycle_start_at: datetime,
) -> datetime | None:
    """Calculate self managed billing cycle end."""
    interval = int(product.billing_interval or 0)
    interval_count = max(int(product.billing_interval_count or 0), 0)
    if interval_count <= 0:
        return None
    local_start_at = to_self_managed_cycle_local_time(cycle_start_at)
    if interval == BILLING_INTERVAL_DAY:
        return self_managed_local_day_end_to_utc_naive(
            local_start_at + timedelta(days=interval_count - 1)
        )
    if interval == BILLING_INTERVAL_MONTH:
        return self_managed_local_day_end_to_utc_naive(
            local_start_at + timedelta(days=(30 * interval_count) - 1)
        )
    if interval == BILLING_INTERVAL_YEAR:
        return self_managed_local_day_end_to_utc_naive(
            add_self_managed_years(local_start_at, interval_count)
        )
    return None


def calculate_self_managed_billing_cycle_end_after_boundary(
    product: BillingProduct,
    *,
    cycle_boundary_at: datetime,
) -> datetime | None:
    """Calculate self managed billing cycle end after boundary."""
    interval = int(product.billing_interval or 0)
    interval_count = max(int(product.billing_interval_count or 0), 0)
    if interval_count <= 0:
        return None
    local_boundary_at = to_self_managed_cycle_local_time(cycle_boundary_at)
    if interval == BILLING_INTERVAL_DAY:
        return self_managed_local_day_end_to_utc_naive(
            local_boundary_at + timedelta(days=interval_count)
        )
    if interval == BILLING_INTERVAL_MONTH:
        return self_managed_local_day_end_to_utc_naive(
            local_boundary_at + timedelta(days=30 * interval_count)
        )
    if interval == BILLING_INTERVAL_YEAR:
        return self_managed_local_day_end_to_utc_naive(
            add_self_managed_years(local_boundary_at, interval_count)
        )
    return None


def to_self_managed_cycle_local_time(value: datetime) -> datetime:
    """Convert a timestamp to the self-managed billing timezone."""
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return value.astimezone(_SELF_MANAGED_CYCLE_TIMEZONE)


def self_managed_local_day_end_to_utc_naive(value: datetime) -> datetime:
    """Convert a self-managed local day end to naive UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=_SELF_MANAGED_CYCLE_TIMEZONE)
    local_day_end = end_of_day(value).astimezone(_SELF_MANAGED_CYCLE_TIMEZONE)
    return to_naive_utc(local_day_end)


def end_of_day(value: datetime) -> datetime:
    """Return the final instant of the supplied day."""
    return value.replace(hour=23, minute=59, second=59, microsecond=0)


def add_months(value: datetime, months: int) -> datetime:
    """Add months."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def add_years(value: datetime, years: int) -> datetime:
    """Add years."""
    year = value.year + years
    day = min(value.day, calendar.monthrange(year, value.month)[1])
    return value.replace(year=year, day=day)


def add_self_managed_years(value: datetime, years: int) -> datetime:
    """Add self managed years."""
    target_year = value.year + years
    if (
        value.month == 2
        and value.day == 29
        and calendar.monthrange(target_year, 2)[1] < 29
    ):
        return value.replace(year=target_year, month=3, day=1)
    return value.replace(year=target_year)

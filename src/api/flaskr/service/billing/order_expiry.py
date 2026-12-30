"""Expiry time of a pending billing order and how an expired order is closed."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.util.datetime import now_utc

from .consts import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_PENDING_ORDER_TIMEOUT_DELTA,
    BILLING_PENDING_ORDER_TIMEOUT_MINUTES,
)
from .primitives import normalize_json_object as _normalize_json_object

if TYPE_CHECKING:
    from datetime import datetime

    from .models import BillingOrder


SUBSCRIPTION_CHECKOUT_ORDER_TYPES = {
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
}


def resolve_billing_order_expires_at(
    *,
    now: datetime | None = None,
) -> datetime:
    """Return the deadline of a pending order created now."""
    return (now or now_utc()) + BILLING_PENDING_ORDER_TIMEOUT_DELTA


def _resolve_effective_billing_order_expires_at(
    order: BillingOrder,
) -> datetime | None:
    if order.expires_at is not None:
        return order.expires_at
    if not is_subscription_checkout_order(order):
        return None
    if order.created_at is None:
        return None
    return order.created_at + BILLING_PENDING_ORDER_TIMEOUT_DELTA


def hydrate_legacy_billing_order_expires_at(
    order: BillingOrder,
) -> bool:
    """Fill in the deadline of an order stored without one; return whether it changed."""
    if order.expires_at is not None:
        return False
    resolved = _resolve_effective_billing_order_expires_at(order)
    if resolved is None:
        return False
    order.expires_at = resolved
    return True


def calculate_billing_order_expires_in_seconds(
    order: BillingOrder,
    *,
    now: datetime | None = None,
) -> int | None:
    """Return the seconds left before an order expires, or None when it has no deadline."""
    resolved_expires_at = _resolve_effective_billing_order_expires_at(order)
    if resolved_expires_at is None:
        return None
    remaining = int((resolved_expires_at - (now or now_utc())).total_seconds())
    return max(0, remaining)


def is_subscription_checkout_order(order: BillingOrder) -> bool:
    """Tell whether an order starts, upgrades or renews a subscription."""
    return int(order.order_type or 0) in SUBSCRIPTION_CHECKOUT_ORDER_TYPES


def is_billing_order_expired(
    order: BillingOrder,
    *,
    now: datetime | None = None,
) -> bool:
    """Tell whether the deadline of an order has passed."""
    resolved_expires_at = _resolve_effective_billing_order_expires_at(order)
    if resolved_expires_at is None:
        return False
    return resolved_expires_at <= (now or now_utc())


def mark_billing_order_invalidated(
    order: BillingOrder,
    *,
    target_status: int,
    reason: str,
    invalidated_at: datetime | None = None,
    replaced_by_bill_order_bid: str = "",
) -> None:
    """Close an order as timed out or canceled and record why."""
    now = invalidated_at or now_utc()
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    metadata["invalidated_reason"] = reason
    metadata["invalidated_at"] = now.isoformat()
    if replaced_by_bill_order_bid:
        metadata["replaced_by_bill_order_bid"] = replaced_by_bill_order_bid
    order.metadata_json = _normalize_json_object(metadata).to_metadata_json()
    order.status = target_status
    order.updated_at = now
    order.failed_at = order.failed_at or now
    order.failure_code = reason
    if target_status == BILLING_ORDER_STATUS_TIMEOUT:
        order.failure_message = f"Billing order expired after {BILLING_PENDING_ORDER_TIMEOUT_MINUTES} minutes"
    elif target_status == BILLING_ORDER_STATUS_CANCELED:
        order.failure_message = "Billing order invalidated by a newer package checkout"


def expire_pending_billing_order_if_due(
    order: BillingOrder,
    *,
    now: datetime | None = None,
) -> bool:
    """Time out a pending order whose deadline has passed; return whether it did."""
    # Any order carrying an explicit deadline can time out; orders without
    # one keep the legacy subscription-only behaviour through
    # _resolve_effective_billing_order_expires_at.
    if int(order.status or 0) != BILLING_ORDER_STATUS_PENDING or not (
        is_billing_order_expired(order, now=now)
    ):
        return False
    mark_billing_order_invalidated(
        order,
        target_status=BILLING_ORDER_STATUS_TIMEOUT,
        reason="timeout",
        invalidated_at=now,
    )
    return True

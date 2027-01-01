"""Subscription preorder state helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.util.datetime import now_utc, to_utc_iso

from .consts import (
    BILLING_CHECKOUT_TYPE_SUBSCRIPTION_PREORDER,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
)
from .models import BillingOrder, BillingProduct, BillingSubscription
from .primitives import normalize_bid as _normalize_bid
from .primitives import normalize_json_object as _normalize_json_object

if TYPE_CHECKING:
    from datetime import datetime

CHECKOUT_ACTION_PREORDER = "preorder"
CHECKOUT_ACTION_UPGRADE_IMMEDIATE = "upgrade_immediate"

PREORDER_CHECKOUT_TYPE = BILLING_CHECKOUT_TYPE_SUBSCRIPTION_PREORDER
PREORDER_STATE_PENDING_EFFECTIVE = "pending_effective"
PREORDER_STATE_EFFECTIVE_APPLIED = "effective_applied"
PREORDER_STATE_ABSORBED_BY_UPGRADE = "absorbed_by_upgrade"
PREORDER_STATE_VOIDED_ADMIN_ONLY = "voided_admin_only"

PLAN_TIER_METADATA_KEY = "plan_tier"
SUBSCRIPTION_PREORDER_ORDER_BID_KEY = "preorder_order_bid"
SUBSCRIPTION_PREORDER_PROVIDER_KEY = "preorder_payment_provider"
SUBSCRIPTION_PREORDER_CHANNEL_KEY = "preorder_channel"
_DEFERRED_PLAN_CHANGE_KEY = "deferred_plan_change_product_bid"

_ACTIVE_PREORDER_STATES = {PREORDER_STATE_PENDING_EFFECTIVE}
_ACTIVE_PREORDER_ORDER_STATUSES = {BILLING_ORDER_STATUS_PAID}


def normalize_checkout_action(value: object) -> str:
    """Normalize checkout action."""
    return str(value or CHECKOUT_ACTION_UPGRADE_IMMEDIATE).strip().lower()


def resolve_plan_tier(product: BillingProduct | None) -> int | None:
    """Resolve plan tier."""
    if product is None:
        return None
    metadata = product.metadata_json if isinstance(product.metadata_json, dict) else {}
    raw_tier = metadata.get(PLAN_TIER_METADATA_KEY)
    try:
        return int(raw_tier)
    except (TypeError, ValueError):
        pass
    try:
        return int(product.sort_order)
    except (TypeError, ValueError):
        return None


def is_preorder_order(order: BillingOrder | None) -> bool:
    """Return whether preorder order."""
    if order is None:
        return False
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    return (
        str(metadata.get(BILLING_METADATA_CHECKOUT_TYPE_KEY) or "").strip()
        == PREORDER_CHECKOUT_TYPE
    )


def preorder_state(order: BillingOrder | None) -> str:
    """Return preorder state."""
    if not is_preorder_order(order):
        return ""
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    return str(metadata.get("preorder_state") or "").strip()


def is_active_preorder_order(order: BillingOrder | None) -> bool:
    """Return whether active preorder order."""
    return (
        is_preorder_order(order)
        and preorder_state(order) in _ACTIVE_PREORDER_STATES
        and int(order.status or 0) in _ACTIVE_PREORDER_ORDER_STATUSES
    )


def load_active_preorder_order(subscription_bid: str) -> BillingOrder | None:
    """Load active preorder order."""
    normalized_subscription_bid = _normalize_bid(subscription_bid)
    if not normalized_subscription_bid:
        return None

    rows = (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.subscription_bid == normalized_subscription_bid,
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            BillingOrder.status.in_(tuple(_ACTIVE_PREORDER_ORDER_STATUSES)),
        )
        .order_by(BillingOrder.created_at.desc(), BillingOrder.id.desc())
        .all()
    )
    for row in rows:
        if is_active_preorder_order(row):
            return row
    return None


def build_preorder_order_metadata(
    *,
    subscription: BillingSubscription,
    current_product: BillingProduct,
    target_product: BillingProduct,
    effective_at: datetime,
    cycle_end_at: datetime,
    checkout_started: bool = True,
) -> dict[str, object]:
    """Build preorder order metadata."""
    return _normalize_json_object(
        {
            BILLING_METADATA_CHECKOUT_TYPE_KEY: PREORDER_CHECKOUT_TYPE,
            "checkout_started": checkout_started,
            "preorder_state": PREORDER_STATE_PENDING_EFFECTIVE,
            "current_product_bid": current_product.product_bid,
            "target_product_bid": target_product.product_bid,
            "preorder_target_product_bid": target_product.product_bid,
            "preorder_effective_at": to_utc_iso(effective_at),
            "preorder_source_subscription_bid": subscription.subscription_bid,
            "absorbed_by_bill_order_bid": None,
            "absorbed_at": None,
            BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY: to_utc_iso(effective_at),
            BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY: to_utc_iso(cycle_end_at),
            "subscription_bid": subscription.subscription_bid,
            "product_bid": target_product.product_bid,
            "provider_reference_type": "charge",
        }
    ).to_metadata_json()


def orderless_plan_change(subscription: BillingSubscription) -> str:
    """Return a scheduled target only when the queue does not own the slot."""
    metadata = subscription.metadata_json
    if isinstance(metadata, dict) and _normalize_bid(
        metadata.get(SUBSCRIPTION_PREORDER_ORDER_BID_KEY)
    ):
        return ""
    return _normalize_bid(subscription.next_product_bid)


def mark_subscription_preorder_pending(
    subscription: BillingSubscription,
    order: BillingOrder,
) -> None:
    """Mark subscription preorder pending."""
    metadata = (
        dict(subscription.metadata_json)
        if isinstance(subscription.metadata_json, dict)
        else {}
    )
    # An older scheduled change has no order or credits of its own. Keep
    # its target while the paid queue borrows the next-plan pointer.
    scheduled_product = orderless_plan_change(subscription)
    if scheduled_product:
        metadata[_DEFERRED_PLAN_CHANGE_KEY] = scheduled_product
    metadata.update(
        _normalize_json_object(
            {
                SUBSCRIPTION_PREORDER_ORDER_BID_KEY: order.bill_order_bid,
                SUBSCRIPTION_PREORDER_PROVIDER_KEY: order.payment_provider,
                SUBSCRIPTION_PREORDER_CHANNEL_KEY: order.channel,
            }
        )
    )
    subscription.next_product_bid = order.product_bid
    subscription.metadata_json = metadata
    subscription.updated_at = now_utc()


def discard_deferred_plan_change(subscription: BillingSubscription) -> None:
    """Forget an older scheduled change without touching any waiting order."""
    metadata = subscription.metadata_json
    if isinstance(metadata, dict) and _DEFERRED_PLAN_CHANGE_KEY in metadata:
        updated = dict(metadata)
        updated.pop(_DEFERRED_PLAN_CHANGE_KEY)
        subscription.metadata_json = updated


def clear_subscription_preorder_metadata(subscription: BillingSubscription) -> None:
    """Release the queue pointer and restore any orderless plan change."""
    metadata = (
        dict(subscription.metadata_json)
        if isinstance(subscription.metadata_json, dict)
        else {}
    )
    for key in (
        SUBSCRIPTION_PREORDER_ORDER_BID_KEY,
        SUBSCRIPTION_PREORDER_PROVIDER_KEY,
        SUBSCRIPTION_PREORDER_CHANNEL_KEY,
    ):
        metadata.pop(key, None)
    subscription.next_product_bid = _normalize_bid(
        metadata.pop(_DEFERRED_PLAN_CHANGE_KEY, None)
    )
    subscription.metadata_json = metadata


def mark_preorder_absorbed_by_upgrade(
    preorder_order: BillingOrder,
    *,
    upgrade_order_bid: str,
    absorbed_at: datetime | None = None,
) -> None:
    """Mark preorder absorbed by upgrade."""
    now = absorbed_at or now_utc()
    metadata = (
        dict(preorder_order.metadata_json)
        if isinstance(preorder_order.metadata_json, dict)
        else {}
    )
    metadata.update(
        _normalize_json_object(
            {
                "preorder_state": PREORDER_STATE_ABSORBED_BY_UPGRADE,
                "absorbed_by_bill_order_bid": upgrade_order_bid,
                "absorbed_at": to_utc_iso(now),
            }
        )
    )
    preorder_order.metadata_json = metadata
    preorder_order.updated_at = now_utc()


def mark_preorder_effective_applied(order: BillingOrder) -> None:
    """Mark preorder effective applied."""
    if not is_preorder_order(order):
        return
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    current_state = str(metadata.get("preorder_state") or "").strip()
    if current_state != PREORDER_STATE_PENDING_EFFECTIVE:
        return
    metadata.update(
        _normalize_json_object(
            {
                "preorder_state": PREORDER_STATE_EFFECTIVE_APPLIED,
                "effective_applied_at": to_utc_iso(now_utc()),
            }
        )
    )
    order.metadata_json = metadata
    order.updated_at = now_utc()

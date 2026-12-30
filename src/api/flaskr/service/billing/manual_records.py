"""Rows for plans the platform issues itself, where no payment is taken.

Trials, operator grants, CLI grants and referral rewards all record the same
kind of subscription and the same kind of already-paid, zero-amount order.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .consts import BILLING_ORDER_STATUS_PAID, BILLING_SUBSCRIPTION_STATUS_DRAFT
from .models import BillingOrder, BillingSubscription
from .payment_policy import MANUAL_PROVIDER

if TYPE_CHECKING:
    from datetime import datetime


def build_manual_subscription(
    *,
    subscription_bid: str,
    creator_bid: str,
    product_bid: str,
    period_start_at: datetime,
    period_end_at: datetime,
    metadata_json: dict[str, object],
) -> BillingSubscription:
    """Build a draft platform-issued subscription for one period."""
    return BillingSubscription(
        subscription_bid=subscription_bid,
        creator_bid=creator_bid,
        product_bid=product_bid,
        status=BILLING_SUBSCRIPTION_STATUS_DRAFT,
        billing_provider=MANUAL_PROVIDER,
        provider_subscription_id="",
        provider_customer_id="",
        billing_anchor_at=period_start_at,
        current_period_start_at=period_start_at,
        current_period_end_at=period_end_at,
        grace_period_end_at=None,
        cancel_at_period_end=0,
        next_product_bid="",
        last_renewed_at=None,
        last_failed_at=None,
        metadata_json=metadata_json,
    )


def build_manual_paid_order(
    *,
    bill_order_bid: str,
    creator_bid: str,
    order_type: int,
    product_bid: str,
    subscription_bid: str,
    currency: str,
    paid_at: datetime,
    metadata_json: dict[str, object],
    provider_reference_id: str = "",
) -> BillingOrder:
    """Build a paid, zero-amount order for a platform-issued plan."""
    return BillingOrder(
        bill_order_bid=bill_order_bid,
        creator_bid=creator_bid,
        order_type=order_type,
        product_bid=product_bid,
        subscription_bid=subscription_bid,
        currency=currency,
        payable_amount=0,
        paid_amount=0,
        payment_provider=MANUAL_PROVIDER,
        channel=MANUAL_PROVIDER,
        provider_reference_id=provider_reference_id,
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=paid_at,
        metadata_json=metadata_json,
    )

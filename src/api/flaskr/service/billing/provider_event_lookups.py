"""Find the billing order or subscription a provider event refers to."""

from __future__ import annotations

from flaskr.service.order.raw_snapshots import (
    billing_native_snapshot_query,
    native_snapshot_model,
)

from .models import BillingOrder, BillingSubscription
from .payment_policy import STRIPE_PROVIDER
from .primitives import normalize_bid as _normalize_bid
from .queries import load_subscription_by_bid


def load_billing_order_for_stripe_event(
    *,
    bill_order_bid: str,
    data_object: dict[str, object],
) -> BillingOrder | None:
    """Find the order of a Stripe event by order id or by checkout session id."""
    query = BillingOrder.query.filter(BillingOrder.deleted == 0)
    if bill_order_bid:
        return (
            query.filter(BillingOrder.bill_order_bid == bill_order_bid)
            .order_by(BillingOrder.id.desc())
            .first()
        )

    provider_reference_id = _normalize_bid(data_object.get("id"))
    if provider_reference_id.startswith("cs_"):
        return (
            query.filter(
                BillingOrder.payment_provider == STRIPE_PROVIDER,
                BillingOrder.provider_reference_id == provider_reference_id,
            )
            .order_by(BillingOrder.id.desc())
            .first()
        )
    return None


def load_billing_subscription_for_stripe_event(
    *,
    order: BillingOrder | None,
    data_object: dict[str, object],
    metadata: dict[str, object],
) -> BillingSubscription | None:
    """Find the subscription of a Stripe event by order, metadata or Stripe subscription id."""
    if order is not None and order.subscription_bid:
        subscription = load_subscription_by_bid(order.subscription_bid)
        if subscription is not None:
            return subscription

    subscription_bid = _normalize_bid(metadata.get("subscription_bid"))
    if subscription_bid:
        subscription = load_subscription_by_bid(subscription_bid)
        if subscription is not None:
            return subscription

    provider_subscription_id = _normalize_bid(
        data_object.get("subscription")
        or (
            data_object.get("id")
            if str(data_object.get("id") or "").startswith("sub_")
            else ""
        )
    )
    if provider_subscription_id:
        return (
            BillingSubscription.query.filter(
                BillingSubscription.deleted == 0,
                BillingSubscription.billing_provider == STRIPE_PROVIDER,
                BillingSubscription.provider_subscription_id
                == provider_subscription_id,
            )
            .order_by(BillingSubscription.id.desc())
            .first()
        )
    return None


def load_billing_order_for_native_event(
    *,
    provider: str,
    provider_attempt_id: str,
    transaction_id: str = "",
) -> BillingOrder | None:
    """Find the order of a native provider event by attempt id or by transaction id."""
    query = BillingOrder.query.filter(
        BillingOrder.deleted == 0,
        BillingOrder.payment_provider == provider,
    )
    if provider_attempt_id:
        order = (
            query.filter(
                BillingOrder.provider_reference_id == provider_attempt_id,
            )
            .order_by(BillingOrder.id.desc())
            .first()
        )
        if order is not None:
            return order
        order = (
            query.filter(BillingOrder.bill_order_bid == provider_attempt_id)
            .order_by(BillingOrder.id.desc())
            .first()
        )
        if order is not None:
            return order
    if transaction_id:
        native_model = native_snapshot_model(provider)
        snapshot = (
            billing_native_snapshot_query(provider)
            .filter(
                native_model.transaction_id == transaction_id,
            )
            .order_by(native_model.id.desc())
            .first()
        )
        if snapshot is not None and snapshot.bill_order_bid:
            return (
                query.filter(BillingOrder.bill_order_bid == snapshot.bill_order_bid)
                .order_by(BillingOrder.id.desc())
                .first()
            )
    return None

"""Mirror provider payloads of billing orders into the raw snapshot tables."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.dao import db
from flaskr.service.order.models import StripeOrder
from flaskr.service.order.raw_snapshots import (
    billing_native_snapshot_query,
    billing_stripe_snapshot_query,
    native_snapshot_model,
    upsert_billing_stripe_snapshot,
    upsert_native_snapshot,
)

from .consts import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_INIT,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_REFUNDED,
    BILLING_ORDER_STATUS_TIMEOUT,
)

if TYPE_CHECKING:
    from .models import BillingOrder

RAW_SNAPSHOT_STATUS_BY_BILLING_STATUS = {
    BILLING_ORDER_STATUS_INIT: 0,
    BILLING_ORDER_STATUS_PENDING: 0,
    BILLING_ORDER_STATUS_PAID: 1,
    BILLING_ORDER_STATUS_REFUNDED: 2,
    BILLING_ORDER_STATUS_CANCELED: 3,
    BILLING_ORDER_STATUS_TIMEOUT: 3,
    BILLING_ORDER_STATUS_FAILED: 4,
}


def persist_billing_stripe_raw_snapshot(
    order: BillingOrder,
    *,
    create_if_missing: bool,
    raw_snapshot_status: int | None = None,
    metadata: object | None = None,
    checkout_session_id: str = "",
    checkout_object: object | None = None,
    payment_intent_id: str = "",
    payment_object: object | None = None,
    latest_charge_id: str = "",
    receipt_url: str = "",
    payment_method: str = "",
) -> None:
    """Store the Stripe checkout and payment payloads of an order in the raw snapshot table."""
    raw_status = (
        int(raw_snapshot_status)
        if raw_snapshot_status is not None
        else RAW_SNAPSHOT_STATUS_BY_BILLING_STATUS.get(
            int(order.status or BILLING_ORDER_STATUS_INIT), 0
        )
    )
    existing = (
        billing_stripe_snapshot_query()
        .filter(StripeOrder.bill_order_bid == order.bill_order_bid)
        .order_by(StripeOrder.id.desc())
        .first()
    )
    if existing is None and not create_if_missing:
        return

    snapshot = upsert_billing_stripe_snapshot(
        bill_order_bid=order.bill_order_bid,
        creator_bid=order.creator_bid,
        amount=int(order.payable_amount or 0),
        currency=str(order.currency or "usd").lower(),
        raw_status=raw_status,
        metadata=metadata,
        checkout_session_id=checkout_session_id,
        checkout_object=checkout_object,
        payment_intent_id=payment_intent_id,
        payment_object=payment_object,
        latest_charge_id=latest_charge_id,
        receipt_url=receipt_url,
        payment_method=payment_method,
    )
    db.session.add(snapshot)


def persist_billing_native_raw_snapshot(
    order: BillingOrder,
    *,
    create_if_missing: bool,
    provider_attempt_id: str = "",
    transaction_id: str = "",
    raw_status: str = "",
    raw_snapshot_status: int | None = None,
    raw_request: object | None = None,
    raw_response: object | None = None,
    raw_notification: object | None = None,
    metadata: object | None = None,
) -> None:
    """Store the native provider payloads of an order in the raw snapshot table."""
    resolved_raw_snapshot_status = (
        int(raw_snapshot_status)
        if raw_snapshot_status is not None
        else RAW_SNAPSHOT_STATUS_BY_BILLING_STATUS.get(
            int(order.status or BILLING_ORDER_STATUS_INIT), 0
        )
    )
    native_model = native_snapshot_model(order.payment_provider)
    existing = (
        billing_native_snapshot_query(order.payment_provider)
        .filter(
            native_model.bill_order_bid == order.bill_order_bid,
        )
        .order_by(native_model.id.desc())
        .first()
    )
    if existing is None and not create_if_missing:
        return

    snapshot = upsert_native_snapshot(
        biz_domain="billing",
        payment_provider=order.payment_provider,
        native_payment_order_bid=order.bill_order_bid,
        provider_attempt_id=provider_attempt_id or order.provider_reference_id,
        bill_order_bid=order.bill_order_bid,
        creator_bid=order.creator_bid,
        amount=int(order.payable_amount or 0),
        currency=str(order.currency or "CNY"),
        raw_status=raw_status,
        raw_snapshot_status=resolved_raw_snapshot_status,
        transaction_id=transaction_id,
        channel=str(order.channel or ""),
        raw_request=raw_request,
        raw_response=raw_response,
        raw_notification=raw_notification,
        metadata=metadata,
    )
    db.session.add(snapshot)

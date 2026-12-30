"""Refund a paid billing order through its payment provider."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_error
from flaskr.service.order.payment_providers import (
    PaymentRefundRequest,
    get_payment_provider,
)
from flaskr.util.datetime import now_utc

from .consts import (
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_REFUNDED,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
)
from .dtos import BillingRefundResultDTO
from .payment_policy import is_manual_payment_provider
from .primitives import normalize_bid as _normalize_bid
from .primitives import normalize_json_object as _normalize_json_object
from .provider_snapshots import persist_billing_stripe_raw_snapshot
from .queries import (
    load_creator_billing_order,
    load_credit_wallet,
    load_subscription_by_bid,
)
from .subscriptions import merge_provider_metadata, sync_subscription_lifecycle_events
from .wallets import persist_credit_wallet_snapshot, refresh_credit_wallet_snapshot

if TYPE_CHECKING:
    from flask import Flask

    from .models import BillingOrder


@dataclass(slots=True, frozen=True)
class RefundProviderMetadata:
    """Carry metadata for refund provider."""

    bill_order_bid: str
    creator_bid: str
    payment_intent_id: str | None = None
    charge_id: str | None = None

    def to_provider_payload(self) -> dict[str, Any]:
        """Serialize this value for the payment provider."""
        payload = {
            "bill_order_bid": self.bill_order_bid,
            "creator_bid": self.creator_bid,
        }
        if self.payment_intent_id:
            payload["payment_intent_id"] = self.payment_intent_id
        if self.charge_id:
            payload["charge_id"] = self.charge_id
        return payload


def refund_billing_order(
    app: Flask,
    creator_bid: str,
    bill_order_bid: str,
    payload: dict[str, object],
) -> BillingRefundResultDTO:
    """Refund a paid billing order through the shared provider adapter."""
    normalized_creator_bid = _normalize_bid(creator_bid)
    normalized_order_bid = _normalize_bid(bill_order_bid)
    refund_reason = _normalize_bid(payload.get("reason"))
    refund_amount_value = payload.get("amount")
    refund_amount = None
    if refund_amount_value not in (None, ""):
        refund_amount = int(refund_amount_value)

    with app_context_scope(app), unit_of_work():
        order = load_creator_billing_order(normalized_creator_bid, normalized_order_bid)
        if order is None:
            raise_error("server.order.orderNotFound")

        if is_manual_payment_provider(order.payment_provider):
            return BillingRefundResultDTO(
                bill_order_bid=order.bill_order_bid,
                provider=order.payment_provider,
                status="unsupported",
            )

        if order.status == BILLING_ORDER_STATUS_REFUNDED:
            return BillingRefundResultDTO(
                bill_order_bid=order.bill_order_bid,
                provider=order.payment_provider,
                status="refunded",
            )

        if order.status != BILLING_ORDER_STATUS_PAID:
            raise_error("server.order.orderStatusError")

        provider = get_payment_provider(order.payment_provider)
        refund_result = provider.refund_payment(
            request=PaymentRefundRequest(
                order_bid=order.bill_order_bid,
                amount=refund_amount,
                reason=refund_reason or None,
                metadata=_build_refund_provider_metadata(order).to_provider_payload(),
            ),
            app=app,
        )
        if str(refund_result.status or "").lower() in {"failed", "canceled"}:
            raise_error("server.order.orderRefundError")

        now = now_utc()
        order.status = BILLING_ORDER_STATUS_REFUNDED
        order.refunded_at = order.refunded_at or now
        order.updated_at = now
        merged_order_metadata = merge_provider_metadata(
            existing=order.metadata_json,
            provider=order.payment_provider,
            source="api_refund",
            event_type="refund_payment",
            payload=refund_result.raw_response,
            event_time=None,
        )
        merged_order_metadata["refund_reference_id"] = refund_result.provider_reference
        merged_order_metadata["refund_status"] = refund_result.status
        order.metadata_json = _normalize_json_object(
            merged_order_metadata
        ).to_metadata_json()
        db.session.add(order)
        persist_billing_stripe_raw_snapshot(
            order,
            create_if_missing=False,
            metadata={
                "last_refund_id": refund_result.provider_reference,
                "refund_status": refund_result.status,
            },
            payment_object=refund_result.raw_response,
        )

        if order.subscription_bid:
            subscription = load_subscription_by_bid(order.subscription_bid)
            if subscription is not None:
                subscription.cancel_at_period_end = 1
                subscription.status = BILLING_SUBSCRIPTION_STATUS_CANCELED
                subscription.updated_at = now
                merged_subscription_metadata = merge_provider_metadata(
                    existing=subscription.metadata_json,
                    provider=order.payment_provider,
                    source="api_refund",
                    event_type="refund_payment",
                    payload=refund_result.raw_response,
                    event_time=None,
                )
                subscription.metadata_json = _normalize_json_object(
                    merged_subscription_metadata
                ).to_metadata_json()
                sync_subscription_lifecycle_events(app, subscription)
                db.session.add(subscription)

                wallet = load_credit_wallet(normalized_creator_bid)
                if wallet is not None:
                    refresh_credit_wallet_snapshot(wallet, snapshot_at=now)
                    persist_credit_wallet_snapshot(
                        wallet,
                        available_credits=wallet.available_credits,
                        reserved_credits=wallet.reserved_credits,
                        updated_at=now,
                    )

        return BillingRefundResultDTO(
            bill_order_bid=order.bill_order_bid,
            provider=order.payment_provider,
            status="refunded",
            refund_reference_id=refund_result.provider_reference,
        )


def _build_refund_provider_metadata(order: BillingOrder) -> RefundProviderMetadata:
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    provider_extra = metadata.get("provider_extra", {}) or {}
    latest_provider_payload = metadata.get("latest_provider_payload", {}) or {}

    payment_intent_id = _normalize_bid(provider_extra.get("payment_intent_id"))
    charge_id = _normalize_bid(provider_extra.get("charge_id"))

    payment_intent_payload = latest_provider_payload.get("payment_intent", {}) or {}
    charge_payload = latest_provider_payload.get("charge", {}) or {}
    payment_intent_id = payment_intent_id or _normalize_bid(
        payment_intent_payload.get("id")
    )
    charge_id = charge_id or _normalize_bid(charge_payload.get("id"))
    charge_id = charge_id or _normalize_bid(payment_intent_payload.get("latest_charge"))

    return RefundProviderMetadata(
        bill_order_bid=order.bill_order_bid,
        creator_bid=order.creator_bid,
        payment_intent_id=payment_intent_id or None,
        charge_id=charge_id or None,
    )

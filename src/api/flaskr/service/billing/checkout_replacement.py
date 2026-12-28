"""Settle a pending order's earlier payment attempt before it is replaced."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flaskr.common.public_urls import build_stripe_billing_result_url
from flaskr.dao import db, uow
from flaskr.dao.uow import unit_of_work
from flaskr.service.common.models import raise_error
from flaskr.service.common.native_payment_status import (
    NATIVE_PAYMENT_STATE_CANCELED,
    resolve_native_payment_state,
)
from flaskr.service.order.payment_providers import get_payment_provider
from flaskr.util.datetime import now_utc

from .consts import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
)
from .dtos import BillingCheckoutResultDTO
from .models import BillingOrder
from .order_expiry import is_billing_order_expired
from .order_sync import retire_legacy_pingxx_attempt, sync_billing_order
from .payment_policy import (
    STRIPE_PROVIDER,
    is_legacy_pingxx_provider,
    is_manual_payment_provider,
)
from .primitives import coerce_datetime
from .primitives import normalize_bid as _normalize_bid
from .provider_checkout import build_checkout_response_payload, inject_billing_query
from .queries import load_billing_order_by_bid, load_primary_active_subscription
from .serializers import (
    resolve_billing_order_payment_mode as _resolve_billing_order_payment_mode,
)

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask


class ManualPaymentNeedsClosureError(Exception):
    """Move provider I/O out of the checkout preparation transaction."""

    def __init__(self, bill_order_bid: str) -> None:
        """Remember the order whose manual payment has to be closed first."""
        super().__init__(bill_order_bid)
        self.bill_order_bid = bill_order_bid


def _record_confirmed_manual_payment_closure(order: BillingOrder) -> bool:
    """Persist closure confirmed by the latest provider reconciliation."""
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    payload = metadata.get("latest_provider_payload") or {}
    closed = (
        resolve_native_payment_state(order.payment_provider, payload)
        == NATIVE_PAYMENT_STATE_CANCELED
    )
    if not closed:
        return False
    # A timeout cannot become canceled through the generic status guard.
    order.status = BILLING_ORDER_STATUS_CANCELED
    order.updated_at = now_utc()
    db.session.add(order)
    return True


def close_manual_payment_before_replacement(
    app: Flask,
    creator_bid: str,
    bill_order_bid: str,
) -> None:
    """Reconcile, close, and confirm an old attempt before allowing a new one."""
    sync_billing_order(app, creator_bid, bill_order_bid, {})
    with unit_of_work():
        order = load_billing_order_by_bid(bill_order_bid)
        if order is None or order.creator_bid != creator_bid:
            raise_error("server.order.orderNotFound")
        if order.status == BILLING_ORDER_STATUS_PAID:
            # Payment has already been applied durably; re-evaluate the plan on retry.
            raise_error("server.order.orderStatusError")
        if order.status == BILLING_ORDER_STATUS_CANCELED:
            return
        if is_legacy_pingxx_provider(order.payment_provider):
            retire_legacy_pingxx_attempt(order)
            return
        if _record_confirmed_manual_payment_closure(order):
            return
        provider_name = order.payment_provider
        reference = order.provider_reference_id
    result = get_payment_provider(provider_name).cancel_payment(
        provider_reference=reference,
        reference_type="trade",
        app=app,
    )
    if result.status != "cancelled":
        raise_error("server.order.orderStatusError")
    sync_billing_order(app, creator_bid, bill_order_bid, {})
    with unit_of_work():
        order = load_billing_order_by_bid(bill_order_bid)
        if (
            order is None
            or order.creator_bid != creator_bid
            or order.status == BILLING_ORDER_STATUS_PAID
        ):
            raise_error("server.order.orderStatusError")
        if not _record_confirmed_manual_payment_closure(order):
            raise_error("server.order.orderStatusError")


def prepare_pending_order_for_replacement(app: Flask, order: BillingOrder) -> None:
    """Expire the stale provider session of an order about to be replaced.

    This one deliberately stays inside the caller's transaction: the session
    has to be expired at the provider BEFORE the order is canceled locally.
    Deferring it past the commit would leave a payable Stripe session pointing
    at an order that no longer accepts payment.
    """
    if (
        is_manual_payment_provider(order.payment_provider)
        and order.provider_reference_id
    ):
        raise ManualPaymentNeedsClosureError(order.bill_order_bid)
    if _normalize_bid(order.payment_provider) != STRIPE_PROVIDER:
        return
    reconcile_stored_stripe_checkout_before_replacement(
        app,
        bill_order_bid=order.bill_order_bid,
        checkout_session_id=stored_stripe_checkout_session_id(order),
    )


def build_stored_stripe_checkout_result(
    app: Flask,
    order: BillingOrder,
) -> BillingCheckoutResultDTO | None:
    """Rebuild the checkout result from the Stripe checkout stored on an order, if it is reusable."""
    if _normalize_bid(order.payment_provider) != STRIPE_PROVIDER:
        return None

    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    checkout_payload = (
        metadata.get("checkout", {})
        if isinstance(metadata.get("checkout"), dict)
        else {}
    )
    redirect_url = str(checkout_payload.get("url") or "").strip()
    checkout_session_id = (
        _normalize_bid(checkout_payload.get("id"))
        or _normalize_bid(order.provider_reference_id)
        or None
    )
    if not _stored_stripe_checkout_urls_match_current_origin(
        app,
        order=order,
        checkout_payload=checkout_payload,
    ):
        return None
    if not redirect_url:
        return None

    response = build_checkout_response_payload(
        order,
        payment_provider=STRIPE_PROVIDER,
        payment_mode=_resolve_billing_order_payment_mode(order),
        status="pending",
        reused_existing_order=True,
    )
    response["redirect_url"] = redirect_url
    response["checkout_session_id"] = checkout_session_id
    return BillingCheckoutResultDTO(**response)


def _as_plain_dict(payload: object) -> dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    if hasattr(payload, "to_dict"):
        return payload.to_dict()
    return {}


def stored_stripe_checkout_session_id(order: BillingOrder) -> str:
    """Return the Stripe session stored on the order, if any."""
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    checkout_payload = (
        metadata.get("checkout", {})
        if isinstance(metadata.get("checkout"), dict)
        else {}
    )
    return (
        _normalize_bid(checkout_payload.get("id"))
        or _normalize_bid(order.provider_reference_id)
        or ""
    )


def _stripe_upgrade_sessions(
    subscription_bid: str, *, as_of: datetime, for_update: bool
) -> set[str] | None:
    """Return stale session IDs, or None while a checkout is still live."""
    query = BillingOrder.query.filter(
        BillingOrder.deleted == 0,
        BillingOrder.subscription_bid == subscription_bid,
        BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        BillingOrder.payment_provider == STRIPE_PROVIDER,
        BillingOrder.status.in_(
            (BILLING_ORDER_STATUS_PENDING, BILLING_ORDER_STATUS_TIMEOUT)
        ),
    )
    if for_update:
        query = query.populate_existing().with_for_update()
    session_ids = set()
    for order in query.all():
        if order.status == BILLING_ORDER_STATUS_PENDING:
            if not is_billing_order_expired(order, now=as_of):
                return None
        elif order.failure_code != "timeout":
            continue
        session = _as_plain_dict(_as_plain_dict(order.metadata_json).get("checkout"))
        expires_at = coerce_datetime(session.get("expires_at"))
        if expires_at is not None and expires_at > as_of:
            return None
        session_id = stored_stripe_checkout_session_id(order)
        if session_id:
            session_ids.add(session_id)
    return session_ids


def confirmed_expired_upgrade_sessions(app: Flask, creator_bid: str) -> set[str]:
    """Verify expired unpaid Stripe sessions without holding a DB transaction."""
    if uow.in_unit_of_work():
        # A nested caller cannot release its transaction for a provider read.
        # The final locked check will reject any unverified session.
        return set()
    with unit_of_work():
        now = now_utc()
        subscription = load_primary_active_subscription(creator_bid, as_of=now)
        if subscription is None or subscription.billing_provider == STRIPE_PROVIDER:
            return set()
        session_ids = _stripe_upgrade_sessions(
            subscription.subscription_bid, as_of=now, for_update=False
        )

    confirmed: set[str] = set()
    for session_id in session_ids or ():
        try:
            session = _as_plain_dict(
                get_payment_provider(STRIPE_PROVIDER).retrieve_checkout_session(
                    session_id=session_id, app=app
                )
            )
        except Exception:
            app.logger.warning("Could not verify Stripe upgrade before plan grant")
            break
        if (
            session.get("id") != session_id
            or session.get("status") != "expired"
            or session.get("payment_status") != "unpaid"
        ):
            break
        confirmed.add(session_id)
    return confirmed


def has_pending_stripe_upgrade(
    subscription_bid: str, *, as_of: datetime, confirmed_expired: set[str]
) -> bool:
    """Recheck ownership of every unresolved upgrade under the grant lock."""
    sessions = _stripe_upgrade_sessions(subscription_bid, as_of=as_of, for_update=True)
    return sessions is None or not sessions.issubset(confirmed_expired)


def reconcile_stored_stripe_checkout_before_replacement(
    app: Flask,
    *,
    bill_order_bid: str,
    checkout_session_id: str,
) -> None:
    """Expire the stale Stripe session. Runs with NO transaction open.

    Takes plain values rather than the order row: it only talks to the
    provider, so it must not hold a transaction open while it does.
    """
    if not checkout_session_id:
        return

    provider = get_payment_provider(STRIPE_PROVIDER)
    try:
        session = _as_plain_dict(
            provider.retrieve_checkout_session(
                session_id=checkout_session_id,
                app=app,
            )
        )
    except Exception as exc:
        app.logger.warning(
            "Failed to retrieve Stripe checkout session %s before billing order %s replacement: %s",
            checkout_session_id,
            bill_order_bid,
            exc,
        )
        raise_error("server.order.orderStatusError")

    session_status = str(session.get("status") or "").strip().lower()
    payment_status = str(session.get("payment_status") or "").strip().lower()
    if session_status == "expired":
        return
    if session_status == "complete" or payment_status == "paid":
        app.logger.warning(
            "Refusing to replace billing order %s checkout because Stripe session %s is already %s/%s",
            bill_order_bid,
            checkout_session_id,
            session_status,
            payment_status,
        )
        raise_error("server.order.orderStatusError")
    if session_status != "open":
        app.logger.warning(
            "Refusing to replace billing order %s checkout because Stripe session %s has unsafe status %s/%s",
            bill_order_bid,
            checkout_session_id,
            session_status,
            payment_status,
        )
        raise_error("server.order.orderStatusError")

    try:
        provider.expire_checkout_session(
            session_id=checkout_session_id,
            app=app,
        )
    except Exception as exc:
        app.logger.warning(
            "Failed to expire Stripe checkout session %s before billing order %s replacement: %s",
            checkout_session_id,
            bill_order_bid,
            exc,
        )
        raise_error("server.order.orderStatusError")


def _stored_stripe_checkout_urls_match_current_origin(
    app: Flask,
    *,
    order: BillingOrder,
    checkout_payload: dict[str, Any],
) -> bool:
    stored_success_url = str(checkout_payload.get("success_url") or "").strip()
    stored_cancel_url = str(checkout_payload.get("cancel_url") or "").strip()

    # Older stored payloads may not include callback URLs; keep legacy reuse.
    if not stored_success_url and not stored_cancel_url:
        return True

    expected_success_url = inject_billing_query(
        build_stripe_billing_result_url(),
        order.bill_order_bid,
    )
    expected_cancel_url = inject_billing_query(
        build_stripe_billing_result_url(canceled=True),
        order.bill_order_bid,
    )

    if stored_success_url and stored_success_url != expected_success_url:
        app.logger.info(
            "Skipping Stripe checkout reuse for billing order %s because success_url changed",
            order.bill_order_bid,
        )
        return False
    if stored_cancel_url and stored_cancel_url != expected_cancel_url:
        app.logger.info(
            "Skipping Stripe checkout reuse for billing order %s because cancel_url changed",
            order.bill_order_bid,
        )
        return False
    return True

"""Sync a billing order with its payment provider and reconcile references."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from flaskr.common import cache_provider
from flaskr.dao import db, uow
from flaskr.dao.uow import app_context_scope, require_transaction_owner, unit_of_work
from flaskr.service.common.models import raise_error
from flaskr.service.common.native_payment_status import (
    NATIVE_PAYMENT_STATE_CANCELED,
    NATIVE_PAYMENT_STATE_FAILED,
    NATIVE_PAYMENT_STATE_PAID,
    extract_native_paid_amount,
    extract_native_trade_payload,
    extract_native_trade_status,
    resolve_native_payment_state,
)
from flaskr.service.order.payment_providers import get_payment_provider
from flaskr.util.datetime import now_utc, to_utc_iso

from .consts import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_REFUNDED,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
)
from .dtos import BillingOrderSyncResultDTO
from .models import BillingOrder
from .order_expiry import (
    calculate_billing_order_expires_in_seconds,
    expire_pending_billing_order_if_due,
    hydrate_legacy_billing_order_expires_at,
)
from .payment_policy import (
    NATIVE_PAYMENT_PROVIDERS,
    STRIPE_PROVIDER,
    is_legacy_pingxx_provider,
)
from .primitives import normalize_bid as _normalize_bid
from .provider_snapshots import (
    RAW_SNAPSHOT_STATUS_BY_BILLING_STATUS,
    persist_billing_native_raw_snapshot,
    persist_billing_stripe_raw_snapshot,
)
from .provider_state import (
    BillingOrderProviderUpdateResult,
    apply_billing_order_provider_update,
    apply_billing_subscription_provider_update,
    apply_subscription_checkout_success,
    extract_stripe_paid_amount,
    extract_stripe_paid_currency,
    is_stripe_checkout_paid,
    resolve_stripe_subscription_order_status,
)
from .queries import load_creator_billing_order, load_subscription_by_bid

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask import Flask


_BILLING_STATUS_BY_NATIVE_STATE = {
    NATIVE_PAYMENT_STATE_PAID: BILLING_ORDER_STATUS_PAID,
    NATIVE_PAYMENT_STATE_CANCELED: BILLING_ORDER_STATUS_CANCELED,
    NATIVE_PAYMENT_STATE_FAILED: BILLING_ORDER_STATUS_FAILED,
}


@dataclass(slots=True, frozen=True)
class ProviderReferenceReconcileResult:
    """Capture the result of reconciling a provider reference."""

    status: str
    creator_bid: str | None
    bill_order_bid: str | None
    provider_reference_id: str | None
    payment_provider: str | None

    def to_task_payload(self) -> dict[str, Any]:
        """Serialize this result for task processing."""
        return {
            "status": self.status,
            "creator_bid": self.creator_bid,
            "bill_order_bid": self.bill_order_bid,
            "provider_reference_id": self.provider_reference_id,
            "payment_provider": self.payment_provider,
        }

    def __getitem__(self, key: str) -> object:
        """Return a task-payload field by key."""
        return self.to_task_payload()[key]


_CREDIT_LEDGER_LOCK_TIMEOUT_SECONDS = 60


_CREDIT_LEDGER_LOCK_BLOCKING_TIMEOUT_SECONDS = 60


def _build_credit_ledger_lock_key(app: Flask, creator_bid: str) -> str:
    prefix = str(app.config.get("REDIS_KEY_PREFIX", "ai-shifu") or "ai-shifu").rstrip(
        ":"
    )
    scope = str(creator_bid or "").strip() or "unknown"
    return f"{prefix}:billing:credit-ledger:{scope}"


@contextmanager
def _credit_ledger_lock(app: Flask, creator_bid: str) -> Iterator[None]:
    """Serialize credit-ledger writes for a creator.

    Concurrent order syncs for the same creator (timeout scan vs renewal
    reconcile vs manual sync) otherwise both pass the ``existing_entry`` grant
    pre-check and then trip the ``(creator_bid, idempotency_key)`` unique key at
    commit, and contend on the same ``bill_orders`` row (seen in production as
    ``Lock wait timeout``). Serializing per creator lets the second caller re-run
    the pre-check inside the lock, find the first caller's committed grant, and
    take the idempotent repair path instead. Mirrors ``_usage_settlement_lock``
    in ``settlement.py``: on lock-backend failure it degrades to running without
    the lock rather than blocking the sync.
    """
    lock = cache_provider.cache.lock(
        _build_credit_ledger_lock_key(app, creator_bid),
        timeout=_CREDIT_LEDGER_LOCK_TIMEOUT_SECONDS,
        blocking_timeout=_CREDIT_LEDGER_LOCK_BLOCKING_TIMEOUT_SECONDS,
    )
    acquired = False
    try:
        if lock is not None:
            acquired = bool(lock.acquire(blocking=True))
    except Exception as exc:
        # Lock-backend failure (e.g. Redis outage): degrade to running without
        # the lock rather than crashing the order sync. The grant idempotency
        # pre-check and unique key still guard correctness.
        app.logger.warning(
            "credit-ledger lock acquire failed; running without lock: %s", exc
        )
    if lock is not None and not acquired:
        # Blocking timeout elapsed under contention: acquire() returned False.
        # Log so this fail-open path is observable rather than silent.
        app.logger.warning(
            "credit-ledger lock not acquired within timeout for %s; "
            "running without lock",
            _build_credit_ledger_lock_key(app, creator_bid),
        )
    try:
        yield
    finally:
        if acquired and lock is not None:
            try:
                lock.release()
            except Exception as exc:
                app.logger.warning("credit-ledger lock release failed: %s", exc)


def sync_billing_order(
    app: Flask,
    creator_bid: str,
    bill_order_bid: str,
    payload: dict[str, object],
) -> BillingOrderSyncResultDTO:
    """Synchronize billing order payment status with the provider."""
    # Non-idempotent provider calls plus a grant idempotency pre-check that
    # must see committed state; renewal deliberately calls this outside its
    # own units of work (see the NOTE in _sync_billing_renewal_order).
    require_transaction_owner("billing order sync", app)
    normalized_creator_bid = _normalize_bid(creator_bid)
    normalized_order_bid = _normalize_bid(bill_order_bid)
    session_id = _normalize_bid(payload.get("session_id"))

    # Hold a per-creator lock across the whole read-modify-commit so the grant
    # idempotency pre-check and the commit run in one critical section (see
    # _credit_ledger_lock).
    with (
        app_context_scope(app),
        _credit_ledger_lock(app, normalized_creator_bid),
        unit_of_work(),
    ):
        order = load_creator_billing_order(normalized_creator_bid, normalized_order_bid)
        if order is None:
            raise_error("server.order.orderNotFound")

        if int(order.status or 0) == BILLING_ORDER_STATUS_PENDING and (
            hydrate_legacy_billing_order_expires_at(order)
        ):
            db.session.add(order)

        if order.payment_provider == STRIPE_PROVIDER:
            order_update = _sync_stripe_order(app, order, session_id=session_id)
        elif is_legacy_pingxx_provider(order.payment_provider):
            order_update = _sync_legacy_pingxx_order(order)
        elif order.payment_provider in NATIVE_PAYMENT_PROVIDERS:
            order_update = _sync_native_order(app, order)
        else:
            raise_error("server.pay.payChannelNotSupport")

        # Applies to every order that is still pending and past its deadline,
        # so a top-up whose provider call failed (no provider reference, so the
        # sync leaves it pending) stops being picked up by every later scan.
        if expire_pending_billing_order_if_due(order):
            db.session.add(order)

        order_update.stage_after_state_changes(app, order)

        db.session.add(order)
        uow.on_commit(lambda: order_update.dispatch_after_commit(app))
        return _build_billing_order_sync_result(order)


def reconcile_billing_provider_reference(
    app: Flask,
    *,
    creator_bid: str = "",
    payment_provider: str = "",
    provider_reference_id: str = "",
    bill_order_bid: str = "",
    session_id: str = "",
) -> ProviderReferenceReconcileResult:
    """Reconcile a provider reference back into one billing order state."""
    normalized_creator_bid = _normalize_bid(creator_bid)
    normalized_payment_provider = _normalize_bid(payment_provider)
    normalized_provider_reference_id = _normalize_bid(provider_reference_id)
    normalized_bill_order_bid = _normalize_bid(bill_order_bid)
    normalized_session_id = _normalize_bid(session_id)

    with app.app_context():
        query = BillingOrder.query.filter(BillingOrder.deleted == 0)
        if normalized_creator_bid:
            query = query.filter(BillingOrder.creator_bid == normalized_creator_bid)
        if normalized_bill_order_bid:
            query = query.filter(
                BillingOrder.bill_order_bid == normalized_bill_order_bid
            )
        elif normalized_provider_reference_id:
            query = query.filter(
                BillingOrder.provider_reference_id == normalized_provider_reference_id
            )
        else:
            return ProviderReferenceReconcileResult(
                status="order_not_found",
                creator_bid=normalized_creator_bid or None,
                bill_order_bid=normalized_bill_order_bid or None,
                provider_reference_id=normalized_provider_reference_id or None,
                payment_provider=normalized_payment_provider or None,
            )
        if normalized_payment_provider:
            query = query.filter(
                BillingOrder.payment_provider == normalized_payment_provider
            )
        order = query.order_by(BillingOrder.id.desc()).first()
        if order is None:
            return ProviderReferenceReconcileResult(
                status="order_not_found",
                creator_bid=normalized_creator_bid or None,
                bill_order_bid=normalized_bill_order_bid or None,
                provider_reference_id=normalized_provider_reference_id or None,
                payment_provider=normalized_payment_provider or None,
            )

    sync_payload: dict[str, Any] = {}
    if order.payment_provider == STRIPE_PROVIDER:
        resolved_session_id = normalized_session_id or normalized_provider_reference_id
        if resolved_session_id:
            sync_payload["session_id"] = resolved_session_id

    payload = sync_billing_order(
        app,
        order.creator_bid,
        order.bill_order_bid,
        sync_payload,
    )
    return ProviderReferenceReconcileResult(
        status=payload.status,
        creator_bid=order.creator_bid,
        bill_order_bid=order.bill_order_bid,
        provider_reference_id=(
            normalized_provider_reference_id or order.provider_reference_id or None
        ),
        payment_provider=order.payment_provider,
    )


def _build_billing_order_sync_result(
    order: BillingOrder,
) -> BillingOrderSyncResultDTO:
    status_label = {
        BILLING_ORDER_STATUS_PENDING: "pending",
        BILLING_ORDER_STATUS_PAID: "paid",
        BILLING_ORDER_STATUS_FAILED: "failed",
        BILLING_ORDER_STATUS_CANCELED: "canceled",
        BILLING_ORDER_STATUS_TIMEOUT: "timeout",
        BILLING_ORDER_STATUS_REFUNDED: "refunded",
    }.get(int(order.status or 0))
    if not status_label:
        raise_error("server.order.orderStatusError")
    return BillingOrderSyncResultDTO(
        bill_order_bid=order.bill_order_bid,
        status=status_label,
        expires_at=order.expires_at,
        expires_in_seconds=calculate_billing_order_expires_in_seconds(order),
    )


def _sync_stripe_order(
    app: Flask,
    order: BillingOrder,
    *,
    session_id: str,
) -> BillingOrderProviderUpdateResult:
    stored_provider_reference = _normalize_bid(order.provider_reference_id)
    if session_id and session_id != stored_provider_reference:
        raise_error("server.order.orderStatusError")

    reference_type = _resolve_billing_order_provider_reference_type(order)
    if reference_type == "subscription":
        resolved_subscription_id = session_id or stored_provider_reference
        if not resolved_subscription_id:
            raise_error("server.order.orderNotFound")
        return _sync_stripe_subscription_order(
            app,
            order,
            subscription_id=resolved_subscription_id,
        )

    provider = get_payment_provider(STRIPE_PROVIDER)
    resolved_session_id = session_id or stored_provider_reference
    if not resolved_session_id:
        raise_error("server.order.orderNotFound")

    sync_result = provider.sync_reference(
        provider_reference=resolved_session_id,
        reference_type="checkout_session",
        app=app,
    )
    session = sync_result.provider_payload.get("checkout_session", {}) or {}
    intent = sync_result.provider_payload.get("payment_intent") or None
    _validate_stripe_checkout_evidence(
        app,
        order,
        expected_session_id=resolved_session_id,
        session=session,
        intent=intent,
    )
    target_status = BILLING_ORDER_STATUS_PENDING
    failure_code = ""
    failure_message = ""
    if is_stripe_checkout_paid(session, intent):
        target_status = BILLING_ORDER_STATUS_PAID
        paid_amount = extract_stripe_paid_amount(
            {"checkout_session": session, "payment_intent": intent or {}}
        )
        paid_currency = extract_stripe_paid_currency(
            {"checkout_session": session, "payment_intent": intent or {}}
        )
        expected_currency = str(order.currency or "").strip().upper()
        if paid_amount is None:
            target_status = BILLING_ORDER_STATUS_FAILED
            failure_code = "provider_amount_missing"
            failure_message = "Stripe checkout paid amount is missing"
        elif not paid_currency:
            target_status = BILLING_ORDER_STATUS_FAILED
            failure_code = "provider_currency_missing"
            failure_message = "Stripe checkout currency is missing"
        elif paid_amount != int(order.payable_amount or 0):
            target_status = BILLING_ORDER_STATUS_FAILED
            failure_code = "provider_amount_mismatch"
            failure_message = "Stripe checkout paid amount does not match billing order"
        elif paid_currency and expected_currency and paid_currency != expected_currency:
            target_status = BILLING_ORDER_STATUS_FAILED
            failure_code = "provider_currency_mismatch"
            failure_message = "Stripe checkout currency does not match billing order"
    elif session.get("status") == "expired":
        target_status = BILLING_ORDER_STATUS_TIMEOUT
        failure_code = "expired"
        failure_message = "Stripe checkout session expired"

    order_update = apply_billing_order_provider_update(
        order,
        provider=STRIPE_PROVIDER,
        event_type="manual_sync",
        source="sync",
        payload={
            "checkout_session": session,
            "payment_intent": intent or {},
        },
        provider_reference_id=str(session.get("id") or resolved_session_id),
        target_status=target_status,
        failure_code=failure_code,
        failure_message=failure_message,
    )
    receipt_url = ""
    charges = (intent or {}).get("charges", {}).get("data", []) if intent else []
    if charges:
        receipt_url = str(charges[0].get("receipt_url") or "")
    persist_billing_stripe_raw_snapshot(
        order,
        create_if_missing=False,
        metadata=session.get("metadata") or (intent or {}).get("metadata") or None,
        checkout_session_id=str(session.get("id") or resolved_session_id),
        checkout_object=session,
        payment_intent_id=str((intent or {}).get("id") or ""),
        payment_object=intent,
        latest_charge_id=str((intent or {}).get("latest_charge") or ""),
        receipt_url=receipt_url,
        payment_method=str((intent or {}).get("payment_method") or ""),
    )
    if order.subscription_bid and target_status == BILLING_ORDER_STATUS_PAID:
        subscription = load_subscription_by_bid(order.subscription_bid)
        if subscription is not None:
            apply_subscription_checkout_success(
                app,
                subscription,
                payload=session,
                provider=STRIPE_PROVIDER,
                event_type="manual_sync",
                source="sync",
            )
    return order_update


def _validate_stripe_checkout_evidence(
    app: Flask,
    order: BillingOrder,
    *,
    expected_session_id: str,
    session: dict[str, object],
    intent: dict[str, object] | None,
) -> None:
    actual_session_id = _normalize_bid(session.get("id"))
    if actual_session_id != _normalize_bid(expected_session_id):
        raise_error("server.order.orderStatusError")

    metadata_candidates = [
        payload.get("metadata")
        for payload in (session, intent or {})
        if isinstance(payload, dict)
    ]
    for candidate in metadata_candidates:
        if not isinstance(candidate, dict):
            continue
        for key, expected_value in (
            ("bill_order_bid", order.bill_order_bid),
            ("creator_bid", order.creator_bid),
            ("product_bid", order.product_bid),
        ):
            actual_value = _normalize_bid(candidate.get(key))
            if actual_value and actual_value != _normalize_bid(expected_value):
                raise_error("server.order.orderStatusError")
    metadata = next(
        (
            candidate
            for candidate in metadata_candidates
            if isinstance(candidate, dict) and candidate.get("bill_order_bid")
        ),
        None,
    )
    if metadata is None:
        # Stripe has attached nothing to match against. A payment-mode
        # session has no PaymentIntent until the buyer starts paying, and
        # sessions created before the provider began writing session metadata
        # carry none at all.
        if _is_unbound_unpaid_stripe_checkout(session, intent):
            app.logger.warning(
                "Accepted metadata-free unpaid Stripe Checkout Session for billing order: %s",
                order.bill_order_bid,
            )
            return
        raise_error("server.order.orderStatusError")

    if _normalize_bid(metadata.get("bill_order_bid")) != order.bill_order_bid:
        raise_error("server.order.orderStatusError")
    for key, expected_value in (
        ("creator_bid", order.creator_bid),
        ("product_bid", order.product_bid),
    ):
        actual_value = _normalize_bid(metadata.get(key))
        if actual_value and actual_value != _normalize_bid(expected_value):
            raise_error("server.order.orderStatusError")


def _is_unbound_unpaid_stripe_checkout(
    session: dict[str, object],
    intent: dict[str, object] | None,
) -> bool:
    """Accept an unpaid Session that carries nothing to match the order against.

    The session id has already been matched against the reference stored on
    the order, and every identity key either payload does carry has already
    been checked, so the only evidence still missing is proof of payment --
    which an unpaid session cannot produce. Waiting for Stripe to expire the
    session first would leave the order failing every scan for as long as
    Stripe keeps the session open: 24 hours by default, against a local
    deadline of 30 minutes.

    Expiring the order is not final. A payment that lands afterwards still
    moves it to paid through sync or webhook.
    """
    return not is_stripe_checkout_paid(session, intent)


def _resolve_billing_order_provider_reference_type(order: BillingOrder) -> str:
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    normalized_reference_type = _normalize_bid(
        metadata.get("provider_reference_type")
    ).lower()
    if normalized_reference_type:
        return normalized_reference_type
    if (
        order.payment_provider == STRIPE_PROVIDER
        and order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
    ):
        return "subscription"
    if order.payment_provider == STRIPE_PROVIDER:
        return "checkout_session"
    if order.payment_provider in NATIVE_PAYMENT_PROVIDERS:
        return "payment"
    return ""


def _sync_stripe_subscription_order(
    app: Flask,
    order: BillingOrder,
    *,
    subscription_id: str,
) -> BillingOrderProviderUpdateResult:
    provider = get_payment_provider(STRIPE_PROVIDER)
    sync_result = provider.sync_reference(
        provider_reference=subscription_id,
        reference_type="subscription",
        app=app,
    )
    subscription_payload = sync_result.provider_payload.get("subscription", {}) or {}
    target_status = resolve_stripe_subscription_order_status(
        order, subscription_payload
    )
    failure_code = ""
    failure_message = ""
    if target_status == BILLING_ORDER_STATUS_FAILED:
        failure_code = str(subscription_payload.get("status") or "subscription_sync")
        failure_message = "Stripe subscription sync indicates renewal is not paid yet"

    order_update = apply_billing_order_provider_update(
        order,
        provider=STRIPE_PROVIDER,
        event_type="manual_sync",
        source="sync",
        payload=subscription_payload,
        provider_reference_id=str(subscription_payload.get("id") or subscription_id),
        target_status=target_status,
        failure_code=failure_code,
        failure_message=failure_message,
    )
    persist_billing_stripe_raw_snapshot(
        order,
        create_if_missing=False,
        metadata=subscription_payload.get("metadata") or None,
    )
    if order.subscription_bid:
        subscription = load_subscription_by_bid(order.subscription_bid)
        if subscription is not None:
            apply_billing_subscription_provider_update(
                app,
                subscription,
                provider=STRIPE_PROVIDER,
                event_type="customer.subscription.updated",
                payload=subscription_payload,
                data_object=subscription_payload,
                source="sync",
            )
    return order_update


def _sync_legacy_pingxx_order(
    order: BillingOrder,
) -> BillingOrderProviderUpdateResult:
    """Leave a retired Ping++ order as it is, without calling Ping++.

    Nothing new can be learned from Ping++, so the stored provider payload and
    status stay untouched; the pending-order timeout scan expires the order.
    """
    return BillingOrderProviderUpdateResult(
        applied=False, previous_status=int(order.status or 0)
    )


def retire_legacy_pingxx_attempt(order: BillingOrder) -> None:
    """Close an unpaid Ping++ attempt locally so a new checkout can proceed.

    Ping++ is retired and its codes expired within 24 hours of creation, so
    there is no provider-side attempt left to close.
    """
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    metadata["invalidated_reason"] = "pingxx_retired"
    metadata["invalidated_at"] = to_utc_iso(now_utc())
    order.metadata_json = metadata
    # A timeout cannot become canceled through the generic status guard.
    order.status = BILLING_ORDER_STATUS_CANCELED
    order.updated_at = now_utc()
    db.session.add(order)


def _sync_native_order(
    app: Flask,
    order: BillingOrder,
) -> BillingOrderProviderUpdateResult:
    provider_name = _normalize_bid(order.payment_provider)
    if not order.provider_reference_id:
        # No native trade was ever created for this order, so
        # treat it as still unpaid instead of raising orderNotFound and let the
        # caller (e.g. the pending-order timeout scan) expire it normally.
        return apply_billing_order_provider_update(
            order,
            provider=provider_name,
            event_type="manual_sync",
            source="sync",
            payload={},
            provider_reference_id="",
            target_status=BILLING_ORDER_STATUS_PENDING,
        )

    provider = get_payment_provider(provider_name)
    sync_result = provider.sync_reference(
        provider_reference=order.provider_reference_id,
        reference_type="payment",
        app=app,
    )
    trade_payload = extract_native_trade_payload(sync_result.provider_payload)
    target_status = resolve_native_billing_order_status(
        provider_name,
        trade_payload,
    )
    raw_status = extract_native_trade_status(provider_name, trade_payload)
    failure_code = ""
    failure_message = ""
    if target_status == BILLING_ORDER_STATUS_PAID:
        # Same contract as the Stripe sync: a paid trade only completes the
        # order when the provider reports exactly the payable amount.
        paid_amount = extract_native_paid_amount(
            provider_name, sync_result.provider_payload or {}
        )
        if paid_amount is None:
            target_status = BILLING_ORDER_STATUS_FAILED
            failure_code = "provider_amount_missing"
            failure_message = "Native payment paid amount is missing"
        elif paid_amount != int(order.payable_amount or 0):
            target_status = BILLING_ORDER_STATUS_FAILED
            failure_code = "provider_amount_mismatch"
            failure_message = "Native payment paid amount does not match billing order"

    order_update = apply_billing_order_provider_update(
        order,
        provider=provider_name,
        event_type="manual_sync",
        source="sync",
        payload={"trade": trade_payload},
        provider_reference_id=str(
            trade_payload.get("out_trade_no") or order.provider_reference_id
        ),
        target_status=target_status,
        failure_code=failure_code,
        failure_message=failure_message,
    )
    persist_billing_native_raw_snapshot(
        order,
        create_if_missing=False,
        provider_attempt_id=str(
            trade_payload.get("out_trade_no") or order.provider_reference_id
        ),
        transaction_id=str(
            trade_payload.get("trade_no")
            or trade_payload.get("transaction_id")
            or sync_result.charge_id
            or ""
        ),
        raw_status=raw_status,
        raw_snapshot_status=RAW_SNAPSHOT_STATUS_BY_BILLING_STATUS.get(
            target_status or order.status,
            0,
        ),
        raw_response={"trade": trade_payload},
        metadata={"latest_source": "sync"},
    )
    if order.subscription_bid and target_status == BILLING_ORDER_STATUS_PAID:
        subscription = load_subscription_by_bid(order.subscription_bid)
        if subscription is not None:
            apply_subscription_checkout_success(
                app,
                subscription,
                payload=trade_payload,
                provider=provider_name,
                event_type="manual_sync",
                source="sync",
            )
    return order_update


def resolve_native_billing_order_status(
    provider: str,
    payload: dict[str, object],
) -> int | None:
    """Map a native provider payload to a billing order status, or None when it is not final."""
    return _BILLING_STATUS_BY_NATIVE_STATE.get(
        resolve_native_payment_state(provider, payload)
    )

"""Manual operator/admin billing plan grant helpers."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from flaskr.common.cache_provider import cache as redis
from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.common.native_payment_status import (
    NATIVE_PAYMENT_STATE_CANCELED,
    extract_native_trade_payload,
    resolve_native_payment_state,
)
from flaskr.service.user.models import UserInfo
from flaskr.util.datetime import now_utc, to_naive_utc, to_utc_iso
from flaskr.util.uuid import generate_id
from redis.exceptions import LockError

from .checkout import (
    load_subscription_for_checkout,
    subscription_checkout_lock_key,
)
from .consts import (
    BILLING_CHECKOUT_TYPE_ADMIN_MANUAL_PLAN_GRANT,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
)
from .credit_notifications import (
    stage_credit_granted_notification_for_order,
)
from .manual_records import build_manual_paid_order, build_manual_subscription
from .models import BillingOrder, BillingProduct, BillingSubscription
from .order_expiry import SUBSCRIPTION_CHECKOUT_ORDER_TYPES, is_billing_order_expired
from .paid_order_grants import (
    grant_paid_order_credits,
    void_reserved_subscription_grant_for_order,
)
from .payment_policy import (
    MANUAL_PROVIDER,
    NATIVE_PAYMENT_PROVIDERS,
    STRIPE_PROVIDER,
)
from .plan_placement import (
    PLAN_PLACEMENT_STACK,
    PLAN_PLACEMENT_START_NOW,
    PlanCycleUnavailableError,
    place_granted_plan,
    resolve_plan_stack_restriction,
)
from .plan_queue import (
    load_queued_plan_orders,
    rechain_queued_plan_orders,
    resolve_plan_queue_tail,
)
from .preorders import (
    PREORDER_STATE_VOIDED_ADMIN_ONLY,
    is_preorder_order,
)
from .primitives import normalize_bid as _normalize_bid
from .primitives import quantize_credit_amount
from .queries import (
    extract_resolved_order_cycle_end_at,
    extract_resolved_order_cycle_start_at,
    load_plan_product_by_bid,
)
from .wallets import load_primary_credit_bucket_by_category

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

_NOTIFICATION_EXTENSION_KEY = "admin_manual_plan_grant"
_NOTIFICATION_STATUS_TEMPLATE_PENDING = "template_pending"


@dataclass(slots=True, frozen=True)
class ManualPlanGrantResult:
    """Resolved state for one manual plan grant request."""

    user_bid: str
    product_bid: str
    product_code: str
    subscription_bid: str
    bill_order_bid: str
    current_period_start_at: datetime | None
    current_period_end_at: datetime | None
    notification_status: str
    effective_mode: Literal["after_current", "immediate"]
    reused_existing_request: bool = False


def _load_existing_manual_grant_order(
    *,
    user_bid: str,
    request_id: str,
) -> BillingOrder | None:
    idempotency_reference = _build_manual_grant_provider_reference(request_id)
    return (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == user_bid,
            BillingOrder.payment_provider == MANUAL_PROVIDER,
            BillingOrder.provider_reference_id == idempotency_reference,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
        )
        .order_by(BillingOrder.id.desc())
        .first()
    )


def _build_manual_grant_provider_reference(request_id: str) -> str:
    return f"admin-plan-grant:{request_id}"


def _build_notification_extension_payload(
    *,
    requested_at: datetime,
    operator_user_bid: str,
    grant_channel: str,
) -> dict[str, object]:
    return {
        "status": _NOTIFICATION_STATUS_TEMPLATE_PENDING,
        "requested_at": to_utc_iso(requested_at),
        "updated_at": to_utc_iso(requested_at),
        "operator_user_bid": operator_user_bid,
        "grant_channel": grant_channel,
    }


def _ensure_notification_extension_metadata(
    order: BillingOrder,
    *,
    requested_at: datetime,
    operator_user_bid: str,
    grant_channel: str,
) -> str:
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    extensions = metadata.get("notification_extensions")
    if not isinstance(extensions, dict):
        extensions = {}
    if not isinstance(extensions.get(_NOTIFICATION_EXTENSION_KEY), dict):
        extensions[_NOTIFICATION_EXTENSION_KEY] = _build_notification_extension_payload(
            requested_at=requested_at,
            operator_user_bid=operator_user_bid,
            grant_channel=grant_channel,
        )
    metadata["notification_extensions"] = extensions
    order.metadata_json = metadata
    return str(
        extensions[_NOTIFICATION_EXTENSION_KEY].get("status")
        or _NOTIFICATION_STATUS_TEMPLATE_PENDING
    ).strip()


def _checkout_can_settle(order: BillingOrder, now: datetime) -> bool:
    # A customer can still open a renewal reminder until its local deadline.
    if order.status == BILLING_ORDER_STATUS_PENDING and not is_billing_order_expired(
        order, now=now
    ):
        return True
    metadata = order.metadata_json or {}
    payload = metadata.get("latest_provider_payload") or {}
    reference = order.provider_reference_id
    if not reference:
        return bool(metadata.get("checkout") or payload)

    # Local timeout does not invalidate a provider session. Only trust
    # closure evidence for this attempt, never a previous checkout.
    if order.payment_provider == STRIPE_PROVIDER:
        session = payload.get("checkout_session") or {}
        return not (
            session.get("id") == reference
            and session.get("status") == "expired"
            and session.get("payment_status") == "unpaid"
            and not payload.get("payment_intent")
        )
    trade = extract_native_trade_payload(payload)
    return not (
        trade.get("out_trade_no") == reference
        and resolve_native_payment_state(order.payment_provider, trade)
        == NATIVE_PAYMENT_STATE_CANCELED
    )


def check_plan_payments(creator_bid: str, now: datetime) -> None:
    """Refuse a platform grant while a customer checkout can still settle."""
    query = BillingOrder.query.filter(
        BillingOrder.creator_bid == creator_bid,
        BillingOrder.deleted == 0,
        BillingOrder.payment_provider.in_((*NATIVE_PAYMENT_PROVIDERS, STRIPE_PROVIDER)),
        BillingOrder.order_type.in_(SUBSCRIPTION_CHECKOUT_ORDER_TYPES),
        (BillingOrder.status == BILLING_ORDER_STATUS_PENDING)
        | (
            (BillingOrder.status == BILLING_ORDER_STATUS_TIMEOUT)
            & (BillingOrder.failure_code == "timeout")
        ),
    )
    if any(
        _checkout_can_settle(order, now)
        for order in query.populate_existing().with_for_update().all()
    ):
        raise_error("server.billing.subscriptionCheckoutBusy")


def _grant_result(
    order: BillingOrder, product: BillingProduct | None, *, reused: bool
) -> ManualPlanGrantResult:
    # Replays must refer to the original period even after another renewal.
    metadata = order.metadata_json or {}
    extensions = metadata.get("notification_extensions") or {}
    extension = extensions.get(_NOTIFICATION_EXTENSION_KEY) or {}
    return ManualPlanGrantResult(
        user_bid=order.creator_bid,
        product_bid=order.product_bid,
        product_code=product.product_code if product else "",
        subscription_bid=order.subscription_bid,
        bill_order_bid=order.bill_order_bid,
        current_period_start_at=extract_resolved_order_cycle_start_at(metadata),
        current_period_end_at=extract_resolved_order_cycle_end_at(metadata),
        effective_mode="after_current" if is_preorder_order(order) else "immediate",
        notification_status=extension.get("status")
        or _NOTIFICATION_STATUS_TEMPLATE_PENDING,
        reused_existing_request=reused,
    )


def _is_platform_gift(order: BillingOrder) -> bool:
    """Tell whether the platform handed this plan out: an operator or the CLI."""
    metadata = order.metadata_json or {}
    return bool(
        metadata.get("admin_manual_plan_grant")
        or (
            metadata.get("manual_grant")
            and metadata.get("manual_grant_source") == "cli"
        )
    )


def void_manual_plan_preorders(
    app: Flask, *, creator_bid: str, cancellation_bid: str
) -> None:
    """Void operator and CLI gifts only when account cancellation is finalized."""
    subscriptions = (
        BillingSubscription.query.filter(
            BillingSubscription.creator_bid == creator_bid,
            BillingSubscription.deleted == 0,
            BillingSubscription.next_product_bid != "",
        )
        .populate_existing()
        .with_for_update()
    )
    for subscription in subscriptions:
        voided = False
        for order in load_queued_plan_orders(subscription):
            if (
                not is_preorder_order(order)
                or order.creator_bid != creator_bid
                or order.payment_provider != MANUAL_PROVIDER
                or order.paid_amount
                or order.payable_amount
                or not _is_platform_gift(order)
            ):
                continue
            if not void_reserved_subscription_grant_for_order(
                app, order, cancellation_bid=cancellation_bid
            ):
                raise_error("server.billing.manualPlanGrantRenewalConflict")
            order.status = BILLING_ORDER_STATUS_CANCELED
            order.metadata_json = {
                **order.metadata_json,
                "preorder_state": PREORDER_STATE_VOIDED_ADMIN_ONLY,
                "cancellation_bid": cancellation_bid,
            }
            order.updated_at = now_utc()
            voided = True
        if voided:
            # The plans that stay move up and the subscription names the next.
            db.session.flush()
            rechain_queued_plan_orders(app, subscription)


def has_reserved_plan_credits(creator_bid: str) -> bool:
    """Tell whether a plan of the creator still holds reserved credits."""
    bucket = load_primary_credit_bucket_by_category(
        creator_bid, bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION
    )
    return bool(bucket and bucket.reserved_credits > 0)


def load_manual_plan_grant_options(
    subscription: BillingSubscription | None,
    *,
    creator_bid: str,
) -> tuple[
    BillingProduct | None,
    Literal["provider_managed", "immediate_only", "renewal_pending"] | None,
]:
    """Return the current product and account restrictions shared by preview and submit.

    A self-managed subscription takes a granted plan either way: on top of the
    running plan, or behind everything already held. ``provider_managed``
    refuses both because the payment provider owns the cycle. ``immediate_only``
    refuses a plan that waits: the subscription ends with its running period.
    """
    if subscription is None:
        # Starting a new subscription would strand the reserved plan on
        # the one that ended. A running subscription can still stack plans.
        if has_reserved_plan_credits(creator_bid):
            return None, "renewal_pending"
        return None, None
    product = load_plan_product_by_bid(subscription.product_bid)
    return product, resolve_plan_stack_restriction(subscription, product)


def load_manual_plan_grant_deferred_start(
    subscription: BillingSubscription | None,
) -> datetime | None:
    """Return when a plan granted behind the current ones would start."""
    return resolve_plan_queue_tail(subscription)


def grant_manual_plan_to_user(
    app: Flask,
    *,
    user_bid: str,
    product_bid: str,
    operator_user_bid: str,
    request_id: str,
    effective_mode: Literal["after_current", "immediate"],
    note: str = "",
    verify_preview: bool = False,
    expected_deferred_start_at: datetime | None = None,
    verify_running_period: bool = False,
    expected_running_period_end_at: datetime | None = None,
    grant_channel: str = "operator_user_management",
) -> ManualPlanGrantResult:
    """Grant a plan immediately or make one free preorder for the next cycle."""
    with app_context_scope(app):
        normalized_user_bid = _normalize_bid(user_bid)
        normalized_product_bid = _normalize_bid(product_bid)
        normalized_operator_user_bid = _normalize_bid(operator_user_bid)
        normalized_request_id = _normalize_bid(request_id)
        normalized_note = str(note or "").strip()

        if not normalized_user_bid:
            raise_param_error("user_bid")
        if not normalized_product_bid:
            raise_param_error("product_bid")
        if not normalized_operator_user_bid:
            raise_param_error("operator_user_bid")
        if not normalized_request_id:
            raise_param_error("request_id")
        if len(normalized_note) > 255:
            raise_param_error("note")

        if effective_mode not in {"immediate", "after_current"}:
            raise_param_error("effective_mode")

        grant_lock = redis.lock(
            subscription_checkout_lock_key(app, normalized_user_bid),
            timeout=30,
            blocking_timeout=5,
        )
        if not grant_lock.acquire(blocking=True):
            raise_error("server.billing.manualPlanGrantBusy")

        try:
            with unit_of_work():
                # First grants also need a stable row to lock before replay checks.
                account = UserInfo.query.filter_by(
                    user_bid=normalized_user_bid, deleted=0
                )
                if account.with_entities(UserInfo.id).with_for_update().first() is None:
                    raise_error("server.user.userNotFound")
                existing_order = _load_existing_manual_grant_order(
                    user_bid=normalized_user_bid,
                    request_id=normalized_request_id,
                )
                if existing_order is not None:
                    return _grant_result(
                        existing_order,
                        load_plan_product_by_bid(existing_order.product_bid),
                        reused=True,
                    )

                product = load_plan_product_by_bid(
                    normalized_product_bid, active_only=True
                )
                if product is None:
                    raise_param_error("product_bid")
                if quantize_credit_amount(product.credit_amount) <= 0:
                    raise_error("server.billing.manualPlanGrantFailed")

                subscription = load_subscription_for_checkout(
                    normalized_user_bid,
                    due_preorder_error="server.billing.manualPlanGrantRenewalConflict",
                )
                boundary = subscription.current_period_end_at if subscription else None
                # A reward can move the queue tail without changing the
                # previewed expiry of a grant that starts immediately.
                if effective_mode == "after_current" and verify_preview:
                    expected = expected_deferred_start_at
                    actual = load_manual_plan_grant_deferred_start(subscription)
                elif effective_mode == "immediate" and verify_running_period:
                    expected = expected_running_period_end_at
                    actual = boundary
                else:
                    # Older clients may omit the relevant preview entirely.
                    expected = actual = None
                if actual != (to_naive_utc(expected) if expected is not None else None):
                    raise_error("server.billing.manualPlanGrantTimingChanged")

                granted_at = now_utc()
                current_product, restriction = load_manual_plan_grant_options(
                    subscription, creator_bid=normalized_user_bid
                )
                if restriction == "provider_managed":
                    raise_error("server.billing.adminPlanGrantProviderManagedConflict")
                check_plan_payments(normalized_user_bid, granted_at)
                if restriction == "renewal_pending":
                    raise_error("server.billing.manualPlanGrantRenewalConflict")

                subscription_metadata = {
                    "admin_manual_plan_grant": True,
                    "grant_channel": grant_channel,
                    "operator_user_bid": normalized_operator_user_bid,
                    "request_id": normalized_request_id,
                }
                if normalized_note:
                    subscription_metadata["note"] = normalized_note

                try:
                    placement = place_granted_plan(
                        subscription,
                        current_product,
                        product,
                        kind=(
                            PLAN_PLACEMENT_STACK
                            if effective_mode == "after_current"
                            else PLAN_PLACEMENT_START_NOW
                        ),
                        now=granted_at,
                    )
                except PlanCycleUnavailableError:
                    raise_error("server.billing.manualPlanGrantFailed")
                order_type = placement.order_type
                if placement.is_stacked:
                    order_metadata = placement.preorder_metadata(
                        subscription, checkout_started=False
                    )
                else:
                    if subscription is None:
                        subscription = build_manual_subscription(
                            subscription_bid=generate_id(app),
                            creator_bid=normalized_user_bid,
                            product_bid=product.product_bid,
                            period_start_at=placement.cycle_start_at,
                            period_end_at=placement.cycle_end_at,
                            metadata_json=subscription_metadata,
                        )
                    else:
                        subscription.metadata_json = {
                            **(subscription.metadata_json or {}),
                            **subscription_metadata,
                        }
                        subscription.updated_at = granted_at
                    order_metadata = {
                        BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_ADMIN_MANUAL_PLAN_GRANT,
                        **placement.cycle_metadata(),
                    }

                db.session.add(subscription)
                db.session.flush()
                order = build_manual_paid_order(
                    bill_order_bid=generate_id(app),
                    creator_bid=normalized_user_bid,
                    order_type=order_type,
                    product_bid=product.product_bid,
                    subscription_bid=subscription.subscription_bid,
                    currency=product.currency,
                    provider_reference_id=_build_manual_grant_provider_reference(
                        normalized_request_id
                    ),
                    paid_at=granted_at,
                    metadata_json={**subscription_metadata, **order_metadata},
                )
                _ensure_notification_extension_metadata(
                    order,
                    requested_at=granted_at,
                    operator_user_bid=normalized_operator_user_bid,
                    grant_channel=grant_channel,
                )

                db.session.add(order)
                db.session.flush()

                if not grant_paid_order_credits(app, order):
                    raise_error("server.billing.manualPlanGrantFailed")
                if boundary and boundary <= now_utc():
                    # The period expired during the write. Roll back and retry
                    # against the new state instead of releasing credits early.
                    raise_error("server.billing.manualPlanGrantBusy")
                if not is_preorder_order(order):
                    stage_credit_granted_notification_for_order(
                        app,
                        creator_bid=order.creator_bid,
                        bill_order_bid=order.bill_order_bid,
                        commit=False,
                        enqueue=True,
                    )

                return _grant_result(order, product, reused=False)
        finally:
            with contextlib.suppress(LockError):
                grant_lock.release()

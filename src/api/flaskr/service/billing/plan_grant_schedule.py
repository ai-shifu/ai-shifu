"""Schedule operator plans without reserving a renewal cycle or wallet credits."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.common.models import raise_error
from flaskr.service.common.native_payment_status import (
    NATIVE_PAYMENT_STATE_CANCELED,
    extract_native_trade_payload,
    resolve_native_payment_state,
)
from flaskr.service.user.models import UserInfo

from .consts import (
    BILLING_ORDER_STATUS_INIT,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_PRODUCT_STATUS_ACTIVE,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
    BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
)
from .credit_mutations import reserved_grant_state
from .cycles import calculate_self_managed_billing_cycle_end_after_boundary
from .models import BillingOrder, BillingRenewalEvent
from .order_expiry import SUBSCRIPTION_CHECKOUT_ORDER_TYPES, is_billing_order_expired
from .payment_policy import MANUAL_PROVIDER, NATIVE_PAYMENT_PROVIDERS, STRIPE_PROVIDER
from .preorders import is_active_preorder_order, is_preorder_order
from .primitives import quantize_credit_amount
from .queries import (
    extract_resolved_order_cycle_end_at,
    extract_resolved_order_cycle_start_at,
    load_ledger_entry_by_idempotency_key,
    load_plan_product_by_bid,
)
from .renewal_event_transitions import upsert_subscription_renewal_event
from .wallets import load_primary_credit_bucket_by_category

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

    from .models import BillingProduct, BillingSubscription


def lock_plan_grant_account(creator_bid: str) -> bool:
    """Lock a stable row shared by grants and their workers, including first grants."""
    account = UserInfo.query.filter_by(user_bid=creator_bid, deleted=0)
    return account.with_entities(UserInfo.id).with_for_update().first() is not None


def pending_plan_grants(creator_bid: str, *, for_update: bool) -> list[BillingOrder]:
    """Read unissued gifts in request order across subscription replacements."""
    query = BillingOrder.query.filter_by(
        deleted=0,
        creator_bid=creator_bid,
        payment_provider=MANUAL_PROVIDER,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        status=BILLING_ORDER_STATUS_INIT,
    ).order_by(BillingOrder.id.asc())
    if for_update:
        query = query.populate_existing().with_for_update()
    return [
        order
        for order in query.all()
        if (order.metadata_json or {}).get("admin_manual_plan_grant") is True
    ]


def schedule_plan_grant(
    app: Flask, subscription: BillingSubscription, *, only_if_pending: bool = False
) -> None:
    """Wake once at the next actual boundary, regardless of the queue length."""
    if only_if_pending:
        # Move only an existing wake-up when a paid period changes.
        pending = BillingRenewalEvent.query.filter_by(
            deleted=0,
            subscription_bid=subscription.subscription_bid,
            event_type=BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
            status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
        ).first()
        if (
            pending is None
            or pending.scheduled_at == subscription.current_period_end_at
        ):
            return
    upsert_subscription_renewal_event(
        app,
        subscription,
        event_type=BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
        scheduled_at=subscription.current_period_end_at,
    )


def has_overdue_plan_grant(creator_bid: str, *, as_of: datetime) -> bool:
    """Protect the gap between a plan ending and its gift worker committing."""
    query = BillingRenewalEvent.query.filter_by(
        creator_bid=creator_bid,
        deleted=0,
        event_type=BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
    ).filter(
        BillingRenewalEvent.scheduled_at <= as_of,
        BillingRenewalEvent.status.in_(
            (
                BILLING_RENEWAL_EVENT_STATUS_PENDING,
                BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
            )
        ),
    )
    return query.with_for_update().first() is not None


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


def has_unsettled_plan_payment(
    creator_bid: str, *, now: datetime, at_boundary: bool
) -> bool:
    """Defer issuance if a customer checkout or reserved renewal could still settle."""
    if at_boundary:
        bucket = load_primary_credit_bucket_by_category(
            creator_bid, bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION
        )
        if bucket and bucket.reserved_credits > 0:
            return True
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
    return any(
        _checkout_can_settle(order, now)
        for order in query.populate_existing().with_for_update().all()
    )


def eligible_plan_grant_end(
    product: BillingProduct | None, start: datetime
) -> datetime | None:
    """Use the same catalog rules for gift previews and issuance."""
    if (
        product is None
        or product.status != BILLING_PRODUCT_STATUS_ACTIVE
        or quantize_credit_amount(product.credit_amount) <= 0
    ):
        return None
    return calculate_self_managed_billing_cycle_end_after_boundary(
        product, cycle_boundary_at=start
    )


def _preorder_cycle_end(order: BillingOrder, start: datetime) -> datetime:
    product = load_plan_product_by_bid(order.product_bid)
    if product is None:
        raise_error("server.billing.manualPlanGrantFailed")
    end = calculate_self_managed_billing_cycle_end_after_boundary(
        product, cycle_boundary_at=start
    )
    if end is None:
        raise_error("server.billing.manualPlanGrantFailed")
    return end


def _paid_plan_end(
    subscription: BillingSubscription, *, for_update: bool
) -> tuple[datetime, bool]:
    """Find the last paid period without changing orders or credit windows."""
    boundary = subscription.current_period_end_at
    fixed_renewal = False
    query = BillingOrder.query.filter_by(
        deleted=0,
        creator_bid=subscription.creator_bid,
        subscription_bid=subscription.subscription_bid,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        status=BILLING_ORDER_STATUS_PAID,
    )
    if for_update:
        query = query.populate_existing().with_for_update()
    for order in query.all():
        preorder = is_active_preorder_order(order)
        if is_preorder_order(order) and not preorder:
            continue
        start = extract_resolved_order_cycle_start_at(order.metadata_json)
        end = extract_resolved_order_cycle_end_at(order.metadata_json)
        if not preorder and (end is None or end <= subscription.current_period_end_at):
            continue
        if for_update:
            entry = load_ledger_entry_by_idempotency_key(
                order.creator_bid, f"grant:{order.bill_order_bid}"
            )
            if (
                entry is None
                or reserved_grant_state(entry) != "reserved"
                or entry.consumable_from != start
                or entry.expires_at != end
            ):
                raise_error("server.billing.manualPlanGrantLedgerConflict")
        # The existing worker realigns paid preorders to a replacement
        # period. Regular renewals and rewards have a fixed start instead.
        if preorder:
            end = _preorder_cycle_end(order, subscription.current_period_end_at)
        else:
            fixed_renewal = True
        boundary = max(boundary, end)
    return boundary, fixed_renewal


def project_plan_grant(
    subscription: BillingSubscription | None,
    *,
    for_update: bool = False,
    before_order: BillingOrder | None = None,
) -> tuple[datetime | None, bool]:
    """Project queued gifts in FIFO order after customer and referral periods."""
    if subscription is None or subscription.current_period_end_at is None:
        return None, False
    boundary, fixed_renewal = _paid_plan_end(subscription, for_update=for_update)
    for order in pending_plan_grants(subscription.creator_bid, for_update=for_update):
        if before_order is not None and order.id >= before_order.id:
            break
        product = load_plan_product_by_bid(order.product_bid)
        boundary = eligible_plan_grant_end(product, boundary) or boundary
    return boundary, fixed_renewal


def next_plan_grant_start(
    subscription: BillingSubscription | None,
    *,
    before_order: BillingOrder | None = None,
) -> datetime | None:
    """Estimate activation without taking payment locks or changing any rows."""
    return project_plan_grant(subscription, before_order=before_order)[0]

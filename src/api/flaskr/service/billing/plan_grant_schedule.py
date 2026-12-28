"""Keep manually granted plan periods behind committed subscription cycles."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.common.models import raise_error
from flaskr.util.datetime import to_utc_iso

from .consts import (
    ACTIVE_SUBSCRIPTION_STATUSES,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
)
from .credit_mutations import reserved_grant_state
from .cycles import calculate_self_managed_billing_cycle_end_after_boundary
from .models import BillingOrder, BillingProduct, BillingSubscription, CreditLedgerEntry
from .preorders import is_active_preorder_order, is_preorder_order
from .queries import (
    extract_resolved_order_cycle_end_at,
    extract_resolved_order_cycle_start_at,
)

if TYPE_CHECKING:
    from datetime import datetime


def is_operator_plan_renewal(order: BillingOrder | None) -> bool:
    """Identify a zero-charge plan issued for a future cycle by an operator."""
    return bool(
        order is not None
        and order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        and order.status == BILLING_ORDER_STATUS_PAID
        and order.payment_provider == "manual"
        and isinstance(order.metadata_json, dict)
        and order.metadata_json.get("admin_manual_plan_grant") is True
    )


def next_plan_grant_start(
    subscription: BillingSubscription | None, *, for_update: bool = False
) -> datetime | None:
    """Append operator and referral grants to the same contiguous paid queue."""
    if subscription is None or subscription.current_period_end_at is None:
        return None
    boundary = subscription.current_period_end_at
    query = BillingOrder.query.filter_by(
        deleted=0,
        creator_bid=subscription.creator_bid,
        subscription_bid=subscription.subscription_bid,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        status=BILLING_ORDER_STATUS_PAID,
    )
    if for_update:
        query = query.populate_existing().with_for_update()
    periods = {}
    overlapping = set()
    for order in query.all():
        if is_preorder_order(order) and not is_active_preorder_order(order):
            continue
        start = extract_resolved_order_cycle_start_at(order.metadata_json)
        end = extract_resolved_order_cycle_end_at(order.metadata_json)
        if start is not None and end is not None and end > start:
            if start in periods:
                overlapping.add(start)
            periods[start] = end
    while boundary in periods:
        if boundary in overlapping:
            # Legacy referrals can share a start with a prepaid renewal.
            # The worker can only use one product window per boundary.
            # Preview a serial queue, then save it under the grant lock.
            return reschedule_reserved_plans(
                subscription,
                boundary=subscription.current_period_end_at,
                source_order=None,
                persist=for_update,
            )
        boundary = periods[boundary]
    return boundary


def has_overdue_plan_grant(creator_bid: str, *, as_of: datetime) -> bool:
    """Protect a due cycle while its expiry worker is still catching up."""
    return load_overdue_plan_subscription(creator_bid, as_of=as_of) is not None


def load_overdue_plan_subscription(
    creator_bid: str, *, as_of: datetime
) -> BillingSubscription | None:
    """Lock the subscription waiting for its next reserved cycle to activate."""
    entries = (
        CreditLedgerEntry.query.join(
            BillingOrder, BillingOrder.bill_order_bid == CreditLedgerEntry.source_bid
        )
        .join(
            BillingSubscription,
            BillingSubscription.subscription_bid == BillingOrder.subscription_bid,
        )
        .filter(
            BillingSubscription.creator_bid == creator_bid,
            BillingSubscription.deleted == 0,
            BillingSubscription.status.in_(ACTIVE_SUBSCRIPTION_STATUSES),
            BillingSubscription.current_period_end_at <= as_of,
            BillingOrder.deleted == 0,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            CreditLedgerEntry.deleted == 0,
            CreditLedgerEntry.creator_bid == creator_bid,
            CreditLedgerEntry.consumable_from
            == BillingSubscription.current_period_end_at,
        )
        .with_entities(BillingSubscription, CreditLedgerEntry)
        .order_by(
            BillingSubscription.current_period_end_at.desc(),
            BillingSubscription.id.desc(),
        )
        .with_for_update()
        .all()
    )
    for subscription, entry in entries:
        if reserved_grant_state(entry) == "reserved":
            return subscription
    return None


def _rescheduled_end(
    order: BillingOrder, product: BillingProduct, boundary: datetime
) -> datetime | None:
    # A stored reward can have a custom term. Preserve that duration while
    # keeping calendar-year plans anchored correctly across leap years.
    if order.payment_provider == "manual":
        start = extract_resolved_order_cycle_start_at(order.metadata_json)
        end = extract_resolved_order_cycle_end_at(order.metadata_json)
        if (
            start is not None
            and end is not None
            and end > start
            and end
            != calculate_self_managed_billing_cycle_end_after_boundary(
                product, cycle_boundary_at=start
            )
        ):
            return boundary + (end - start)
    return calculate_self_managed_billing_cycle_end_after_boundary(
        product, cycle_boundary_at=boundary
    )


def reschedule_reserved_plans(
    subscription: BillingSubscription,
    *,
    boundary: datetime,
    source_order: BillingOrder | None,
    persist: bool = True,
) -> datetime:
    """Project or save consecutive reservations with paid preorders first."""
    # The active and reserved amounts share a wallet bucket. Only unconsumed
    # grant entries identify which individual orders can still be moved.
    query = (
        BillingOrder.query.join(
            CreditLedgerEntry,
            (CreditLedgerEntry.source_bid == BillingOrder.bill_order_bid)
            & (CreditLedgerEntry.creator_bid == BillingOrder.creator_bid),
        )
        .filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == subscription.creator_bid,
            BillingOrder.subscription_bid == subscription.subscription_bid,
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
            CreditLedgerEntry.deleted == 0,
        )
        .with_entities(BillingOrder, CreditLedgerEntry)
        .order_by(CreditLedgerEntry.consumable_from.asc(), BillingOrder.id.asc())
    )
    if source_order is not None:
        query = query.filter(BillingOrder.bill_order_bid != source_order.bill_order_bid)
    if persist:
        query = query.with_for_update()
    pending: dict[str, tuple[BillingOrder, list[CreditLedgerEntry]]] = {}
    for order, entry in query.all():
        if reserved_grant_state(entry) != "reserved":
            continue
        if order.payment_provider != "manual" and not is_active_preorder_order(order):
            continue
        pending.setdefault(order.bill_order_bid, (order, []))[1].append(entry)
    operator_change = source_order is None or (
        isinstance(source_order.metadata_json, dict)
        and source_order.metadata_json.get("admin_manual_plan_grant") is True
    )
    if not pending or not (
        operator_change
        or any(is_operator_plan_renewal(order) for order, _ in pending.values())
    ):
        return boundary

    product_bids = {order.product_bid for order, _ in pending.values()}
    products = {
        product.product_bid: product
        for product in BillingProduct.query.filter(
            BillingProduct.deleted == 0,
            BillingProduct.product_bid.in_(product_bids),
        ).all()
    }
    for order, entries in sorted(
        pending.values(), key=lambda item: not is_active_preorder_order(item[0])
    ):
        product = products.get(order.product_bid)
        if product is None:
            raise_error("server.billing.manualPlanGrantFailed")
        end = _rescheduled_end(order, product, boundary)
        if end is None or end <= boundary:
            raise_error("server.billing.manualPlanGrantFailed")
        if not persist:
            boundary = end
            continue
        metadata = dict(order.metadata_json or {})
        metadata["renewal_cycle_start_at"] = to_utc_iso(boundary)
        metadata["renewal_cycle_end_at"] = to_utc_iso(end)
        if is_active_preorder_order(order):
            metadata["preorder_effective_at"] = to_utc_iso(boundary)
            subscription.next_product_bid = order.product_bid
        order.metadata_json = metadata
        for entry in entries:
            entry.consumable_from = boundary
            entry.expires_at = end
            entry.metadata_json = {
                **(entry.metadata_json or {}),
                "reserved_until": to_utc_iso(boundary),
            }
        boundary = end
    return boundary


def has_reserved_operator_plan(subscription_bid: str) -> bool:
    """Check every queued operator cycle before handing renewals to Stripe."""
    rows = (
        BillingOrder.query.join(
            CreditLedgerEntry,
            (CreditLedgerEntry.source_bid == BillingOrder.bill_order_bid)
            & (CreditLedgerEntry.creator_bid == BillingOrder.creator_bid),
        )
        .filter(
            BillingOrder.deleted == 0,
            BillingOrder.subscription_bid == subscription_bid,
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
            BillingOrder.payment_provider == "manual",
            CreditLedgerEntry.deleted == 0,
        )
        .with_entities(BillingOrder, CreditLedgerEntry)
        .populate_existing()
        .with_for_update()
        .all()
    )
    return any(
        is_operator_plan_renewal(order) and reserved_grant_state(entry) == "reserved"
        for order, entry in rows
    )

"""Order the plans a creator holds beyond the running one.

A plan that starts after the running one is a paid renewal order whose credits
stay reserved until its cycle begins. Whatever placed it there (a purchase, an
operator grant, a referral reward or an early renewal), those orders form one
queue per self-managed subscription: each starts where the one before it ends.

Stacking a plan appends it to the queue. Overlapping a plan replaces the
running period, and the queue then moves behind the new period end.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from flaskr.dao import db
from flaskr.util.datetime import now_utc, to_utc_iso

from .consts import (
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    CREDIT_SOURCE_TYPE_CAMPAIGN_BONUS,
)
from .credit_mutations import reserved_grant_state
from .cycles import calculate_self_managed_billing_cycle_end_after_boundary
from .models import BillingOrder, CreditLedgerEntry
from .preorders import (
    PREORDER_STATE_PENDING_EFFECTIVE,
    SUBSCRIPTION_PREORDER_ORDER_BID_KEY,
    clear_subscription_preorder_metadata,
    discard_deferred_plan_change,
    is_preorder_order,
    mark_subscription_preorder_pending,
    preorder_state,
)
from .primitives import normalize_bid as _normalize_bid
from .primitives import normalize_json_object as _normalize_json_object
from .queries import (
    extract_order_metadata_datetime,
    load_billing_product_by_bid,
    load_credit_bucket_by_bid,
)
from .reserved_renewal_activation import (
    load_campaign_bonus_ledger_entry_for_order,
    load_grant_ledger_entry_for_order,
)
from .subscriptions import (
    is_self_managed_billing_provider,
    sync_subscription_lifecycle_events,
)

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

    from .models import BillingProduct, BillingSubscription


@dataclass(slots=True, frozen=True)
class QueuedPlanWindow:
    """The cycle a queued plan order holds in its subscription queue."""

    order: BillingOrder
    start_at: datetime
    end_at: datetime


def _stored_cycle_window(
    order: BillingOrder,
) -> tuple[datetime | None, datetime | None]:
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    return (
        extract_order_metadata_datetime(
            metadata, BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY
        ),
        extract_order_metadata_datetime(
            metadata, BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY
        ),
    )


def _named_next_order_bid(subscription: BillingSubscription) -> str:
    metadata = (
        subscription.metadata_json
        if isinstance(subscription.metadata_json, dict)
        else {}
    )
    return _normalize_bid(metadata.get(SUBSCRIPTION_PREORDER_ORDER_BID_KEY))


def _may_wait_in_queue(order: BillingOrder) -> bool:
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    # An order with an applied cycle has already been moved onto the timeline.
    if extract_order_metadata_datetime(metadata, "applied_cycle_start_at") is not None:
        return False
    if _stored_cycle_window(order)[0] is None:
        return False
    return (
        not is_preorder_order(order)
        or preorder_state(order) == PREORDER_STATE_PENDING_EFFECTIVE
    )


def names_another_waiting_plan(
    subscription: BillingSubscription,
    order: BillingOrder,
) -> bool:
    """Tell whether the subscription names a different order that still waits.

    A newly paid plan must not take the next-plan pointer from such an order:
    an order without a credit entry waits only because it is named, and would
    leave the queue without ever starting.
    """
    named_order_bid = _named_next_order_bid(subscription)
    if not named_order_bid or named_order_bid == _normalize_bid(order.bill_order_bid):
        return False
    named_order = BillingOrder.query.filter(
        BillingOrder.deleted == 0,
        BillingOrder.creator_bid == subscription.creator_bid,
        BillingOrder.subscription_bid == _normalize_bid(subscription.subscription_bid),
        BillingOrder.bill_order_bid == named_order_bid,
        BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        BillingOrder.status == BILLING_ORDER_STATUS_PAID,
    ).first()
    return named_order is not None and _may_wait_in_queue(named_order)


def waits_behind_another_plan(
    subscription: BillingSubscription,
    order: BillingOrder,
) -> bool:
    """Tell whether the order waits in the queue behind a plan that starts first.

    The queue is read as the period-end event reads it, so the head here is
    the plan that event starts.
    """
    order_bid = _normalize_bid(order.bill_order_bid)
    queued_bids = [
        _normalize_bid(window.order.bill_order_bid)
        for window in resolve_queued_plan_windows(subscription)
    ]
    return order_bid in queued_bids and queued_bids[0] != order_bid


def load_queued_plan_orders(subscription: BillingSubscription) -> list[BillingOrder]:
    """Load the paid plan orders that wait behind the running period, in order.

    An order waits while its credits are still reserved. An activated, absorbed
    or voided order has left the queue. The order the subscription names as
    its next plan also waits when it holds no credit entry at all: a preorder
    paid under older rules may have none, and it still starts at its boundary.
    Only that one named order is taken without reserved credits, so no other
    old order can enter the queue.
    """
    subscription_bid = _normalize_bid(subscription.subscription_bid)
    if not subscription_bid:
        return []
    named_order_bid = _named_next_order_bid(subscription)

    candidates = [
        row
        for row in BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == subscription.creator_bid,
            BillingOrder.subscription_bid == subscription_bid,
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
        )
        .order_by(BillingOrder.id.asc())
        .all()
        if _may_wait_in_queue(row)
    ]
    if not candidates:
        return []

    grant_keys = [f"grant:{row.bill_order_bid}" for row in candidates]
    grant_state_by_key: dict[str, str] = {}
    grant_id_by_key: dict[str, int] = {}
    for entry in (
        CreditLedgerEntry.query.filter(
            CreditLedgerEntry.deleted == 0,
            CreditLedgerEntry.creator_bid == subscription.creator_bid,
            CreditLedgerEntry.idempotency_key.in_(grant_keys),
        )
        .order_by(CreditLedgerEntry.id.asc())
        .all()
    ):
        grant_state_by_key[entry.idempotency_key] = reserved_grant_state(entry)
        grant_id_by_key[entry.idempotency_key] = int(entry.id or 0)

    queued = [
        row
        for row in candidates
        if grant_state_by_key.get(f"grant:{row.bill_order_bid}") == "reserved"
        or (
            f"grant:{row.bill_order_bid}" not in grant_state_by_key
            and named_order_bid
            and _normalize_bid(row.bill_order_bid) == named_order_bid
        )
    ]
    # A plan joins the queue when its credits are reserved, and plans keep
    # the order they joined in. The cycle start stored on an order is not
    # used: a checkout stores the tail it was quoted, and plans that joined
    # before it was paid must not be pushed back. The named order without a
    # credit entry was the next plan before the queue existed and goes first.
    # It keeps that place when its credits are issued later, which gives it
    # a newer ledger entry than the plans behind it: the named order that is
    # older than every other waiting order is the head.
    oldest_order_id = min((row.id or 0 for row in queued), default=0)

    def joined_at(row: BillingOrder) -> tuple[int, int]:
        order_id = row.id or 0
        if (
            order_id == oldest_order_id
            and _normalize_bid(row.bill_order_bid) == named_order_bid
        ):
            return 0, order_id
        return grant_id_by_key.get(f"grant:{row.bill_order_bid}", 0), order_id

    queued.sort(key=joined_at)
    return queued


def has_waiting_plan(subscription: BillingSubscription) -> bool:
    """Return whether Stripe taking over the cycle would strand a queued plan."""
    return is_self_managed_billing_provider(subscription.billing_provider) and bool(
        load_queued_plan_orders(subscription)
    )


def _cycle_end_after(
    order: BillingOrder,
    product: BillingProduct | None,
    start_at: datetime,
) -> datetime | None:
    stored_start_at, stored_end_at = _stored_cycle_window(order)
    has_stored_window = (
        stored_start_at is not None
        and stored_end_at is not None
        and stored_end_at > stored_start_at
    )
    if has_stored_window and stored_start_at == start_at:
        # The order already sits here: its window stands as it was sold.
        return stored_end_at

    end_at = None
    if product is not None:
        end_at = calculate_self_managed_billing_cycle_end_after_boundary(
            product,
            cycle_boundary_at=start_at,
        )
    if end_at is None or end_at <= start_at:
        # A plan that left the catalog keeps the length it was sold with.
        if not has_stored_window:
            return None
        end_at = start_at + (stored_end_at - stored_start_at)
    return end_at


def resolve_queued_plan_windows(
    subscription: BillingSubscription | None,
) -> list[QueuedPlanWindow]:
    """Lay the queued plan orders end to end behind the running period."""
    return _lay_out_queue(subscription)[0]


def _lay_out_queue(
    subscription: BillingSubscription | None,
) -> tuple[list[QueuedPlanWindow], list[BillingOrder]]:
    """Return the queue and the waiting orders that cannot be given a cycle.

    An order has no cycle when its plan left the catalog and the cycle it
    stores has no usable end. It cannot start either, so it holds no place:
    the plans behind it close up, and every reader of the queue sees the same
    head.
    """
    if subscription is None or not is_self_managed_billing_provider(
        subscription.billing_provider
    ):
        return [], []
    start_at = subscription.current_period_end_at
    if start_at is None:
        return [], []

    windows: list[QueuedPlanWindow] = []
    unplaced: list[BillingOrder] = []
    for order in load_queued_plan_orders(subscription):
        end_at = _cycle_end_after(
            order,
            load_billing_product_by_bid(order.product_bid),
            start_at,
        )
        if end_at is None:
            unplaced.append(order)
            continue
        windows.append(QueuedPlanWindow(order=order, start_at=start_at, end_at=end_at))
        start_at = end_at
    return windows, unplaced


def resolve_plan_queue_tail(
    subscription: BillingSubscription | None,
) -> datetime | None:
    """Return when the last plan a subscription already holds ends."""
    if subscription is None:
        return None
    windows = resolve_queued_plan_windows(subscription)
    if windows:
        return windows[-1].end_at
    return subscription.current_period_end_at


def resolve_stacked_plan_window(
    subscription: BillingSubscription,
    product: BillingProduct,
) -> tuple[datetime, datetime] | None:
    """Return the cycle a plan gets when it is stacked behind everything held."""
    start_at = resolve_plan_queue_tail(subscription)
    if start_at is None:
        return None
    end_at = calculate_self_managed_billing_cycle_end_after_boundary(
        product,
        cycle_boundary_at=start_at,
    )
    if end_at is None or end_at <= start_at:
        return None
    return start_at, end_at


def place_newly_paid_plan_at_queue_tail(
    subscription: BillingSubscription,
    order: BillingOrder,
    product: BillingProduct,
) -> bool:
    """Give a plan order settled for the first time the cycle at the queue tail.

    A checkout stores the cycle it was quoted. By the time it is paid the
    period may have ended and another plan may have started, or more plans may
    wait. The order then takes its place behind everything held now, before
    its credits are reserved or released. Returns whether the cycle changed.
    """
    if (
        not is_self_managed_billing_provider(subscription.billing_provider)
        or order.order_type != BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        or not _may_wait_in_queue(order)
        # The named next plan and an order with a credit entry have joined
        # the queue already; placing the queue moves them.
        or _named_next_order_bid(subscription) == _normalize_bid(order.bill_order_bid)
        or load_grant_ledger_entry_for_order(order) is not None
    ):
        return False
    window = resolve_stacked_plan_window(subscription, product)
    # An order that still starts at the tail keeps the cycle it was sold.
    if window is None or window[0] == _stored_cycle_window(order)[0]:
        return False
    # A plan waits only behind something that has not ended. With nothing
    # left running the order keeps its cycle, or starts when it is paid.
    if window[0] <= now_utc():
        return False
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    metadata[BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY] = to_utc_iso(window[0])
    metadata[BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY] = to_utc_iso(window[1])
    if is_preorder_order(order):
        metadata["preorder_effective_at"] = to_utc_iso(window[0])
    order.metadata_json = metadata
    order.updated_at = now_utc()
    db.session.add(order)
    return True


def _move_reserved_grant_window(
    entry: CreditLedgerEntry | None,
    window: QueuedPlanWindow,
    *,
    now: datetime,
) -> None:
    if entry is None or reserved_grant_state(entry) != "reserved":
        return
    if entry.consumable_from != window.start_at or entry.expires_at != window.end_at:
        metadata = _normalize_json_object(entry.metadata_json)
        metadata["reserved_until"] = window.start_at.isoformat()
        entry.consumable_from = window.start_at
        entry.expires_at = window.end_at
        entry.metadata_json = metadata.to_metadata_json()
        entry.updated_at = now
        db.session.add(entry)

    if int(entry.source_type or 0) != CREDIT_SOURCE_TYPE_CAMPAIGN_BONUS:
        # Plan credits wait in the pooled subscription bucket, which follows
        # the running period, not this order.
        return
    bucket = (
        load_credit_bucket_by_bid(entry.wallet_bucket_bid)
        if _normalize_bid(entry.wallet_bucket_bid)
        else None
    )
    if bucket is None or _normalize_bid(bucket.source_bid) != _normalize_bid(
        window.order.bill_order_bid
    ):
        return
    if (
        bucket.effective_from == window.start_at
        and bucket.effective_to == window.end_at
    ):
        return
    bucket.effective_from = window.start_at
    bucket.effective_to = window.end_at
    bucket.updated_at = now
    db.session.add(bucket)


def _move_queued_plan_order(window: QueuedPlanWindow) -> None:
    order = window.order
    now = now_utc()
    if _stored_cycle_window(order) != (window.start_at, window.end_at):
        metadata = (
            dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
        )
        metadata[BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY] = to_utc_iso(
            window.start_at
        )
        metadata[BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY] = to_utc_iso(window.end_at)
        if is_preorder_order(order):
            metadata["preorder_effective_at"] = to_utc_iso(window.start_at)
        order.metadata_json = metadata
        order.updated_at = now
        db.session.add(order)

    # A change of the running period realigns every grant entry of the pooled
    # bucket, the reserved ones included. The entries are therefore placed
    # again even when the order itself did not move.
    _move_reserved_grant_window(
        load_grant_ledger_entry_for_order(order), window, now=now
    )
    _move_reserved_grant_window(
        load_campaign_bonus_ledger_entry_for_order(order), window, now=now
    )


def _point_subscription_at_queue_head(
    subscription: BillingSubscription,
    head: BillingOrder | None,
) -> bool:
    pointed_order_bid = _named_next_order_bid(subscription)
    next_product_bid = _normalize_bid(subscription.next_product_bid)
    if head is None:
        if not pointed_order_bid:
            # No order is named, so the queue has nothing to take back. A next
            # plan scheduled without an order is a plan change from older
            # rules; the boundary still applies it.
            return False
        clear_subscription_preorder_metadata(subscription)
        subscription.updated_at = now_utc()
        return True
    if pointed_order_bid == _normalize_bid(
        head.bill_order_bid
    ) and next_product_bid == _normalize_bid(head.product_bid):
        return False
    mark_subscription_preorder_pending(subscription, head)
    return True


def move_waiting_plans_behind_provider_period(
    subscription: BillingSubscription,
) -> list[BillingOrder]:
    """Move plans a provider took over mid-wait behind the provider's period.

    A provider can take over a subscription while a plan waits on it: a
    reward joins the queue after a Stripe checkout was opened and before it
    is paid. The plan then starts at a time that is no period end of the
    provider, so nothing starts it. It waits from then on as a reward
    granted on a provider-managed subscription does: behind the period end,
    and the waiting plans behind one another. Returns the plans it moved.
    """
    period_start_at = subscription.current_period_start_at
    period_end_at = subscription.current_period_end_at
    if is_self_managed_billing_provider(subscription.billing_provider):
        return []
    # A provider update can precede the paid order. A local scheduled
    # change must not reappear when we release the queue pointer below.
    discard_deferred_plan_change(subscription)
    if period_start_at is None or period_end_at is None:
        return []
    waiting = load_queued_plan_orders(subscription)
    if not waiting:
        return []
    # The provider decides the next plan now, so no waiting order is named.
    if _point_subscription_at_queue_head(subscription, None):
        db.session.add(subscription)
    head_start_at = _stored_cycle_window(waiting[0])[0]
    if (
        head_start_at is None
        # A reward granted on a provider-managed subscription starts at the
        # period end it was placed at. It is left there, also once the
        # provider has renewed and that end is the start of the period.
        or head_start_at <= period_start_at
        or head_start_at == period_end_at
    ):
        return []

    placed: list[BillingOrder] = []
    start_at = period_end_at
    for order in waiting:
        end_at = _cycle_end_after(
            order,
            load_billing_product_by_bid(order.product_bid),
            start_at,
        )
        if end_at is None:
            continue
        _move_queued_plan_order(
            QueuedPlanWindow(order=order, start_at=start_at, end_at=end_at)
        )
        placed.append(order)
        start_at = end_at
    return placed


def rechain_queued_plan_orders(
    app: Flask,
    subscription: BillingSubscription,
    *,
    sync_events: bool = True,
) -> list[BillingOrder]:
    """Move every queued plan behind the running period and name the next one.

    Run it whenever the running period or the queue changes: after a plan is
    stacked, after a plan overlaps the running one, and at a cycle boundary.
    The subscription then names the head of the queue as its next plan, which
    schedules the boundary event that activates it. Returns the queue.
    """
    if not is_self_managed_billing_provider(subscription.billing_provider):
        return move_waiting_plans_behind_provider_period(subscription)

    windows, unplaced = _lay_out_queue(subscription)
    for order in unplaced:
        # Its reserved credits stay as they are until someone repairs it.
        app.logger.warning(
            "Plan order %s of subscription %s waits but has no cycle to be "
            "placed in: its plan left the catalog and its stored cycle has "
            "no usable end.",
            order.bill_order_bid,
            subscription.subscription_bid,
        )
    for window in windows:
        _move_queued_plan_order(window)
    pointer_changed = _point_subscription_at_queue_head(
        subscription,
        windows[0].order if windows else None,
    )
    if pointer_changed:
        db.session.add(subscription)
        if sync_events:
            sync_subscription_lifecycle_events(app, subscription)
    return [window.order for window in windows]

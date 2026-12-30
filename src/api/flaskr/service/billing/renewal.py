"""Renewal event claiming and execution helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from flaskr.dao import db, retry_on_deadlock, uow
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.util.datetime import NAIVE_DATETIME_MIN, now_utc, to_utc_iso

from .consts import (
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_INIT,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_PENDING_ORDER_TIMEOUT_DELTA,
    BILLING_RENEWAL_EVENT_STATUS_CANCELED,
    BILLING_RENEWAL_EVENT_STATUS_FAILED,
    BILLING_RENEWAL_EVENT_STATUS_LABELS,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
    BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED,
    BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_RENEWAL_EVENT_TYPE_LABELS,
    BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
    BILLING_RENEWAL_EVENT_TYPE_RECONCILE,
    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
    BILLING_RENEWAL_EVENT_TYPE_RETRY,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
    BILLING_SUBSCRIPTION_STATUS_EXPIRED,
    BILLING_SUBSCRIPTION_STATUS_LABELS,
    ENDED_SUBSCRIPTION_STATUSES,
    UNSETTLED_RENEWAL_ORDER_STATUSES,
)
from .credit_notifications import (
    enqueue_credit_notification as _enqueue_credit_notification,
)
from .credit_notifications import (
    pending_credit_notification_bids as _pending_credit_notification_bids,
)
from .credit_notifications import (
    stage_credit_granted_notification_for_order as _stage_credit_granted_notification_for_order,
)
from .cycles import (
    calculate_self_managed_billing_cycle_end_after_boundary as _calculate_self_managed_billing_cycle_end_after_boundary,
)
from .manual_plan_grants import settle_manual_plan_order
from .models import BillingOrder, BillingRenewalEvent, BillingSubscription
from .order_sync import sync_billing_order
from .payment_policy import is_manual_payment_provider
from .plan_grant_schedule import (
    eligible_plan_grant_end,
    has_unsettled_plan_payment,
    lock_plan_grant_account,
    pending_plan_grants,
    schedule_plan_grant,
)
from .preorders import (
    is_preorder_order as _is_preorder_order,
)
from .preorders import (
    load_active_preorder_order as _load_active_preorder_order,
)
from .primitives import normalize_bid as _normalize_bid
from .queries import (
    extract_resolved_order_cycle_start_at as _extract_resolved_order_cycle_start_at,
)
from .queries import (
    load_billing_order_by_bid,
    load_latest_subscription_renewal_order,
    load_plan_product_by_bid,
    load_primary_active_subscription,
    load_subscription_by_bid,
)
from .queries import (
    load_billing_product_by_bid as _load_billing_product_by_bid,
)
from .renewal_event_transitions import (
    MANAGED_RENEWAL_EVENT_TYPES,
    RenewalEventClaimLostError,
)
from .renewal_event_transitions import (
    assert_renewal_event_claim_current as _assert_renewal_event_claim_current,
)
from .renewal_event_transitions import (
    bind_renewal_event_claim as _bind_renewal_event_claim,
)
from .renewal_event_transitions import (
    complete_renewal_event as _complete_renewal_event,
)
from .renewal_event_transitions import (
    fail_renewal_event as _fail_renewal_event,
)
from .renewal_event_transitions import (
    release_renewal_event as _release_renewal_event,
)
from .reserved_renewal_activation import IncompleteReservedGrantActivationError
from .subscription_activation import activate_subscription_for_paid_order
from .subscriptions import (
    ensure_subscription_renewal_order,
    is_paid_referral_invitation_renewal,
    is_self_managed_billing_provider,
    sync_subscription_lifecycle_events,
)
from .wallets import _expire_credit_wallet_buckets_in_session

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

_CLAIMABLE_EVENT_STATUSES = (
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_STATUS_FAILED,
)
_TERMINAL_EVENT_STATUSES = (
    BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED,
    BILLING_RENEWAL_EVENT_STATUS_CANCELED,
)


# Shared session-scope guard; see flaskr/dao/uow.py for the rationale.
_app_context_scope = app_context_scope


_OBSOLETE_RENEWAL_ORDER_STATUSES = (
    BILLING_ORDER_STATUS_INIT,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_FAILED,
)


def _load_subscription_by_bid_for_update(
    subscription_bid: str,
) -> BillingSubscription | None:
    normalized_subscription_bid = _normalize_bid(subscription_bid)
    if not normalized_subscription_bid:
        return None
    return (
        BillingSubscription.query.filter(
            BillingSubscription.deleted == 0,
            BillingSubscription.subscription_bid == normalized_subscription_bid,
        )
        .populate_existing()
        .with_for_update()
        .order_by(BillingSubscription.id.desc())
        .first()
    )


def _ensure_renewal_event_claim_current(event: BillingRenewalEvent) -> None:
    # A PROCESSING event's updated_at is its short lease heartbeat.  Always
    # use the check-time timestamp so stale recovery cannot immediately
    # reclaim a long-running attempt after this guard succeeds.
    _assert_renewal_event_claim_current(event, now=now_utc(), touch=True)


def _is_subscription_obsolete(subscription: BillingSubscription) -> bool:
    return int(subscription.status or 0) in ENDED_SUBSCRIPTION_STATUSES


def _load_event_payload_renewal_order(
    event: BillingRenewalEvent,
) -> BillingOrder | None:
    if not isinstance(event.payload_json, dict):
        return None
    bill_order_bid = _normalize_bid(event.payload_json.get("bill_order_bid"))
    if not bill_order_bid:
        return None
    return (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.bill_order_bid == bill_order_bid,
            BillingOrder.subscription_bid == event.subscription_bid,
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        )
        .populate_existing()
        .with_for_update()
        .order_by(BillingOrder.id.desc())
        .first()
    )


def _cancel_obsolete_renewal_order(
    order: BillingOrder | None,
    *,
    now: datetime,
    reason: str,
) -> str | None:
    if order is None:
        return None
    if int(order.status or 0) not in _OBSOLETE_RENEWAL_ORDER_STATUSES:
        return order.bill_order_bid

    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    metadata["canceled_reason"] = reason
    metadata["canceled_at"] = to_utc_iso(now)
    order.status = BILLING_ORDER_STATUS_CANCELED
    order.metadata_json = metadata
    order.updated_at = now
    db.session.add(order)
    return order.bill_order_bid


def _complete_obsolete_renewal_event(
    event: BillingRenewalEvent,
    subscription: BillingSubscription,
    *,
    now: datetime,
) -> RenewalEventResult:
    status_label = BILLING_SUBSCRIPTION_STATUS_LABELS.get(
        int(subscription.status or 0),
        "canceled",
    )
    bill_order_bid = _cancel_obsolete_renewal_order(
        _load_event_payload_renewal_order(event),
        now=now,
        reason=f"subscription_{status_label}",
    )
    _complete_renewal_event(event, now=now)
    return _result_from_event(
        "already_applied",
        event,
        bill_order_bid=bill_order_bid,
        subscription_status=status_label,
    )


def _fail_paid_renewal_activation_event(
    event: BillingRenewalEvent,
    *,
    now: datetime,
    bill_order_bid: str,
) -> RenewalEventResult:
    _fail_renewal_event(
        event,
        now=now,
        error="paid_renewal_activation_failed",
    )
    return _result_from_event(
        "failed",
        event,
        bill_order_bid=bill_order_bid,
    )


@dataclass(slots=True, frozen=True)
class RenewalEventSnapshot:
    """Capture a snapshot of renewal event."""

    renewal_event_bid: str | None
    subscription_bid: str | None
    creator_bid: str | None
    event_type: str | None
    event_status: str | None
    scheduled_at: str | None
    attempt_count: int
    last_error: str
    payload: Any

    def to_payload(self) -> dict[str, Any]:
        """Serialize this result as an API payload."""
        return {
            "renewal_event_bid": self.renewal_event_bid,
            "subscription_bid": self.subscription_bid,
            "creator_bid": self.creator_bid,
            "event_type": self.event_type,
            "event_status": self.event_status,
            "scheduled_at": self.scheduled_at,
            "attempt_count": self.attempt_count,
            "last_error": self.last_error,
            "payload": self.payload,
        }

    def __getitem__(self, key: str) -> object:
        """Return a serialized payload field by key."""
        return self.to_payload()[key]


@dataclass(slots=True, frozen=True)
class RenewalEventResult:
    """Capture the outcome recorded for a renewal event."""

    status: str
    event: RenewalEventSnapshot | None = None
    renewal_event_bid: str | None = None
    subscription_bid: str | None = None
    creator_bid: str | None = None
    bill_order_bid: str | None = None
    subscription_status: str | None = None
    product_bid: str | None = None
    message: str | None = None
    order_status: int | None = None

    def to_task_payload(self) -> dict[str, Any]:
        """Serialize this result for task processing."""
        payload: dict[str, Any] = {"status": self.status}
        if self.event is not None:
            payload.update(self.event.to_payload())
        else:
            payload.update(
                {
                    "renewal_event_bid": self.renewal_event_bid,
                    "subscription_bid": self.subscription_bid,
                    "creator_bid": self.creator_bid,
                }
            )
        if self.bill_order_bid is not None:
            payload["bill_order_bid"] = self.bill_order_bid
        if self.subscription_status is not None:
            payload["subscription_status"] = self.subscription_status
        if self.product_bid is not None:
            payload["product_bid"] = self.product_bid
        if self.message is not None:
            payload["message"] = self.message
        if self.order_status is not None:
            payload["order_status"] = self.order_status
        return payload

    def __getitem__(self, key: str) -> object:
        """Return a task-payload field by key."""
        return self.to_task_payload()[key]


@retry_on_deadlock()
def claim_billing_renewal_event(
    app: Flask,
    *,
    renewal_event_bid: str = "",
    subscription_bid: str = "",
    creator_bid: str = "",
) -> RenewalEventResult:
    """Atomically claim a renewal event for execution.

    Pure-DB CAS flow (no external calls), so a deadlock retry is safe: a
    replayed claim either wins the CAS again or reports ``already_claimed``.
    """
    with _app_context_scope(app), unit_of_work():
        status, event = _claim_target_renewal_event(
            renewal_event_bid=renewal_event_bid,
            subscription_bid=subscription_bid,
            creator_bid=creator_bid,
        )
        if event is not None:
            return _result_from_event(status, event)
        return _result_without_event(
            status,
            renewal_event_bid=renewal_event_bid,
            subscription_bid=subscription_bid,
            creator_bid=creator_bid,
        )


def run_billing_renewal_event(
    app: Flask,
    *,
    renewal_event_bid: str = "",
    subscription_bid: str = "",
    creator_bid: str = "",
) -> RenewalEventResult:
    """Claim and execute a renewal event with idempotent state transitions."""
    with _app_context_scope(app):
        # Must-persist step: the claim (PENDING/FAILED -> PROCESSING plus the
        # attempt_count increment) commits in its own unit of work BEFORE any
        # execution work. A durable claim is what keeps a concurrent worker
        # from executing the same event twice and what bounds retries; if the
        # execution below crashes, the event deliberately stays PROCESSING
        # until the stale-claim recovery in billing/tasks.py
        # (_recover_stale_processing_renewal_events) releases it, matching
        # the durability contract of claim_billing_renewal_event.
        with unit_of_work():
            claim_status, event = _claim_target_renewal_event(
                renewal_event_bid=renewal_event_bid,
                subscription_bid=subscription_bid,
                creator_bid=creator_bid,
            )
        if event is None:
            return _result_without_event(
                claim_status,
                renewal_event_bid=renewal_event_bid,
                subscription_bid=subscription_bid,
                creator_bid=creator_bid,
            )
        if claim_status != "claimed":
            return _result_from_event(claim_status, event)

        owns_transaction = not uow.in_unit_of_work()
        try:
            now = now_utc()
            if event.scheduled_at and event.scheduled_at > now:
                with unit_of_work():
                    _release_renewal_event(event, now=now)
                return _result_from_event("deferred_until_scheduled_at", event)

            if (
                int(event.event_type or 0)
                == BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE
            ):
                return _execute_cancel_effective(app, event, now=now)
            if (
                int(event.event_type or 0)
                == BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE
            ):
                return _execute_downgrade_effective(app, event, now=now)
            if event.event_type == BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT:
                return _execute_operator_plan_grant(app, event, now=now)
            if int(event.event_type or 0) == BILLING_RENEWAL_EVENT_TYPE_RENEWAL:
                return _execute_subscription_renewal(app, event, now=now)
            if int(event.event_type or 0) in {
                BILLING_RENEWAL_EVENT_TYPE_RETRY,
                BILLING_RENEWAL_EVENT_TYPE_RECONCILE,
            }:
                return _execute_retry_or_reconcile(app, event, now=now)
            if int(event.event_type or 0) == BILLING_RENEWAL_EVENT_TYPE_EXPIRE:
                return _execute_expire_subscription(app, event, now=now)

            with unit_of_work():
                _fail_renewal_event(
                    event,
                    now=now,
                    error=(
                        "renewal_event_handler_not_implemented:"
                        f"{BILLING_RENEWAL_EVENT_TYPE_LABELS.get(int(event.event_type or 0), event.event_type)}"
                    ),
                )
            return _result_from_event("failed", event)
        except RenewalEventClaimLostError:
            if not owns_transaction:
                raise
            return _result_from_lost_claim(event)


def retry_billing_renewal_event(
    app: Flask,
    *,
    renewal_event_bid: str = "",
    subscription_bid: str = "",
    creator_bid: str = "",
    bill_order_bid: str = "",
    provider_reference_id: str = "",
    payment_provider: str = "",
) -> RenewalEventResult:
    """Resolve the latest renewal order context and sync it with the provider."""
    del provider_reference_id, payment_provider

    with _app_context_scope(app):
        # Read-only target resolution; no unit of work is needed here. The
        # provider sync below owns all persistence for this flow.
        event = _load_target_renewal_event(
            renewal_event_bid=renewal_event_bid,
            subscription_bid=subscription_bid,
            creator_bid=creator_bid,
        )
        order = _resolve_retry_target_order(
            event=event,
            bill_order_bid=bill_order_bid,
            subscription_bid=subscription_bid,
        )
        if order is None:
            return RenewalEventResult(
                status="order_not_found",
                renewal_event_bid=_normalize_bid(renewal_event_bid) or None,
                subscription_bid=_normalize_bid(subscription_bid)
                or (event.subscription_bid if event is not None else None),
                creator_bid=_normalize_bid(creator_bid)
                or (event.creator_bid if event is not None else None),
                bill_order_bid=_normalize_bid(bill_order_bid) or None,
            )

        return _sync_billing_renewal_order(app, order=order, event=event)


def _execute_operator_plan_grant(
    app: Flask, event: BillingRenewalEvent, *, now: datetime
) -> RenewalEventResult:
    """Issue one gift only after customer payments at this boundary settle."""

    def review(reason: str) -> RenewalEventResult:
        _fail_renewal_event(event, now=now, error=reason)
        return _result_from_event("failed", event)

    with unit_of_work():
        if not lock_plan_grant_account(event.creator_bid):
            return review("operator_grant_account_unavailable")
        subscription = _load_subscription_by_bid_for_update(event.subscription_bid)
        _ensure_renewal_event_claim_current(event)
        if subscription is None or subscription.creator_bid != event.creator_bid:
            return review("subscription_not_found")
        gifts = pending_plan_grants(event.creator_bid, for_update=True)
        if not gifts:
            _complete_renewal_event(event, now=now)
            return _result_from_event("already_applied", event)

        current = load_primary_active_subscription(
            event.creator_bid, as_of=now, for_update=True
        )
        target = current or subscription
        if (
            not is_self_managed_billing_provider(target.billing_provider)
            or target.cancel_at_period_end
            or target.status
            not in (
                BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                BILLING_SUBSCRIPTION_STATUS_EXPIRED,
            )
        ):
            return review("operator_grant_subscription_requires_review")
        if current is not None:
            schedule_plan_grant(app, current)
            _complete_renewal_event(event, now=now)
            return _result_from_event("postponed", event)

        # Serialize with the standard expiry worker. If it has already
        # claimed this boundary, let it finish before checking the new period.
        active_states = (
            BILLING_RENEWAL_EVENT_STATUS_PENDING,
            BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
        )
        lifecycle = (
            db.session.query(BillingRenewalEvent.status)
            .filter(
                BillingRenewalEvent.subscription_bid == subscription.subscription_bid,
                BillingRenewalEvent.deleted == 0,
                BillingRenewalEvent.event_type.in_(MANAGED_RENEWAL_EVENT_TYPES),
                BillingRenewalEvent.status.in_(active_states),
            )
            .with_for_update()
            .all()
        )
        start = subscription.current_period_end_at
        if not start or start > now:
            return review("operator_grant_invalid_boundary")
        if (
            any(
                row.status == BILLING_RENEWAL_EVENT_STATUS_PROCESSING
                for row in lifecycle
            )
            or subscription.next_product_bid
            or has_unsettled_plan_payment(event.creator_bid, now=now, at_boundary=True)
            or _load_paid_renewal_order_for_cycle(
                subscription_bid=subscription.subscription_bid, boundary_at=start
            )
            is not None
        ):
            # A delayed batch can process this event before a paid renewal.
            # Keep the gift pending so activation can move it to the next end.
            if (
                not lifecycle
                and now >= event.scheduled_at + BILLING_PENDING_ORDER_TIMEOUT_DELTA
            ):
                return review("operator_grant_unsettled_payment")
            _release_renewal_event(event, now=now)
            return _result_from_event("pending_payment", event)

        # Keep unavailable orders for recovery without delaying other gifts.
        for order in gifts:
            end = eligible_plan_grant_end(
                load_plan_product_by_bid(order.product_bid), start
            )
            if end is not None:
                break
        else:
            return review("operator_grant_product_unavailable")
        if end <= now:
            return review("operator_grant_invalid_period")
        order.subscription_bid = subscription.subscription_bid
        order.status = BILLING_ORDER_STATUS_PAID
        order.paid_at = now
        order.metadata_json = {
            **order.metadata_json,
            BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY: to_utc_iso(start),
            BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY: to_utc_iso(end),
        }
        db.session.flush()
        settle_manual_plan_order(app, order)
        if len(gifts) > 1:
            schedule_plan_grant(app, subscription)
        _complete_renewal_event(event, now=now)
        return _result_from_event("applied", event, bill_order_bid=order.bill_order_bid)


def _execute_cancel_effective(
    app: Flask,
    event: BillingRenewalEvent,
    *,
    now: datetime,
) -> RenewalEventResult:
    with unit_of_work():
        subscription = load_subscription_by_bid(event.subscription_bid)
        if subscription is None:
            _fail_renewal_event(event, now=now, error="subscription_not_found")
            return _result_from_event("failed", event)

        if int(subscription.status or 0) in ENDED_SUBSCRIPTION_STATUSES:
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "already_applied",
                event,
                subscription_status=BILLING_SUBSCRIPTION_STATUS_LABELS.get(
                    int(subscription.status or 0), "canceled"
                ),
            )

        subscription.cancel_at_period_end = 1
        subscription.status = BILLING_SUBSCRIPTION_STATUS_CANCELED
        subscription.updated_at = now
        db.session.add(subscription)
        sync_subscription_lifecycle_events(app, subscription)
        _complete_renewal_event(event, now=now)
        return _result_from_event("applied", event, subscription_status="canceled")


def _execute_expire_subscription(
    app: Flask,
    event: BillingRenewalEvent,
    *,
    now: datetime,
) -> RenewalEventResult:
    with unit_of_work():
        subscription = load_subscription_by_bid(event.subscription_bid)
        boundary_at = event.scheduled_at or (
            subscription.current_period_end_at if subscription is not None else None
        )
        if subscription is None:
            _fail_renewal_event(event, now=now, error="subscription_not_found")
            return _result_from_event("failed", event)

        if int(subscription.status or 0) == BILLING_SUBSCRIPTION_STATUS_EXPIRED:
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "already_applied", event, subscription_status="expired"
            )

        if (
            boundary_at is not None
            and subscription.current_period_start_at is not None
            and subscription.current_period_start_at >= boundary_at
        ):
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "already_applied",
                event,
                subscription_status=BILLING_SUBSCRIPTION_STATUS_LABELS.get(
                    int(subscription.status or 0),
                    "active",
                ),
            )

        paid_renewal_order = _load_paid_renewal_order_for_cycle(
            subscription_bid=subscription.subscription_bid,
            boundary_at=boundary_at,
        )
        if paid_renewal_order is not None:
            _align_preorder_cycle_to_boundary(
                paid_renewal_order,
                boundary_at=boundary_at,
            )
            try:
                activated = activate_subscription_for_paid_order(
                    app,
                    paid_renewal_order,
                    subscription=subscription,
                    force=True,
                )
            except IncompleteReservedGrantActivationError:
                return _fail_paid_renewal_activation_event(
                    event,
                    now=now,
                    bill_order_bid=paid_renewal_order.bill_order_bid,
                )
            if not activated:
                return _fail_paid_renewal_activation_event(
                    event,
                    now=now,
                    bill_order_bid=paid_renewal_order.bill_order_bid,
                )
            notification_bids = _stage_preorder_credit_release_notification(
                app,
                paid_renewal_order,
            )
            # External dispatch fires only after the staged notification row
            # and the event transition are durable; dropped on rollback.
            uow.on_commit(
                lambda: [
                    _enqueue_credit_release_notification(app, bid)
                    for bid in notification_bids
                ]
            )
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "applied",
                event,
                bill_order_bid=paid_renewal_order.bill_order_bid,
                subscription_status=BILLING_SUBSCRIPTION_STATUS_LABELS.get(
                    int(subscription.status or 0),
                    "active",
                ),
            )

        _expire_credit_wallet_buckets_in_session(
            app,
            creator_bid=subscription.creator_bid,
            expire_before=boundary_at or now,
        )
        subscription.status = BILLING_SUBSCRIPTION_STATUS_EXPIRED
        subscription.updated_at = now
        db.session.add(subscription)
        sync_subscription_lifecycle_events(app, subscription)
        _complete_renewal_event(event, now=now)
        return _result_from_event("applied", event, subscription_status="expired")


def _execute_downgrade_effective(
    app: Flask,
    event: BillingRenewalEvent,
    *,
    now: datetime,
) -> RenewalEventResult:
    with unit_of_work():
        subscription = load_subscription_by_bid(event.subscription_bid)
        if subscription is None:
            _fail_renewal_event(event, now=now, error="subscription_not_found")
            return _result_from_event("failed", event)

        next_product_bid = _normalize_bid(subscription.next_product_bid)
        if not next_product_bid:
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "already_applied",
                event,
                product_bid=subscription.product_bid,
            )

        boundary_at = event.scheduled_at or subscription.current_period_end_at
        paid_renewal_order = _load_paid_renewal_order_for_cycle(
            subscription_bid=subscription.subscription_bid,
            boundary_at=boundary_at,
        )
        if paid_renewal_order is not None:
            _align_preorder_cycle_to_boundary(
                paid_renewal_order,
                boundary_at=boundary_at,
            )
            try:
                activated = activate_subscription_for_paid_order(
                    app,
                    paid_renewal_order,
                    subscription=subscription,
                    force=True,
                )
            except IncompleteReservedGrantActivationError:
                return _fail_paid_renewal_activation_event(
                    event,
                    now=now,
                    bill_order_bid=paid_renewal_order.bill_order_bid,
                )
            if not activated:
                return _fail_paid_renewal_activation_event(
                    event,
                    now=now,
                    bill_order_bid=paid_renewal_order.bill_order_bid,
                )
            notification_bids = _stage_preorder_credit_release_notification(
                app,
                paid_renewal_order,
            )
            # External dispatch fires only after the staged notification row
            # and the event transition are durable; dropped on rollback.
            uow.on_commit(
                lambda: [
                    _enqueue_credit_release_notification(app, bid)
                    for bid in notification_bids
                ]
            )
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "applied",
                event,
                bill_order_bid=paid_renewal_order.bill_order_bid,
                product_bid=subscription.product_bid,
                subscription_status=BILLING_SUBSCRIPTION_STATUS_LABELS.get(
                    int(subscription.status or 0),
                    "active",
                ),
            )

        subscription.product_bid = next_product_bid
        subscription.next_product_bid = ""
        subscription.updated_at = now
        db.session.add(subscription)
        sync_subscription_lifecycle_events(app, subscription)
        _complete_renewal_event(event, now=now)
        return _result_from_event(
            "applied", event, product_bid=subscription.product_bid
        )


def _stage_preorder_credit_release_notification(
    app: Flask,
    order: BillingOrder,
) -> tuple[str, ...]:
    if not _is_preorder_order(order):
        return ()
    stage_result = _stage_credit_granted_notification_for_order(
        app,
        creator_bid=order.creator_bid,
        bill_order_bid=order.bill_order_bid,
        commit=False,
        enqueue=False,
    )
    return _pending_credit_notification_bids(stage_result)


def _enqueue_credit_release_notification(app: Flask, notification_bid: str) -> None:
    # NOTE: credit_notifications.enqueue_credit_notification performs an
    # external celery dispatch (no DB writes of its own). Callers in this
    # module must only reach it through uow.on_commit(), so the dispatched
    # task never observes a notification row that later rolls back.
    normalized_notification_bid = str(notification_bid or "").strip()
    if not normalized_notification_bid:
        return
    _enqueue_credit_notification(app, notification_bid=normalized_notification_bid)


def _load_paid_renewal_order_for_cycle(
    *,
    subscription_bid: str,
    boundary_at: datetime | None,
) -> BillingOrder | None:
    preorder_order = _load_active_preorder_order(subscription_bid)
    if boundary_at is not None:
        exact_order = _load_primary_paid_renewal_order_for_cycle(
            subscription_bid=subscription_bid,
            boundary_at=boundary_at,
        )
        if (
            preorder_order is not None
            and int(preorder_order.status or 0) == BILLING_ORDER_STATUS_PAID
            and (
                exact_order is None or is_paid_referral_invitation_renewal(exact_order)
            )
        ):
            return preorder_order
        if exact_order is not None:
            return exact_order

    if (
        preorder_order is not None
        and int(preorder_order.status or 0) == BILLING_ORDER_STATUS_PAID
    ):
        return preorder_order
    return None


def _load_primary_paid_renewal_order_for_cycle(
    *,
    subscription_bid: str,
    boundary_at: datetime,
) -> BillingOrder | None:
    rows = (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.subscription_bid == _normalize_bid(subscription_bid),
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
        )
        .order_by(BillingOrder.created_at.asc(), BillingOrder.id.asc())
        .all()
    )
    cycle_orders: list[BillingOrder] = []
    for row in rows:
        metadata = row.metadata_json if isinstance(row.metadata_json, dict) else {}
        if _extract_resolved_order_cycle_start_at(metadata) == boundary_at:
            cycle_orders.append(row)
    if not cycle_orders:
        return None

    cycle_orders.sort(
        key=lambda row: (
            0
            if int(row.paid_amount or 0) > 0 or int(row.payable_amount or 0) > 0
            else 1,
            0 if _is_preorder_order(row) else 1,
            1 if is_paid_referral_invitation_renewal(row) else 0,
            row.paid_at or row.created_at or NAIVE_DATETIME_MIN,
            row.created_at or NAIVE_DATETIME_MIN,
            row.id,
        )
    )
    return cycle_orders[0]


def _align_preorder_cycle_to_boundary(
    order: BillingOrder,
    *,
    boundary_at: datetime | None,
) -> None:
    if boundary_at is None or not _is_preorder_order(order):
        return

    product = _load_billing_product_by_bid(order.product_bid)
    if product is None:
        return
    cycle_end_at = _calculate_self_managed_billing_cycle_end_after_boundary(
        product,
        cycle_boundary_at=boundary_at,
    )
    if cycle_end_at is None:
        return

    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    metadata.update(
        {
            BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY: boundary_at.isoformat(),
            BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY: cycle_end_at.isoformat(),
            "preorder_effective_at": boundary_at.isoformat(),
            "preorder_effective_at_source": "cycle_boundary",
        }
    )
    order.metadata_json = metadata
    order.updated_at = now_utc()
    db.session.add(order)


def _execute_subscription_renewal(
    app: Flask,
    event: BillingRenewalEvent,
    *,
    now: datetime,
) -> RenewalEventResult:
    # Must-persist step: the renewal order row and the event payload's
    # bill_order_bid link commit BEFORE the payment-provider sync below.
    # sync_billing_order joins this session but owns its own unit of work
    # (it is called outside any block here), so it must find committed rows;
    # and if the provider call crashes mid-flight, the retry/reconcile flows
    # resolve this same order through the payload link (and ensure_* reloads
    # it by cycle) instead of creating a second charge context.
    with unit_of_work():
        subscription = _load_subscription_by_bid_for_update(event.subscription_bid)
        if subscription is None:
            _fail_renewal_event(event, now=now, error="subscription_not_found")
            return _result_from_event("failed", event)

        if _is_subscription_obsolete(subscription):
            return _complete_obsolete_renewal_event(event, subscription, now=now)

        _ensure_renewal_event_claim_current(event)
        order = ensure_subscription_renewal_order(
            app,
            subscription,
            renewal_event_bid=event.renewal_event_bid,
            scheduled_at=event.scheduled_at or subscription.current_period_end_at,
        )
        if order is None:
            _fail_renewal_event(
                event,
                now=now,
                error="renewal_order_context_unavailable",
            )
            return _result_from_event("failed", event)

        payload_json = (
            dict(event.payload_json) if isinstance(event.payload_json, dict) else {}
        )
        payload_json["bill_order_bid"] = order.bill_order_bid
        event.payload_json = payload_json
        db.session.add(event)

        if is_paid_referral_invitation_renewal(order):
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "queued_for_reconcile",
                event,
                bill_order_bid=order.bill_order_bid,
            )

        if (
            is_manual_payment_provider(order.payment_provider)
            and not order.provider_reference_id
        ):
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "queued_for_reconcile",
                event,
                bill_order_bid=order.bill_order_bid,
            )
        bill_order_bid = order.bill_order_bid
    # The order and payload link are durable from here on.

    # Provider sync stays OUTSIDE any unit of work: it wraps a non-idempotent
    # external payment call and (see NOTE in _sync_billing_renewal_order)
    # owns its own unit of work. Confirm claim ownership immediately before
    # the cross-transaction side effect, so stale workers stop before syncing.
    with unit_of_work():
        subscription = _load_subscription_by_bid_for_update(event.subscription_bid)
        if subscription is None:
            _fail_renewal_event(event, now=now_utc(), error="subscription_not_found")
            return _result_from_event("failed", event, bill_order_bid=bill_order_bid)
        if _is_subscription_obsolete(subscription):
            return _complete_obsolete_renewal_event(event, subscription, now=now_utc())
        _ensure_renewal_event_claim_current(event)
    result = _sync_billing_renewal_order(app, order=order, event=event)
    sync_status = str(result.status or "")
    # The provider sync committed its own unit of work; `order` and `event`
    # held here may be stale ORM instances. Expire them so anything uow #2 (or
    # a future edit) reads is re-fetched instead of silently overwriting the
    # sync's writes with pre-sync values. Mirrors the exception path in
    # _sync_billing_renewal_order.
    db.session.expire_all()
    with unit_of_work():
        if sync_status in {"paid", "applied", "already_applied"}:
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "applied",
                event,
                bill_order_bid=bill_order_bid,
            )
        if sync_status == "pending":
            _complete_renewal_event(event, now=now)
            return _result_from_event(
                "queued_for_reconcile",
                event,
                bill_order_bid=bill_order_bid,
            )

        _fail_renewal_event(
            event,
            now=now,
            error=str(result.message or sync_status or "renewal_sync_failed"),
        )
        return _result_from_event("failed", event, bill_order_bid=bill_order_bid)


def _execute_retry_or_reconcile(
    app: Flask,
    event: BillingRenewalEvent,
    *,
    now: datetime,
) -> RenewalEventResult:
    # The retry path ends in a non-idempotent payment-provider sync that
    # persists its own results, so confirm claim ownership and subscription
    # lifecycle immediately before entering the cross-transaction side effect.
    with unit_of_work():
        subscription = _load_subscription_by_bid_for_update(event.subscription_bid)
        if subscription is None:
            _fail_renewal_event(event, now=now, error="subscription_not_found")
            return _result_from_event("failed", event)
        if _is_subscription_obsolete(subscription):
            return _complete_obsolete_renewal_event(event, subscription, now=now)
        _ensure_renewal_event_claim_current(event)

    result = retry_billing_renewal_event(
        app,
        renewal_event_bid=event.renewal_event_bid,
        subscription_bid=event.subscription_bid,
        creator_bid=event.creator_bid,
    )
    result_status = str(result.status or "")
    # The retry path commits in other sessions; expire the held `event` so
    # the terminal transition below works on re-fetched state (see the same
    # guard in _execute_subscription_renewal).
    db.session.expire_all()
    with unit_of_work():
        if result_status in {"paid", "applied", "already_applied"}:
            _complete_renewal_event(event, now=now)
            return _result_from_event("applied", event)
        if result_status == "pending":
            # Mirror _execute_subscription_renewal: a manual-payment order that
            # still lacks a provider reference is awaiting payment, not failed.
            _complete_renewal_event(event, now=now)
            return _result_from_event("queued_for_reconcile", event)

        _fail_renewal_event(
            event,
            now=now,
            error=str(result.message or result_status or "renewal_retry_pending"),
        )
        return _result_from_event(
            "failed" if result_status != "order_not_found" else "order_not_found",
            event,
        )


def _resolve_retry_target_order(
    *,
    event: BillingRenewalEvent | None,
    bill_order_bid: str = "",
    subscription_bid: str = "",
) -> BillingOrder | None:
    normalized_bill_order_bid = _normalize_bid(bill_order_bid)
    if normalized_bill_order_bid:
        return load_billing_order_by_bid(normalized_bill_order_bid)

    if event is not None and isinstance(event.payload_json, dict):
        payload_order_bid = _normalize_bid(event.payload_json.get("bill_order_bid"))
        if payload_order_bid:
            return load_billing_order_by_bid(payload_order_bid)

    target_subscription_bid = _normalize_bid(subscription_bid) or (
        event.subscription_bid if event is not None else ""
    )
    return load_latest_subscription_renewal_order(
        target_subscription_bid,
        statuses=UNSETTLED_RENEWAL_ORDER_STATUSES,
    )


def _sync_billing_renewal_order(
    app: Flask,
    *,
    order: BillingOrder,
    event: BillingRenewalEvent | None,
) -> RenewalEventResult:
    # NOTE: checkout.sync_billing_order joins the caller's app context and
    # session, performs non-idempotent payment-provider calls, and owns its
    # own unit of work. It therefore must never be invoked inside this
    # module's unit_of_work (the sync would join it and commit the renewal's
    # staged rows mid-flight) or under retry_on_deadlock.
    bill_order_bid = str(order.bill_order_bid or "")
    if (
        is_manual_payment_provider(order.payment_provider)
        and not order.provider_reference_id
    ):
        return RenewalEventResult(
            status="pending",
            bill_order_bid=bill_order_bid or None,
            renewal_event_bid=event.renewal_event_bid if event is not None else None,
        )
    try:
        payload = sync_billing_order(
            app,
            order.creator_bid,
            bill_order_bid,
            {},
        )
    except Exception as exc:
        db.session.expire_all()
        refreshed_order = load_billing_order_by_bid(bill_order_bid)
        return RenewalEventResult(
            status="failed",
            message=str(exc),
            bill_order_bid=bill_order_bid or None,
            renewal_event_bid=event.renewal_event_bid if event is not None else None,
            order_status=(
                int(refreshed_order.status or 0)
                if refreshed_order is not None
                else None
            ),
        )
    return RenewalEventResult(
        status=payload["status"] if isinstance(payload, dict) else payload.status,
        renewal_event_bid=event.renewal_event_bid if event is not None else None,
        bill_order_bid=bill_order_bid or None,
    )


def _claim_target_renewal_event(
    *,
    renewal_event_bid: str = "",
    subscription_bid: str = "",
    creator_bid: str = "",
) -> tuple[str, BillingRenewalEvent | None]:
    event = _load_target_renewal_event(
        renewal_event_bid=renewal_event_bid,
        subscription_bid=subscription_bid,
        creator_bid=creator_bid,
    )
    if event is None:
        return "event_not_found", None
    if int(event.status or 0) in _TERMINAL_EVENT_STATUSES:
        return "already_processed", event
    if int(event.status or 0) == BILLING_RENEWAL_EVENT_STATUS_PROCESSING:
        return "already_claimed", event

    now = now_utc()
    expected_attempt_count = int(event.attempt_count or 0)
    updated_rows = BillingRenewalEvent.query.filter(
        BillingRenewalEvent.deleted == 0,
        BillingRenewalEvent.id == event.id,
        BillingRenewalEvent.status.in_(_CLAIMABLE_EVENT_STATUSES),
        BillingRenewalEvent.attempt_count == expected_attempt_count,
    ).update(
        {
            "status": BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
            "attempt_count": expected_attempt_count + 1,
            "updated_at": now,
        },
        synchronize_session=False,
    )
    if updated_rows != 1:
        db.session.expire_all()
        current = _load_target_renewal_event(
            renewal_event_bid=renewal_event_bid,
            subscription_bid=subscription_bid,
            creator_bid=creator_bid,
        )
        if current is None:
            return "event_not_found", None
        if int(current.status or 0) in _TERMINAL_EVENT_STATUSES:
            return "already_processed", current
        return "already_claimed", current

    db.session.flush()
    db.session.expire_all()
    claimed = _load_target_renewal_event(
        renewal_event_bid=renewal_event_bid,
        subscription_bid=subscription_bid,
        creator_bid=creator_bid,
    )
    if claimed is not None:
        _bind_renewal_event_claim(
            claimed,
            attempt_count=expected_attempt_count + 1,
        )
    return "claimed", claimed


def _load_target_renewal_event(
    *,
    renewal_event_bid: str = "",
    subscription_bid: str = "",
    creator_bid: str = "",
) -> BillingRenewalEvent | None:
    normalized_renewal_event_bid = _normalize_bid(renewal_event_bid)
    normalized_subscription_bid = _normalize_bid(subscription_bid)
    normalized_creator_bid = _normalize_bid(creator_bid)

    query = BillingRenewalEvent.query.filter(BillingRenewalEvent.deleted == 0)
    if normalized_creator_bid:
        query = query.filter(BillingRenewalEvent.creator_bid == normalized_creator_bid)
    if normalized_renewal_event_bid:
        query = query.filter(
            BillingRenewalEvent.renewal_event_bid == normalized_renewal_event_bid
        )
    elif normalized_subscription_bid:
        query = query.filter(
            BillingRenewalEvent.subscription_bid == normalized_subscription_bid
        )
        query = query.filter(
            BillingRenewalEvent.status.in_(
                (*_CLAIMABLE_EVENT_STATUSES, BILLING_RENEWAL_EVENT_STATUS_PROCESSING)
            )
        )
    else:
        return None
    return query.order_by(
        BillingRenewalEvent.scheduled_at.asc(),
        BillingRenewalEvent.id.asc(),
    ).first()


def _serialize_renewal_event(event: BillingRenewalEvent) -> RenewalEventSnapshot:
    return RenewalEventSnapshot(
        renewal_event_bid=event.renewal_event_bid,
        subscription_bid=event.subscription_bid,
        creator_bid=event.creator_bid,
        event_type=BILLING_RENEWAL_EVENT_TYPE_LABELS.get(
            int(event.event_type or 0), str(event.event_type or "")
        ),
        event_status=BILLING_RENEWAL_EVENT_STATUS_LABELS.get(
            int(event.status or 0), str(event.status or "")
        ),
        scheduled_at=event.scheduled_at.isoformat() if event.scheduled_at else None,
        attempt_count=int(event.attempt_count or 0),
        last_error=str(event.last_error or ""),
        payload=event.payload_json or {},
    )


def _result_from_event(
    status: str,
    event: BillingRenewalEvent,
    *,
    bill_order_bid: str | None = None,
    subscription_status: str | None = None,
    product_bid: str | None = None,
    message: str | None = None,
    order_status: int | None = None,
) -> RenewalEventResult:
    return RenewalEventResult(
        status=status,
        event=_serialize_renewal_event(event),
        bill_order_bid=bill_order_bid,
        subscription_status=subscription_status,
        product_bid=product_bid,
        message=message,
        order_status=order_status,
    )


def _result_without_event(
    status: str,
    *,
    renewal_event_bid: str = "",
    subscription_bid: str = "",
    creator_bid: str = "",
) -> RenewalEventResult:
    return RenewalEventResult(
        status=status,
        renewal_event_bid=_normalize_bid(renewal_event_bid) or None,
        subscription_bid=_normalize_bid(subscription_bid) or None,
        creator_bid=_normalize_bid(creator_bid) or None,
    )


def _result_from_lost_claim(event: BillingRenewalEvent) -> RenewalEventResult:
    db.session.rollback()
    db.session.expire_all()
    current = _load_target_renewal_event(renewal_event_bid=event.renewal_event_bid)
    if current is None:
        return _result_without_event(
            "event_not_found",
            renewal_event_bid=event.renewal_event_bid,
            subscription_bid=event.subscription_bid,
            creator_bid=event.creator_bid,
        )
    status = (
        "already_processed"
        if int(current.status or 0) in _TERMINAL_EVENT_STATUSES
        else "lost_claim"
    )
    return _result_from_event(
        status,
        current,
        message="renewal_event_claim_lost",
    )

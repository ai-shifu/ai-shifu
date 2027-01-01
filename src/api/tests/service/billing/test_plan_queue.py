"""Verify that plans stack and overlap by one rule, whatever handed them out."""

from __future__ import annotations

import sys
from calendar import timegm
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from flaskr import dao
from flaskr.service.billing import renewal as billing_renewal
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_RENEWAL_EVENT_STATUS_CANCELED,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED,
    BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
    CREDIT_SOURCE_TYPE_SUBSCRIPTION,
)
from flaskr.service.billing.credit_grant_windows import (
    resolve_credit_bucket_effective_to,
)
from flaskr.service.billing.models import (
    BillingOrder,
    BillingProduct,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.billing.paid_order_grants import grant_paid_order_credits
from flaskr.service.billing.plan_queue import (
    load_queued_plan_orders,
    rechain_queued_plan_orders,
    resolve_plan_queue_tail,
    resolve_stacked_plan_window,
    waits_behind_another_plan,
)
from flaskr.service.billing.preorders import mark_subscription_preorder_pending
from flaskr.service.billing.provider_state import (
    apply_billing_subscription_provider_update,
)
from flaskr.service.billing.queries import extract_order_metadata_datetime
from flaskr.service.billing.renewal import run_billing_renewal_event
from flaskr.service.billing.subscriptions import sync_subscription_lifecycle_events
from flaskr.util.datetime import now_utc, to_utc_iso

from tests.common.fixtures.model_factories import make_billing_order
from tests.service.billing.renewal_execution_test_helpers import (
    create_credit_bucket,
    create_credit_wallet,
    create_renewal_event,
    self_managed_cycle_end,
    self_managed_cycle_end_after_boundary,
)

if TYPE_CHECKING:
    from flask import Flask

pytest_plugins = ["tests.service.billing.renewal_execution_app_fixture"]

CREATOR = "creator-plan-queue"
SUBSCRIPTION = "sub-plan-queue"
BUCKET = "bucket-plan-queue"
MONTHLY = "bill-product-plan-monthly"
MONTHLY_PRO = "bill-product-plan-monthly-pro"
YEARLY = "bill-product-plan-yearly"
MONTHLY_CREDITS = Decimal("5.0000000000")
MONTHLY_PRO_CREDITS = Decimal("100.0000000000")
RUNNING_CREDITS = Decimal("3.0000000000")

# How each entry point marks the plan order it stacks.
CUSTOMER_PREORDER = {
    "payment_provider": "alipay",
    "channel": "alipay_qr",
    "metadata": {
        "checkout_type": "subscription_preorder",
        "preorder_state": "pending_effective",
    },
}
OPERATOR_GRANT = {
    "payment_provider": "manual",
    "channel": "manual",
    "metadata": {
        "checkout_type": "subscription_preorder",
        "preorder_state": "pending_effective",
    },
}
REFERRAL_REWARD = {
    "payment_provider": "manual",
    "channel": "referral_invitation_reward",
    "metadata": {
        "checkout_type": "referral_invitation_reward",
        "referral_invitation_reward": True,
    },
}
# A renewal order that carries no preorder record.
PLAIN_RENEWAL = {
    "payment_provider": "alipay",
    "channel": "alipay_qr",
    "metadata": {"checkout_type": "subscription"},
}


def _seed_running_plan(
    *,
    product_bid: str,
    period_end: datetime,
    billing_provider: str = "alipay",
) -> None:
    period_start = now_utc() - timedelta(days=5)
    wallet = create_credit_wallet(CREATOR, available_credits=str(RUNNING_CREDITS))
    dao.db.session.add_all(
        [
            BillingSubscription(
                subscription_bid=SUBSCRIPTION,
                creator_bid=CREATOR,
                product_bid=product_bid,
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider=billing_provider,
                provider_subscription_id=(
                    "provider-sub-plan-queue" if billing_provider == "stripe" else ""
                ),
                provider_customer_id="",
                current_period_start_at=period_start,
                current_period_end_at=period_end,
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
                created_at=period_start,
                updated_at=period_start,
            ),
            wallet,
            create_credit_bucket(
                wallet.wallet_bid,
                CREATOR,
                BUCKET,
                available_credits=str(RUNNING_CREDITS),
                source_bid="bill-plan-queue-running",
                source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                effective_from=period_start,
                effective_to=period_end,
                created_at=period_start,
            ),
        ]
    )
    dao.db.session.commit()


def _subscription() -> BillingSubscription:
    return BillingSubscription.query.filter_by(subscription_bid=SUBSCRIPTION).one()


def _order(order_bid: str) -> BillingOrder:
    return BillingOrder.query.filter_by(bill_order_bid=order_bid).one()


def _grant(order_bid: str) -> CreditLedgerEntry:
    return CreditLedgerEntry.query.filter_by(idempotency_key=f"grant:{order_bid}").one()


def _window(order_bid: str) -> tuple[datetime | None, datetime | None]:
    metadata = _order(order_bid).metadata_json
    return (
        extract_order_metadata_datetime(metadata, "renewal_cycle_start_at"),
        extract_order_metadata_datetime(metadata, "renewal_cycle_end_at"),
    )


def _stack_plan(
    app: Flask,
    order_bid: str,
    product_bid: str,
    origin: dict[str, object],
    *,
    paid_minutes_ago: int,
    quoted_window: tuple[datetime, datetime] | None = None,
) -> None:
    """Pay a plan order placed behind everything the creator already holds.

    ``quoted_window`` is the cycle a checkout stored when it was opened, for
    an order that is paid after the queue has grown.
    """
    product = BillingProduct.query.filter_by(product_bid=product_bid).one()
    window = quoted_window or resolve_stacked_plan_window(_subscription(), product)
    assert window is not None
    paid_at = now_utc() - timedelta(minutes=paid_minutes_ago)
    order = make_billing_order(
        bill_order_bid=order_bid,
        creator_bid=CREATOR,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        product_bid=product_bid,
        subscription_bid=SUBSCRIPTION,
        payment_provider=origin["payment_provider"],
        channel=origin["channel"],
        provider_reference_id=f"ref-{order_bid}",
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=paid_at,
        metadata_json={
            **origin["metadata"],
            "renewal_cycle_start_at": to_utc_iso(window[0]),
            "renewal_cycle_end_at": to_utc_iso(window[1]),
        },
        created_at=paid_at,
        updated_at=paid_at,
    )
    dao.db.session.add(order)
    dao.db.session.flush()
    assert grant_paid_order_credits(app, order) is True
    dao.db.session.commit()


def _start_plan_now(app: Flask, order_bid: str, product_bid: str) -> datetime:
    """Pay a plan order that starts now, on top of the running plan."""
    paid_at = now_utc()
    order = make_billing_order(
        bill_order_bid=order_bid,
        creator_bid=CREATOR,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        product_bid=product_bid,
        subscription_bid=SUBSCRIPTION,
        payment_provider="alipay",
        channel="alipay_qr",
        provider_reference_id=f"ref-{order_bid}",
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=paid_at,
        metadata_json={"checkout_type": "subscription", "effective_mode": "immediate"},
        created_at=paid_at,
        updated_at=paid_at,
    )
    dao.db.session.add(order)
    dao.db.session.flush()
    assert grant_paid_order_credits(app, order) is True
    dao.db.session.commit()
    return paid_at


def test_plans_from_every_entry_point_wait_in_one_queue(
    billing_renewal_app: Flask,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=period_end)

    _stack_plan(
        billing_renewal_app,
        "bill-queue-customer",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=30,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-operator",
        MONTHLY_PRO,
        OPERATOR_GRANT,
        paid_minutes_ago=20,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-reward",
        MONTHLY_PRO,
        REFERRAL_REWARD,
        paid_minutes_ago=10,
    )

    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)
    third_end = self_managed_cycle_end_after_boundary(second_end)
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()

    # Each plan starts where the one before it ends, in the order they came.
    assert _window("bill-queue-customer") == (period_end, first_end)
    assert _window("bill-queue-operator") == (first_end, second_end)
    assert _window("bill-queue-reward") == (second_end, third_end)
    assert [
        order.bill_order_bid for order in load_queued_plan_orders(subscription)
    ] == ["bill-queue-customer", "bill-queue-operator", "bill-queue-reward"]
    assert resolve_plan_queue_tail(subscription) == third_end

    # The running plan is untouched and the stacked credits wait for their cycle.
    assert subscription.product_bid == MONTHLY
    assert subscription.current_period_end_at == period_end
    assert wallet.available_credits == RUNNING_CREDITS
    assert wallet.reserved_credits == MONTHLY_CREDITS + MONTHLY_PRO_CREDITS * 2
    for order_bid, starts_at, ends_at in (
        ("bill-queue-customer", period_end, first_end),
        ("bill-queue-operator", first_end, second_end),
        ("bill-queue-reward", second_end, third_end),
    ):
        grant = _grant(order_bid)
        assert grant.metadata_json["bucket_credit_state"] == "reserved"
        assert grant.consumable_from == starts_at
        assert grant.expires_at == ends_at

    # The subscription names the plan that starts next.
    assert subscription.next_product_bid == MONTHLY
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-customer"


def test_placing_the_queue_again_changes_nothing(
    billing_renewal_app: Flask,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-a",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=20,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-b",
        MONTHLY_PRO,
        REFERRAL_REWARD,
        paid_minutes_ago=10,
    )
    before = {
        order_bid: (_window(order_bid), _order(order_bid).updated_at)
        for order_bid in ("bill-queue-a", "bill-queue-b")
    }
    events_before = BillingRenewalEvent.query.filter_by(
        subscription_bid=SUBSCRIPTION
    ).count()

    queue = rechain_queued_plan_orders(billing_renewal_app, _subscription())
    dao.db.session.commit()

    assert [order.bill_order_bid for order in queue] == ["bill-queue-a", "bill-queue-b"]
    assert before == {
        order_bid: (_window(order_bid), _order(order_bid).updated_at)
        for order_bid in ("bill-queue-a", "bill-queue-b")
    }
    assert (
        BillingRenewalEvent.query.filter_by(subscription_bid=SUBSCRIPTION).count()
        == events_before
    )


def test_a_plan_that_starts_now_moves_the_queue_behind_its_period(
    billing_renewal_app: Flask,
) -> None:
    old_period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=old_period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-waiting",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=30,
    )

    paid_at = _start_plan_now(billing_renewal_app, "bill-overlap-pro", MONTHLY_PRO)

    new_period_end = self_managed_cycle_end(paid_at)
    assert new_period_end > old_period_end
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    bucket = CreditWalletBucket.query.filter_by(wallet_bucket_bid=BUCKET).one()

    # The new plan runs now. What was left of the old one stays usable until
    # the new period ends.
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.current_period_end_at == new_period_end
    assert wallet.available_credits == RUNNING_CREDITS + MONTHLY_PRO_CREDITS
    assert bucket.available_credits == RUNNING_CREDITS + MONTHLY_PRO_CREDITS
    assert bucket.effective_to == new_period_end

    # The plan that waited is kept and starts when the new period ends.
    waiting_end = self_managed_cycle_end_after_boundary(new_period_end)
    waiting_grant = _grant("bill-queue-waiting")
    assert _window("bill-queue-waiting") == (new_period_end, waiting_end)
    assert _order("bill-queue-waiting").metadata_json["preorder_state"] == (
        "pending_effective"
    )
    assert waiting_grant.metadata_json["bucket_credit_state"] == "reserved"
    assert waiting_grant.consumable_from == new_period_end
    assert waiting_grant.expires_at == waiting_end
    assert wallet.reserved_credits == MONTHLY_CREDITS
    assert subscription.next_product_bid == MONTHLY
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-waiting"
    assert resolve_plan_queue_tail(subscription) == waiting_end


def test_a_shorter_plan_that_starts_now_never_cuts_the_running_period(
    billing_renewal_app: Flask,
) -> None:
    yearly_period_end = now_utc() + timedelta(days=200)
    _seed_running_plan(product_bid=YEARLY, period_end=yearly_period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-after-year",
        MONTHLY,
        OPERATOR_GRANT,
        paid_minutes_ago=30,
    )
    waiting_window = _window("bill-queue-after-year")

    paid_at = _start_plan_now(billing_renewal_app, "bill-overlap-month", MONTHLY)

    assert self_managed_cycle_end(paid_at) < yearly_period_end
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    bucket = CreditWalletBucket.query.filter_by(wallet_bucket_bid=BUCKET).one()

    # The plan switches, but the later end date and every credit are kept.
    assert subscription.product_bid == MONTHLY
    assert subscription.current_period_end_at == yearly_period_end
    assert bucket.effective_to == yearly_period_end
    assert wallet.available_credits == RUNNING_CREDITS + MONTHLY_CREDITS
    assert _grant("bill-overlap-month").expires_at == yearly_period_end

    # The period end did not move, so the waiting plan did not either.
    assert waiting_window == (
        yearly_period_end,
        self_managed_cycle_end_after_boundary(yearly_period_end),
    )
    assert _window("bill-queue-after-year") == waiting_window
    assert wallet.reserved_credits == MONTHLY_CREDITS


def _run_boundary(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    boundary_at: datetime,
    *,
    first: int | None = None,
    only: int | None = None,
) -> list[int]:
    """Run the lifecycle events scheduled for one period end.

    ``first`` names the event type that runs before the others and ``only``
    the single event type that runs. Returns the event types that ran.
    """
    monkeypatch.setattr(
        billing_renewal, "now_utc", lambda: boundary_at + timedelta(seconds=2)
    )
    # Event times are stored to the second.
    events = [
        (event.renewal_event_bid, int(event.event_type))
        for event in BillingRenewalEvent.query.filter(
            BillingRenewalEvent.subscription_bid == SUBSCRIPTION,
            BillingRenewalEvent.status == BILLING_RENEWAL_EVENT_STATUS_PENDING,
            BillingRenewalEvent.scheduled_at.between(
                boundary_at - timedelta(seconds=1),
                boundary_at + timedelta(seconds=1),
            ),
        )
        .order_by(BillingRenewalEvent.id.asc())
        .all()
    ]
    if only is not None:
        events = [event for event in events if event[1] == only]
    events.sort(key=lambda event: event[1] != first)
    assert events
    for event_bid, _event_type in events:
        run_billing_renewal_event(app, renewal_event_bid=event_bid)
    return [event_type for _event_bid, event_type in events]


def test_queued_plans_start_one_after_the_other(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-first",
        MONTHLY_PRO,
        REFERRAL_REWARD,
        paid_minutes_ago=20,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-second",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=10,
    )
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)

    _run_boundary(billing_renewal_app, monkeypatch, period_end)

    dao.db.session.expire_all()
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    # The first plan runs with its own credits; the old plan's are expired.
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.current_period_start_at == period_end
    assert subscription.current_period_end_at == first_end
    assert wallet.available_credits == MONTHLY_PRO_CREDITS
    assert wallet.reserved_credits == MONTHLY_CREDITS
    assert _grant("bill-queue-first").metadata_json["bucket_credit_state"] == (
        "available"
    )
    assert _grant("bill-queue-second").metadata_json["bucket_credit_state"] == (
        "reserved"
    )
    assert _window("bill-queue-second") == (first_end, second_end)
    assert subscription.next_product_bid == MONTHLY
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-second"

    _run_boundary(billing_renewal_app, monkeypatch, first_end)

    dao.db.session.expire_all()
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    # Then the second plan runs, and nothing is left waiting.
    assert subscription.product_bid == MONTHLY
    assert subscription.current_period_start_at == first_end
    assert subscription.current_period_end_at == second_end
    assert wallet.available_credits == MONTHLY_CREDITS
    assert wallet.reserved_credits == Decimal(0)
    assert _order("bill-queue-second").metadata_json["preorder_state"] == (
        "effective_applied"
    )
    assert subscription.next_product_bid == ""
    assert "preorder_order_bid" not in subscription.metadata_json
    assert load_queued_plan_orders(subscription) == []
    assert resolve_plan_queue_tail(subscription) == second_end


def _move_clock(monkeypatch: pytest.MonkeyPatch, at: datetime) -> None:
    """Make the billing code and these helpers read ``at`` as the present."""
    modules = [
        module
        for name, module in list(sys.modules.items())
        if name.startswith("flaskr.service.billing") or name == __name__
    ]
    for module in modules:
        if hasattr(module, "now_utc"):
            monkeypatch.setattr(module, "now_utc", lambda: at)


def test_a_plan_first_paid_after_every_waiting_cycle_is_over_starts_on_its_own_cycle(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)
    third_end = self_managed_cycle_end_after_boundary(second_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-waiting",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=5,
    )

    # The period-end worker is so late that the whole cycle of the waiting
    # plan has passed. A checkout quoted before that is paid only now.
    _move_clock(monkeypatch, first_end + timedelta(days=2))
    _stack_plan(
        billing_renewal_app,
        "bill-queue-paid-now",
        MONTHLY_PRO,
        CUSTOMER_PREORDER,
        paid_minutes_ago=1,
        quoted_window=(first_end, second_end),
    )

    dao.db.session.expire_all()
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    # A plan waits only behind something that has not ended, so the payment
    # gives service at once, on the cycle it was quoted.
    assert subscription.current_period_start_at == first_end
    assert subscription.current_period_end_at == second_end
    assert _grant("bill-queue-paid-now").metadata_json.get("bucket_credit_state") != (
        "reserved"
    )
    # The plan that waited loses nothing: it moves behind the new period and
    # keeps a whole cycle and its reserved credits.
    assert [row.bill_order_bid for row in load_queued_plan_orders(subscription)] == [
        "bill-queue-waiting"
    ]
    assert _window("bill-queue-waiting") == (second_end, third_end)
    assert _grant("bill-queue-waiting").metadata_json["bucket_credit_state"] == (
        "reserved"
    )
    assert wallet.reserved_credits == MONTHLY_CREDITS
    assert subscription.next_product_bid == MONTHLY


def test_settling_a_later_plan_again_does_not_start_it_before_the_queue_head(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-first",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=5,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-second",
        MONTHLY_PRO,
        CUSTOMER_PREORDER,
        paid_minutes_ago=3,
    )

    # The period-end worker is far behind: even the second plan's cycle has
    # begun, and no boundary event has run yet.
    _move_clock(monkeypatch, first_end + timedelta(days=2))
    # A payment sync settles the second plan again.
    assert not grant_paid_order_credits(
        billing_renewal_app, _order("bill-queue-second")
    )
    dao.db.session.commit()

    dao.db.session.expire_all()
    subscription = _subscription()
    # Plans start in the order they wait, so the second one still waits.
    assert [row.bill_order_bid for row in load_queued_plan_orders(subscription)] == [
        "bill-queue-first",
        "bill-queue-second",
    ]
    assert subscription.current_period_end_at == period_end
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-first"
    assert "applied_cycle_start_at" not in _order("bill-queue-second").metadata_json
    assert _window("bill-queue-first") == (period_end, first_end)
    assert _window("bill-queue-second") == (first_end, second_end)
    for order_bid in ("bill-queue-first", "bill-queue-second"):
        assert _grant(order_bid).metadata_json["bucket_credit_state"] == "reserved"


@pytest.mark.parametrize(
    "origin", [CUSTOMER_PREORDER, PLAIN_RENEWAL], ids=["preorder", "plain-renewal"]
)
def test_a_plan_paid_after_its_quote_joins_behind_the_plans_already_waiting(
    billing_renewal_app: Flask,
    origin: dict[str, object],
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=period_end)
    monthly = BillingProduct.query.filter_by(product_bid=MONTHLY).one()
    # The checkout is opened while nothing waits, so it is quoted the first
    # place in the queue.
    quote = resolve_stacked_plan_window(_subscription(), monthly)
    assert quote is not None
    assert quote[0] == period_end
    _stack_plan(
        billing_renewal_app,
        "bill-queue-reward-1",
        MONTHLY_PRO,
        REFERRAL_REWARD,
        paid_minutes_ago=30,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-reward-2",
        MONTHLY_PRO,
        REFERRAL_REWARD,
        paid_minutes_ago=20,
    )
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)
    third_end = self_managed_cycle_end_after_boundary(second_end)
    assert _window("bill-queue-reward-2") == (first_end, second_end)

    # Two rewards joined before the checkout is paid.
    _stack_plan(
        billing_renewal_app,
        "bill-queue-late",
        MONTHLY,
        origin,
        paid_minutes_ago=10,
        quoted_window=quote,
    )

    dao.db.session.expire_all()
    subscription = _subscription()
    assert [row.bill_order_bid for row in load_queued_plan_orders(subscription)] == [
        "bill-queue-reward-1",
        "bill-queue-reward-2",
        "bill-queue-late",
    ]
    # The plans that were waiting keep their cycles; the late one is last.
    assert _window("bill-queue-reward-1") == (period_end, first_end)
    assert _window("bill-queue-reward-2") == (first_end, second_end)
    assert _window("bill-queue-late") == (second_end, third_end)
    assert _grant("bill-queue-late").consumable_from == second_end
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-reward-1"


def test_zero_credit_settlement_keeps_its_quote_and_the_existing_queue(
    billing_renewal_app: Flask,
) -> None:
    app = billing_renewal_app
    boundary = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=boundary)
    product = BillingProduct.query.filter_by(product_bid=MONTHLY).one()
    product.credit_amount = 0
    quote = resolve_stacked_plan_window(_subscription(), product)
    assert quote is not None
    _stack_plan(app, "bill-reward", MONTHLY_PRO, REFERRAL_REWARD, paid_minutes_ago=5)
    assert resolve_plan_queue_tail(_subscription()) > quote[0]
    order = make_billing_order(
        bill_order_bid="bill-zero-credit",
        creator_bid=CREATOR,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        product_bid=MONTHLY,
        subscription_bid=SUBSCRIPTION,
        payment_provider="alipay",
        channel="alipay_qr",
        provider_reference_id="ref-zero-credit",
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=now_utc(),
        metadata_json={
            **CUSTOMER_PREORDER["metadata"],
            "renewal_cycle_start_at": to_utc_iso(quote[0]),
            "renewal_cycle_end_at": to_utc_iso(quote[1]),
        },
    )
    dao.db.session.add(order)
    dao.db.session.flush()
    assert grant_paid_order_credits(app, order) is False
    dao.db.session.commit()
    dao.db.session.expire_all()
    assert _window("bill-zero-credit") == quote
    assert _subscription().metadata_json["preorder_order_bid"] == "bill-reward"
    assert load_queued_plan_orders(_subscription()) == [_order("bill-reward")]
    assert CreditWallet.query.one().reserved_credits == MONTHLY_PRO_CREDITS


def test_a_plan_paid_after_its_quoted_cycle_went_to_another_plan_waits_behind_it(
    billing_renewal_app: Flask,
) -> None:
    # The running period has just ended and its event has not run yet.
    period_end = now_utc() - timedelta(hours=1)
    _seed_running_plan(product_bid=MONTHLY, period_end=period_end)
    monthly = BillingProduct.query.filter_by(product_bid=MONTHLY).one()
    # The checkout was opened while nothing waited: it was quoted the cycle
    # that starts at the period end.
    quote = resolve_stacked_plan_window(_subscription(), monthly)
    assert quote is not None
    assert quote[0] == period_end
    # A reward joined before the payment arrived, and took that cycle.
    _stack_plan(
        billing_renewal_app,
        "bill-queue-reward",
        MONTHLY_PRO,
        REFERRAL_REWARD,
        paid_minutes_ago=90,
    )
    reward_end = self_managed_cycle_end_after_boundary(period_end)
    assert _subscription().product_bid == MONTHLY_PRO
    assert _subscription().current_period_end_at == reward_end

    # The payment of the checkout is processed only now.
    _stack_plan(
        billing_renewal_app,
        "bill-queue-late",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=70,
        quoted_window=quote,
    )

    dao.db.session.expire_all()
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    # The reward keeps running with its credits. The paid plan waits for the
    # cycle after it, with its credits reserved.
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.current_period_start_at == period_end
    assert subscription.current_period_end_at == reward_end
    assert wallet.available_credits == MONTHLY_PRO_CREDITS
    assert wallet.reserved_credits == MONTHLY_CREDITS
    assert [row.bill_order_bid for row in load_queued_plan_orders(subscription)] == [
        "bill-queue-late"
    ]
    assert _window("bill-queue-late") == (
        reward_end,
        self_managed_cycle_end_after_boundary(reward_end),
    )
    assert _grant("bill-queue-late").metadata_json["bucket_credit_state"] == (
        "reserved"
    )
    assert _grant("bill-queue-late").consumable_from == reward_end
    assert subscription.next_product_bid == MONTHLY
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-late"


def test_a_plan_paid_after_its_whole_quoted_cycle_waits_behind_the_running_plan(
    billing_renewal_app: Flask,
) -> None:
    # The creator holds a plan that still runs for a long time.
    period_end = now_utc() + timedelta(days=200)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    # A checkout quoted long ago is settled only now, after the whole cycle
    # it was quoted has passed.
    quoted_start = now_utc() - timedelta(days=40)
    quote = (quoted_start, quoted_start + timedelta(days=30))

    _stack_plan(
        billing_renewal_app,
        "bill-queue-very-late",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=5,
        quoted_window=quote,
    )

    dao.db.session.expire_all()
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    # The running plan keeps its period and its credits; the paid plan waits
    # behind it instead of starting at the time of payment.
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.current_period_end_at == period_end
    assert wallet.available_credits == RUNNING_CREDITS
    assert wallet.reserved_credits == MONTHLY_CREDITS
    assert _window("bill-queue-very-late") == (
        period_end,
        self_managed_cycle_end_after_boundary(period_end),
    )
    assert "applied_cycle_start_at" not in _order("bill-queue-very-late").metadata_json
    assert _grant("bill-queue-very-late").metadata_json["bucket_credit_state"] == (
        "reserved"
    )
    assert subscription.next_product_bid == MONTHLY


def test_a_plan_paid_after_its_whole_quoted_cycle_starts_at_payment_when_nothing_runs(
    billing_renewal_app: Flask,
) -> None:
    # The last period ended days ago and nothing waits behind it.
    period_end = now_utc() - timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    quoted_start = now_utc() - timedelta(days=50)
    quote = (quoted_start, quoted_start + timedelta(days=30))

    _stack_plan(
        billing_renewal_app,
        "bill-queue-very-late",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=5,
        quoted_window=quote,
    )

    dao.db.session.expire_all()
    order = _order("bill-queue-very-late")
    subscription = _subscription()
    # There is no plan to wait behind, so the creator gets a whole cycle from
    # the payment and not the rest of one that began at the old period end.
    assert (
        extract_order_metadata_datetime(order.metadata_json, "applied_cycle_start_at")
        == order.paid_at
    )
    assert subscription.product_bid == MONTHLY
    assert subscription.current_period_start_at == order.paid_at
    assert subscription.current_period_end_at == self_managed_cycle_end(order.paid_at)
    assert _grant("bill-queue-very-late").metadata_json["bucket_credit_state"] != (
        "reserved"
    )


@pytest.mark.usefixtures("billing_renewal_app")
@pytest.mark.parametrize(
    ("billing_provider", "moved"),
    [("alipay", True), ("manual", True), ("stripe", False)],
)
def test_only_a_self_managed_period_end_counts_as_moved(
    billing_provider: str, moved: bool
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(
        product_bid=MONTHLY, period_end=period_end, billing_provider=billing_provider
    )

    # A provider-managed period follows its provider, so an event of an
    # earlier boundary runs there as it did before plans could be stacked.
    assert (
        billing_renewal._boundary_has_moved(
            _subscription(), period_end - timedelta(days=3)
        )
        is moved
    )
    assert billing_renewal._boundary_has_moved(_subscription(), period_end) is False


def test_a_cancellation_of_a_period_end_that_has_moved_waits_for_the_new_end(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=old_period_end)
    subscription = _subscription()
    subscription.cancel_at_period_end = 1
    dao.db.session.commit()
    # A plan that starts now extends the period past its old end.
    paid_at = _start_plan_now(billing_renewal_app, "bill-queue-upgrade", MONTHLY_PRO)
    new_period_end = self_managed_cycle_end(paid_at)
    assert new_period_end > old_period_end
    # A worker had claimed the cancellation of the old end before the period
    # moved, so rescheduling could not cancel it.
    dao.db.session.add(
        create_renewal_event(
            "renewal-plan-queue-stale-cancel",
            SUBSCRIPTION,
            CREATOR,
            event_type=BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
            scheduled_at=old_period_end,
        )
    )
    dao.db.session.commit()
    monkeypatch.setattr(
        billing_renewal, "now_utc", lambda: old_period_end + timedelta(seconds=2)
    )

    payload = run_billing_renewal_event(
        billing_renewal_app, renewal_event_bid="renewal-plan-queue-stale-cancel"
    )

    assert payload.status == "already_applied"
    dao.db.session.expire_all()
    subscription = _subscription()
    # The plan paid for keeps running to its own end, where the cancellation
    # is still due.
    assert subscription.status == BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED
    assert subscription.cancel_at_period_end == 1
    assert subscription.current_period_end_at == new_period_end
    pending = BillingRenewalEvent.query.filter_by(
        subscription_bid=SUBSCRIPTION,
        event_type=BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
        status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
    ).all()
    assert [event.scheduled_at for event in pending] == [
        new_period_end.replace(microsecond=0)
    ]


@pytest.mark.parametrize(
    "event_type",
    [BILLING_RENEWAL_EVENT_TYPE_EXPIRE, BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE],
    ids=["expire-event", "downgrade-event"],
)
def test_an_event_of_a_period_end_that_has_moved_starts_and_expires_nothing(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    event_type: int,
) -> None:
    old_period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=old_period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-waiting",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=20,
    )
    # A plan that starts now extends the period past its old end.
    paid_at = _start_plan_now(billing_renewal_app, "bill-queue-upgrade", MONTHLY_PRO)
    new_period_end = self_managed_cycle_end(paid_at)
    assert new_period_end > old_period_end
    waiting_window = _window("bill-queue-waiting")
    assert waiting_window[0] == new_period_end
    # A worker had claimed the event of the old end before the period moved,
    # so rescheduling could not cancel it.
    dao.db.session.add(
        create_renewal_event(
            "renewal-plan-queue-stale",
            SUBSCRIPTION,
            CREATOR,
            event_type=event_type,
            scheduled_at=old_period_end,
        )
    )
    dao.db.session.commit()
    monkeypatch.setattr(
        billing_renewal, "now_utc", lambda: old_period_end + timedelta(seconds=2)
    )
    placed_again: list[str] = []
    monkeypatch.setattr(
        billing_renewal,
        "rechain_queued_plan_orders",
        lambda _app, subscription, **_kwargs: placed_again.append(
            subscription.subscription_bid
        ),
    )

    payload = run_billing_renewal_event(
        billing_renewal_app, renewal_event_bid="renewal-plan-queue-stale"
    )

    assert payload.status == "already_applied"
    # A late event writes nothing: the queue is not even placed again.
    assert placed_again == []
    dao.db.session.expire_all()
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    # The plan that started now still runs, and the waiting plan still waits.
    assert subscription.status == BILLING_SUBSCRIPTION_STATUS_ACTIVE
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.current_period_end_at == new_period_end
    assert _window("bill-queue-waiting") == waiting_window
    assert _grant("bill-queue-waiting").metadata_json["bucket_credit_state"] == (
        "reserved"
    )
    assert wallet.reserved_credits == MONTHLY_CREDITS
    assert wallet.available_credits == RUNNING_CREDITS + MONTHLY_PRO_CREDITS
    assert subscription.next_product_bid == MONTHLY


@pytest.mark.parametrize(
    "first",
    [BILLING_RENEWAL_EVENT_TYPE_EXPIRE, BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE],
    ids=["expire-first", "downgrade-first"],
)
def test_one_boundary_starts_one_plan_whichever_event_runs_first(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    first: int,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-first",
        MONTHLY_PRO,
        CUSTOMER_PREORDER,
        paid_minutes_ago=20,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-second",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=10,
    )
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)

    ran = _run_boundary(billing_renewal_app, monkeypatch, period_end, first=first)

    # Both events of the boundary ran, in the order under test.
    assert ran[0] == first
    assert {
        BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
        BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    } <= set(ran)
    dao.db.session.expire_all()
    subscription = _subscription()
    wallet = CreditWallet.query.filter_by(creator_bid=CREATOR).one()
    # Only the first plan started. The second still waits behind it.
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.current_period_start_at == period_end
    assert subscription.current_period_end_at == first_end
    assert wallet.available_credits == MONTHLY_PRO_CREDITS
    assert wallet.reserved_credits == MONTHLY_CREDITS
    assert _grant("bill-queue-second").metadata_json["bucket_credit_state"] == (
        "reserved"
    )
    assert "applied_cycle_start_at" not in _order("bill-queue-second").metadata_json
    assert _window("bill-queue-second") == (first_end, second_end)
    assert subscription.next_product_bid == MONTHLY


@pytest.mark.parametrize(
    "first",
    [BILLING_RENEWAL_EVENT_TYPE_EXPIRE, BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE],
    ids=["expire-first", "downgrade-first"],
)
def test_a_boundary_event_that_corrects_the_next_plan_still_runs_once(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    first: int,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY, period_end=period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-first",
        MONTHLY_PRO,
        CUSTOMER_PREORDER,
        paid_minutes_ago=20,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-second",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=10,
    )
    first_end = self_managed_cycle_end_after_boundary(period_end)
    # The subscription names the wrong plan as its next one, as a queue laid
    # out under older rules could. The event finds that out while it runs,
    # names the head and syncs the lifecycle events in the middle of its work.
    subscription = _subscription()
    subscription.next_product_bid = MONTHLY
    subscription.metadata_json = {
        **subscription.metadata_json,
        "preorder_order_bid": "bill-queue-second",
    }
    dao.db.session.add(subscription)
    dao.db.session.commit()

    ran = _run_boundary(billing_renewal_app, monkeypatch, period_end, first=first)

    assert ran[0] == first
    dao.db.session.expire_all()
    subscription = _subscription()
    # The head started once, and the plan behind it still waits.
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.current_period_start_at == period_end
    assert subscription.current_period_end_at == first_end
    assert _order("bill-queue-first").metadata_json["preorder_state"] == (
        "effective_applied"
    )
    assert _order("bill-queue-second").metadata_json["preorder_state"] == (
        "pending_effective"
    )
    assert _grant("bill-queue-second").metadata_json["bucket_credit_state"] == (
        "reserved"
    )
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-second"
    # The sync replaced or duplicated no event of the boundary being worked
    # on: one row per event type, the event that started the plan finished,
    # and the other one is closed because the period it was for has moved.
    boundary_events = BillingRenewalEvent.query.filter(
        BillingRenewalEvent.subscription_bid == SUBSCRIPTION,
        BillingRenewalEvent.scheduled_at.between(
            period_end - timedelta(seconds=1), period_end + timedelta(seconds=1)
        ),
    ).all()
    status_by_type = {
        int(event.event_type): int(event.status) for event in boundary_events
    }
    assert len(status_by_type) == len(boundary_events) == 2
    assert status_by_type[first] == BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED
    assert set(status_by_type.values()) <= {
        BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED,
        BILLING_RENEWAL_EVENT_STATUS_CANCELED,
    }


@pytest.mark.parametrize(
    "only",
    [BILLING_RENEWAL_EVENT_TYPE_EXPIRE, BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE],
    ids=["expire-event", "downgrade-event"],
)
def test_a_paid_preorder_without_reserved_credits_still_starts_at_its_boundary(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    only: int,
) -> None:
    """A preorder paid under older rules may hold no reserved credit entry.

    Only the start of the plan is checked. An order without a credit entry
    releases no credits at its boundary, before this change and after it;
    issuing a missing grant is not part of the queue.
    """
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    next_end = self_managed_cycle_end_after_boundary(period_end)
    paid_at = now_utc() - timedelta(minutes=10)
    order = make_billing_order(
        bill_order_bid="bill-queue-legacy",
        creator_bid=CREATOR,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        product_bid=MONTHLY,
        subscription_bid=SUBSCRIPTION,
        payment_provider="alipay",
        channel="alipay_qr",
        provider_reference_id="ref-bill-queue-legacy",
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=paid_at,
        metadata_json={
            **CUSTOMER_PREORDER["metadata"],
            "renewal_cycle_start_at": to_utc_iso(period_end),
            "renewal_cycle_end_at": to_utc_iso(next_end),
        },
        created_at=paid_at,
        updated_at=paid_at,
    )
    subscription = _subscription()
    mark_subscription_preorder_pending(subscription, order)
    dao.db.session.add_all([order, subscription])
    dao.db.session.flush()
    sync_subscription_lifecycle_events(billing_renewal_app, subscription)
    dao.db.session.commit()
    # It holds no credit entry, and waits because the subscription names it.
    assert CreditLedgerEntry.query.count() == 0
    assert [row.bill_order_bid for row in load_queued_plan_orders(_subscription())] == [
        "bill-queue-legacy"
    ]

    _run_boundary(billing_renewal_app, monkeypatch, period_end, only=only)

    dao.db.session.expire_all()
    subscription = _subscription()
    assert subscription.product_bid == MONTHLY
    assert subscription.current_period_start_at == period_end
    assert subscription.current_period_end_at == next_end
    assert subscription.next_product_bid == ""
    assert _order("bill-queue-legacy").metadata_json["preorder_state"] == (
        "effective_applied"
    )


def test_a_waiting_order_without_a_cycle_holds_no_place_in_the_queue(
    billing_renewal_app: Flask, caplog: pytest.LogCaptureFixture
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-broken",
        MONTHLY,
        CUSTOMER_PREORDER,
        paid_minutes_ago=5,
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-sound",
        MONTHLY_PRO,
        CUSTOMER_PREORDER,
        paid_minutes_ago=3,
    )
    # The plan of the first order left the catalog and the order lost the
    # end of the cycle it stored, so nothing can say how long it runs.
    broken = _order("bill-queue-broken")
    broken.product_bid = "bill-product-gone"
    broken.metadata_json = {
        key: value
        for key, value in broken.metadata_json.items()
        if key != "renewal_cycle_end_at"
    }
    dao.db.session.add(broken)
    dao.db.session.commit()

    subscription = _subscription()
    with caplog.at_level("WARNING"):
        queue = rechain_queued_plan_orders(billing_renewal_app, subscription)
    dao.db.session.commit()

    # Every reader of the queue sees the same head: the order that can start.
    assert [row.bill_order_bid for row in queue] == ["bill-queue-sound"]
    assert not waits_behind_another_plan(subscription, _order("bill-queue-sound"))
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-sound"
    assert _window("bill-queue-sound") == (
        period_end,
        self_managed_cycle_end_after_boundary(period_end),
    )
    assert resolve_plan_queue_tail(subscription) == (
        self_managed_cycle_end_after_boundary(period_end)
    )
    # The order that cannot be placed is reported, and keeps its credits.
    assert "bill-queue-broken" in caplog.text
    assert _grant("bill-queue-broken").metadata_json["bucket_credit_state"] == (
        "reserved"
    )


def test_resolving_the_expiry_of_a_plan_again_after_a_later_plan_started_does_not_extend_it(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_running_plan(
        product_bid=MONTHLY_PRO, period_end=now_utc() + timedelta(days=10)
    )
    monthly = BillingProduct.query.filter_by(product_bid=MONTHLY).one()
    earlier_start = _start_plan_now(billing_renewal_app, "bill-queue-earlier", MONTHLY)
    dao.db.session.expire_all()
    earlier_end = _subscription().current_period_end_at
    assert earlier_end == _grant("bill-queue-earlier").expires_at

    # Five days on, another plan starts now and moves the period end out.
    _move_clock(monkeypatch, earlier_start + timedelta(days=5))
    _start_plan_now(billing_renewal_app, "bill-queue-later", MONTHLY)
    dao.db.session.expire_all()
    assert _subscription().current_period_end_at > earlier_end

    # A repair that resolves the earlier plan's credit window again reads the
    # subscription as it is now, and still returns the end the plan was given.
    assert (
        resolve_credit_bucket_effective_to(
            order=_order("bill-queue-earlier"),
            product=monthly,
            effective_from=earlier_start,
        )
        == earlier_end
    )


@pytest.mark.usefixtures("billing_renewal_app")
def test_resolving_the_expiry_of_an_older_plan_order_again_does_not_extend_it() -> None:
    """Repairs resolve the credit window of orders that were granted long ago."""
    period_end = now_utc() + timedelta(days=300)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    monthly = BillingProduct.query.filter_by(product_bid=MONTHLY).one()

    def started(order_bid: str, paid_at: datetime, order_type: int) -> BillingOrder:
        return make_billing_order(
            bill_order_bid=order_bid,
            creator_bid=CREATOR,
            order_type=order_type,
            product_bid=MONTHLY,
            subscription_bid=SUBSCRIPTION,
            payment_provider="alipay",
            channel="alipay_qr",
            provider_reference_id=f"ref-{order_bid}",
            status=BILLING_ORDER_STATUS_PAID,
            paid_at=paid_at,
            metadata_json={"checkout_type": "subscription"},
            created_at=paid_at,
            updated_at=paid_at,
        )

    # These plans started before the running period did. Their credits ended
    # with their own cycle, whatever the subscription holds today.
    long_ago = now_utc() - timedelta(days=90)
    for order_type in (
        BILLING_ORDER_TYPE_SUBSCRIPTION_START,
        BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    ):
        assert resolve_credit_bucket_effective_to(
            order=started("bill-queue-long-ago", long_ago, order_type),
            product=monthly,
            effective_from=long_ago,
        ) == self_managed_cycle_end(long_ago)

    # A plan that starts inside the running period is the one the rule is for.
    today = now_utc()
    assert (
        resolve_credit_bucket_effective_to(
            order=started(
                "bill-queue-today", today, BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
            ),
            product=monthly,
            effective_from=today,
        )
        == period_end
    )


def _seed_named_preorder_without_credits(
    cycle_start: datetime, cycle_end: datetime
) -> None:
    """Seed a preorder paid under older rules: named as next, without credits."""
    paid_at = now_utc() - timedelta(minutes=10)
    order = make_billing_order(
        bill_order_bid="bill-queue-legacy",
        creator_bid=CREATOR,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        product_bid=MONTHLY,
        subscription_bid=SUBSCRIPTION,
        payment_provider="alipay",
        channel="alipay_qr",
        provider_reference_id="ref-bill-queue-legacy",
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=paid_at,
        metadata_json={
            **CUSTOMER_PREORDER["metadata"],
            "renewal_cycle_start_at": to_utc_iso(cycle_start),
            "renewal_cycle_end_at": to_utc_iso(cycle_end),
        },
        created_at=paid_at,
        updated_at=paid_at,
    )
    subscription = _subscription()
    mark_subscription_preorder_pending(subscription, order)
    dao.db.session.add_all([order, subscription])
    dao.db.session.commit()


def test_a_plan_paid_later_does_not_take_the_place_of_a_named_preorder_without_credits(
    billing_renewal_app: Flask,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)
    _seed_named_preorder_without_credits(period_end, first_end)

    # Another preorder is paid while the older one still waits.
    _stack_plan(
        billing_renewal_app,
        "bill-queue-new",
        MONTHLY_PRO,
        CUSTOMER_PREORDER,
        paid_minutes_ago=1,
    )

    dao.db.session.expire_all()
    subscription = _subscription()
    # The paid plan that waited first is still first, and still named.
    assert [row.bill_order_bid for row in load_queued_plan_orders(subscription)] == [
        "bill-queue-legacy",
        "bill-queue-new",
    ]
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-legacy"
    assert subscription.next_product_bid == MONTHLY
    assert _window("bill-queue-legacy") == (period_end, first_end)
    assert _window("bill-queue-new") == (first_end, second_end)
    assert _grant("bill-queue-new").consumable_from == first_end


def test_a_named_preorder_keeps_its_place_when_its_credits_are_issued_later(
    billing_renewal_app: Flask,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)
    _seed_named_preorder_without_credits(period_end, first_end)
    _stack_plan(
        billing_renewal_app,
        "bill-queue-new",
        MONTHLY_PRO,
        CUSTOMER_PREORDER,
        paid_minutes_ago=1,
    )

    # A payment sync settles the older preorder again and issues the credits
    # it never had, after the newer plan reserved its own.
    assert grant_paid_order_credits(billing_renewal_app, _order("bill-queue-legacy"))
    dao.db.session.commit()

    dao.db.session.expire_all()
    subscription = _subscription()
    assert _grant("bill-queue-legacy").id > _grant("bill-queue-new").id
    # The plan that was promised the next cycle keeps it.
    assert [row.bill_order_bid for row in load_queued_plan_orders(subscription)] == [
        "bill-queue-legacy",
        "bill-queue-new",
    ]
    assert subscription.metadata_json["preorder_order_bid"] == "bill-queue-legacy"
    assert _window("bill-queue-legacy") == (period_end, first_end)
    assert _window("bill-queue-new") == (first_end, second_end)
    assert _grant("bill-queue-legacy").consumable_from == period_end
    assert _grant("bill-queue-new").consumable_from == first_end


def test_a_named_preorder_without_credits_keeps_its_place_beside_a_reward(
    billing_renewal_app: Flask,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    first_end = self_managed_cycle_end_after_boundary(period_end)
    second_end = self_managed_cycle_end_after_boundary(first_end)
    # A reward was reserved first; both orders were written for the same
    # boundary under older rules.
    _stack_plan(
        billing_renewal_app,
        "bill-queue-reward",
        MONTHLY_PRO,
        REFERRAL_REWARD,
        paid_minutes_ago=60,
    )
    _seed_named_preorder_without_credits(period_end, first_end)

    # Placing the queue twice must not drop the order without credits: it
    # stays the named next plan, so it stays in the queue.
    for _ in range(2):
        rechain_queued_plan_orders(billing_renewal_app, _subscription())
        dao.db.session.commit()
        dao.db.session.expire_all()
        subscription = _subscription()
        assert [
            row.bill_order_bid for row in load_queued_plan_orders(subscription)
        ] == ["bill-queue-legacy", "bill-queue-reward"]
        assert subscription.metadata_json["preorder_order_bid"] == ("bill-queue-legacy")
        assert _window("bill-queue-legacy") == (period_end, first_end)
        assert _window("bill-queue-reward") == (first_end, second_end)
        # A plan stacked next cannot take the cycle of either order.
        assert resolve_plan_queue_tail(subscription) == second_end


def test_an_old_paid_order_without_credits_waits_only_when_it_is_named(
    billing_renewal_app: Flask,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    paid_at = now_utc() - timedelta(days=400)
    dao.db.session.add(
        make_billing_order(
            bill_order_bid="bill-queue-old",
            creator_bid=CREATOR,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            product_bid=MONTHLY,
            subscription_bid=SUBSCRIPTION,
            payment_provider="alipay",
            channel="alipay_qr",
            provider_reference_id="ref-bill-queue-old",
            status=BILLING_ORDER_STATUS_PAID,
            paid_at=paid_at,
            metadata_json={
                **CUSTOMER_PREORDER["metadata"],
                "renewal_cycle_start_at": to_utc_iso(paid_at),
                "renewal_cycle_end_at": to_utc_iso(paid_at + timedelta(days=30)),
            },
            created_at=paid_at,
            updated_at=paid_at,
        )
    )
    dao.db.session.commit()

    subscription = _subscription()
    assert load_queued_plan_orders(subscription) == []
    assert rechain_queued_plan_orders(billing_renewal_app, subscription) == []
    assert resolve_plan_queue_tail(subscription) == period_end
    assert subscription.next_product_bid == ""


def test_a_plan_change_scheduled_without_an_order_is_applied_at_the_boundary(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Older rules scheduled a plan change by naming the next plan alone."""
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    subscription = _subscription()
    subscription.next_product_bid = MONTHLY
    dao.db.session.add(subscription)
    dao.db.session.flush()
    sync_subscription_lifecycle_events(billing_renewal_app, subscription)
    dao.db.session.commit()

    # Placing the queue leaves a pointer alone that names no order.
    assert rechain_queued_plan_orders(billing_renewal_app, _subscription()) == []
    dao.db.session.commit()
    assert _subscription().next_product_bid == MONTHLY

    _run_boundary(
        billing_renewal_app,
        monkeypatch,
        period_end,
        only=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    )

    dao.db.session.expire_all()
    subscription = _subscription()
    assert subscription.product_bid == MONTHLY
    assert subscription.next_product_bid == ""


@pytest.mark.parametrize(
    "origins",
    [
        (REFERRAL_REWARD,),
        (OPERATOR_GRANT,),
        (PLAIN_RENEWAL,),
        (CUSTOMER_PREORDER, REFERRAL_REWARD),
    ],
    ids=["reward", "operator", "plain-renewal", "purchase-then-reward"],
)
def test_a_scheduled_plan_change_survives_the_queue(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    origins: tuple[dict[str, object], ...],
) -> None:
    """A paid plan gets its full cycle before an older orderless change."""
    app = billing_renewal_app
    boundary = now_utc() + timedelta(days=10)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=boundary)
    subscription = _subscription()
    subscription.next_product_bid = MONTHLY
    sync_subscription_lifecycle_events(app, subscription)
    dao.db.session.commit()

    for index, origin in enumerate(origins):
        _stack_plan(
            app,
            f"bill-waiting-{index}",
            MONTHLY_PRO,
            origin,
            paid_minutes_ago=10 - index,
        )
    for index in range(len(origins)):
        rechain_queued_plan_orders(app, _subscription())
        dao.db.session.commit()
        assert _subscription().next_product_bid == MONTHLY_PRO
        assert (
            _subscription().metadata_json["preorder_order_bid"]
            == f"bill-waiting-{index}"
        )
        _run_boundary(app, monkeypatch, boundary)
        dao.db.session.expire_all()
        boundary = self_managed_cycle_end_after_boundary(boundary)
        assert _subscription().product_bid == MONTHLY_PRO
        assert _subscription().current_period_end_at == boundary
        assert (
            _grant(f"bill-waiting-{index}").metadata_json["bucket_credit_state"]
            == "available"
        )
        assert CreditWallet.query.one().available_credits == MONTHLY_PRO_CREDITS

    assert load_queued_plan_orders(_subscription()) == []
    assert _subscription().next_product_bid == MONTHLY
    assert "preorder_order_bid" not in _subscription().metadata_json

    # An order can be settled again after its plan has started.
    # Replaying the running order must leave the restored change in place.
    _move_clock(
        monkeypatch, _subscription().current_period_start_at + timedelta(days=1)
    )
    last_order = _order(f"bill-waiting-{len(origins) - 1}")
    assert grant_paid_order_credits(app, last_order) is False
    dao.db.session.commit()
    dao.db.session.expire_all()
    assert _subscription().next_product_bid == MONTHLY
    assert _subscription().product_bid == MONTHLY_PRO
    assert _subscription().current_period_end_at == boundary
    assert CreditWallet.query.one().available_credits == MONTHLY_PRO_CREDITS
    assert CreditWallet.query.one().reserved_credits == 0

    _run_boundary(
        app, monkeypatch, boundary, only=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE
    )
    dao.db.session.expire_all()
    assert _subscription().product_bid == MONTHLY
    assert _subscription().next_product_bid == ""
    assert rechain_queued_plan_orders(app, _subscription()) == []
    assert _subscription().next_product_bid == ""
    assert BillingOrder.query.count() == len(origins)


@pytest.mark.parametrize(
    "origin", [PLAIN_RENEWAL, CUSTOMER_PREORDER], ids=["plain-renewal", "preorder"]
)
def test_late_payment_keeps_an_orderless_change_for_the_next_boundary(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    origin: dict[str, object],
) -> None:
    app = billing_renewal_app
    period_end = now_utc() - timedelta(days=40)
    _seed_running_plan(product_bid=MONTHLY_PRO, period_end=period_end)
    _subscription().next_product_bid = MONTHLY
    dao.db.session.commit()
    _stack_plan(
        app,
        "bill-late-renewal",
        MONTHLY_PRO,
        origin,
        paid_minutes_ago=5,
        quoted_window=(period_end, period_end + timedelta(days=30)),
    )
    dao.db.session.expire_all()
    order = _order("bill-late-renewal")
    subscription = _subscription()
    assert subscription.current_period_start_at == order.paid_at
    assert subscription.product_bid == MONTHLY_PRO
    assert subscription.next_product_bid == MONTHLY
    assert load_queued_plan_orders(subscription) == []
    _run_boundary(
        app,
        monkeypatch,
        subscription.current_period_end_at,
        only=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    )
    dao.db.session.expire_all()
    assert _subscription().product_bid == MONTHLY
    assert _subscription().next_product_bid == ""


def test_immediate_upgrade_supersedes_a_change_saved_behind_a_preorder(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_renewal_app
    _seed_running_plan(
        product_bid=MONTHLY_PRO, period_end=now_utc() + timedelta(days=10)
    )
    _subscription().next_product_bid = MONTHLY
    dao.db.session.commit()
    _stack_plan(app, "bill-pro", MONTHLY_PRO, CUSTOMER_PREORDER, paid_minutes_ago=10)

    _start_plan_now(app, "bill-upgrade", YEARLY)
    subscription = _subscription()
    assert subscription.product_bid == YEARLY
    assert subscription.next_product_bid == MONTHLY_PRO
    assert subscription.metadata_json["preorder_order_bid"] == "bill-pro"
    _run_boundary(app, monkeypatch, subscription.current_period_end_at)

    dao.db.session.expire_all()
    assert _subscription().product_bid == MONTHLY_PRO
    assert _grant("bill-pro").metadata_json["bucket_credit_state"] == "available"
    assert _subscription().next_product_bid == ""
    assert "preorder_order_bid" not in _subscription().metadata_json
    assert not BillingRenewalEvent.query.filter_by(
        subscription_bid=SUBSCRIPTION,
        event_type=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
        status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
    ).count()


def test_a_provider_managed_subscription_has_no_plan_queue(
    billing_renewal_app: Flask,
) -> None:
    period_end = now_utc() + timedelta(days=10)
    _seed_running_plan(
        product_bid=MONTHLY,
        period_end=period_end,
        billing_provider="stripe",
    )
    product = BillingProduct.query.filter_by(product_bid=MONTHLY).one()
    subscription = _subscription()

    # The provider owns the cycle: nothing is placed behind it here.
    assert rechain_queued_plan_orders(billing_renewal_app, subscription) == []
    assert resolve_plan_queue_tail(subscription) == period_end
    assert subscription.next_product_bid == ""
    assert resolve_stacked_plan_window(subscription, product) == (
        period_end,
        self_managed_cycle_end_after_boundary(period_end),
    )


def _apply_stripe_subscription_event(
    app: Flask, *, period_start: datetime, period_end: datetime
) -> None:
    subscription = _subscription()
    assert apply_billing_subscription_provider_update(
        app,
        subscription,
        provider="stripe",
        event_type="customer.subscription.updated",
        payload={"created": timegm(now_utc().timetuple()) + 1},
        data_object={
            "id": "sub_plan_queue",
            "customer": "cus_plan_queue",
            "status": "active",
            "current_period_start": timegm(period_start.timetuple()),
            "current_period_end": timegm(period_end.timetuple()),
        },
    )
    dao.db.session.add(subscription)
    dao.db.session.commit()


def _pay_stripe_upgrade(app: Flask, *, paid_at: datetime) -> None:
    order = make_billing_order(
        bill_order_bid="bill-queue-stripe-upgrade",
        creator_bid=CREATOR,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        product_bid=MONTHLY_PRO,
        subscription_bid=SUBSCRIPTION,
        payment_provider="stripe",
        channel="checkout_session",
        provider_reference_id="cs_bill-queue-stripe-upgrade",
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=paid_at,
        metadata_json={"checkout_type": "subscription", "effective_mode": "immediate"},
        created_at=paid_at,
        updated_at=paid_at,
    )
    dao.db.session.add(order)
    dao.db.session.flush()
    assert grant_paid_order_credits(app, order) is True
    dao.db.session.commit()


@pytest.mark.parametrize(
    "order_first", [True, False], ids=["order-paid-first", "subscription-event-first"]
)
def test_rewards_that_wait_when_stripe_takes_the_subscription_over_follow_its_period(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    order_first: bool,
) -> None:
    # Stripe reports whole seconds.
    started_at = now_utc().replace(microsecond=0)
    _seed_running_plan(product_bid=MONTHLY, period_end=started_at + timedelta(days=10))
    _subscription().next_product_bid = YEARLY
    dao.db.session.commit()
    # A Stripe upgrade checkout was opened while nothing waited. Rewards are
    # never refused, so two join the queue before that checkout is paid.
    for order_bid, paid_minutes_ago in (
        ("bill-queue-first", 5),
        ("bill-queue-second", 3),
    ):
        _stack_plan(
            billing_renewal_app,
            order_bid,
            MONTHLY,
            REFERRAL_REWARD,
            paid_minutes_ago=paid_minutes_ago,
        )

    stripe_period_end = started_at + timedelta(days=30)
    steps = [
        lambda: _pay_stripe_upgrade(billing_renewal_app, paid_at=started_at),
        lambda: _apply_stripe_subscription_event(
            billing_renewal_app,
            period_start=started_at,
            period_end=stripe_period_end,
        ),
    ]
    for step in steps if order_first else reversed(steps):
        step()
        # Even if the subscription event arrives first, the provider must
        # never see the old scheduled change as the next product.
        if _subscription().billing_provider == "stripe":
            assert _subscription().next_product_bid == ""

    dao.db.session.expire_all()
    subscription = _subscription()
    period_end = subscription.current_period_end_at
    assert subscription.billing_provider == "stripe"
    # The rewards wait behind the period Stripe owns, one after the other,
    # and keep their reserved credits.
    first_end = self_managed_cycle_end_after_boundary(period_end)
    assert _window("bill-queue-first") == (period_end, first_end)
    assert _window("bill-queue-second")[0] == first_end
    for order_bid in ("bill-queue-first", "bill-queue-second"):
        grant = _grant(order_bid)
        assert grant.metadata_json["bucket_credit_state"] == "reserved"
        assert (grant.consumable_from, grant.expires_at) == _window(order_bid)
    # Stripe decides the next plan, so the subscription names no waiting order.
    assert subscription.next_product_bid == ""
    assert "preorder_order_bid" not in subscription.metadata_json

    # The period end starts the first reward, as it does for a reward granted
    # on a Stripe subscription.
    _run_boundary(
        billing_renewal_app,
        monkeypatch,
        period_end,
        only=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    )
    dao.db.session.expire_all()
    assert _grant("bill-queue-first").metadata_json["bucket_credit_state"] != "reserved"
    assert _grant("bill-queue-second").metadata_json["bucket_credit_state"] == (
        "reserved"
    )


def test_a_reward_granted_on_a_stripe_subscription_stays_at_its_period_end(
    billing_renewal_app: Flask,
) -> None:
    started_at = now_utc().replace(microsecond=0)
    period_end = started_at + timedelta(days=10)
    _seed_running_plan(
        product_bid=MONTHLY_PRO, period_end=period_end, billing_provider="stripe"
    )
    _stack_plan(
        billing_renewal_app,
        "bill-queue-reward",
        MONTHLY,
        REFERRAL_REWARD,
        paid_minutes_ago=5,
    )
    placed = _window("bill-queue-reward")
    assert placed[0] == period_end

    # Stripe reports the running period again, and then the next one.
    for period_start, next_end in (
        (started_at - timedelta(days=5), period_end),
        (period_end, period_end + timedelta(days=30)),
    ):
        _apply_stripe_subscription_event(
            billing_renewal_app, period_start=period_start, period_end=next_end
        )
        dao.db.session.expire_all()
        assert _window("bill-queue-reward") == placed

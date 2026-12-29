"""Exercise operator plan grants through the persisted renewal events."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.billing import checkout, manual_plan_grants, renewal
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
)
from flaskr.service.billing.models import (
    BillingOrder,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.billing.paid_order_grants import grant_paid_order_credits
from flaskr.service.billing.plan_grant_schedule import next_plan_grant_start
from flaskr.service.billing.referral_plan_rewards import (
    ReferralPlanRewardRequest,
    grant_referral_plan_reward,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.util.datetime import now_utc, to_utc_iso

from tests.common.fixtures.model_factories import make_billing_order
from tests.service.billing.billing_write_routes_test_helpers import seed_creator_user

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

pytest_plugins = ["tests.service.billing.renewal_execution_app_fixture"]

MONTH = "bill-product-plan-monthly"
PRO = "bill-product-plan-monthly-pro"
YEAR = "bill-product-plan-yearly"


@pytest.fixture(autouse=True)
def _seed_grant_target(billing_renewal_app: Flask) -> None:
    seed_creator_user(billing_renewal_app, creator_bid="operator-plan-target")


def _grant(
    app: Flask, key: str, product: str = MONTH, *, immediate: bool = False
) -> manual_plan_grants.ManualPlanGrantResult:
    return manual_plan_grants.grant_manual_plan_to_user(
        app,
        user_bid="operator-plan-target",
        operator_user_bid="operator",
        product_bid=product,
        request_id=key,
        effective_mode="immediate" if immediate else "after_current",
    )


def _run_boundary(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    boundary: datetime,
    *,
    event_type: int = BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
) -> str:
    event = BillingRenewalEvent.query.filter_by(
        event_type=event_type,
        scheduled_at=boundary,
        status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
    ).one()
    bid = event.renewal_event_bid
    monkeypatch.setattr(renewal, "now_utc", lambda: boundary)
    result = renewal.run_billing_renewal_event(app, renewal_event_bid=bid)
    assert result.status == "applied"
    assert (
        renewal.run_billing_renewal_event(app, renewal_event_bid=bid).status
        != "applied"
    )
    return result.bill_order_bid


def test_operator_grants_release_one_cycle_at_a_time(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    notifications = Mock(return_value={})
    monkeypatch.setattr(
        manual_plan_grants, "stage_credit_granted_notification_for_order", notifications
    )
    monkeypatch.setattr(
        renewal, "_stage_credit_granted_notification_for_order", notifications
    )
    original = _grant(app, "original")
    assert notifications.call_count == 1
    notifications.reset_mock()
    second = _grant(app, "second", PRO)
    third = _grant(app, "third")
    assert notifications.call_count == 0
    assert second.current_period_start_at == original.current_period_end_at
    assert third.current_period_start_at == second.current_period_end_at
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 105
    assert CreditWalletBucket.query.one().source_bid == original.bill_order_bid

    for grant, available, reserved in [(second, 100, 5), (third, 5, 0)]:
        assert (
            _run_boundary(app, monkeypatch, grant.current_period_start_at)
            == grant.bill_order_bid
        )
        subscription = BillingSubscription.query.one()
        assert subscription.product_bid == grant.product_bid
        assert subscription.current_period_start_at == grant.current_period_start_at
        assert subscription.current_period_end_at == grant.current_period_end_at
        assert CreditWalletBucket.query.one().source_bid == grant.bill_order_bid
        assert CreditWallet.query.one().available_credits == available
        assert CreditWallet.query.one().reserved_credits == reserved
        assert notifications.call_count == 1
        assert notifications.call_args.kwargs["bill_order_bid"] == grant.bill_order_bid
        notifications.reset_mock()

    replay = _grant(app, "second", PRO)
    assert replay.current_period_start_at == second.current_period_start_at
    assert BillingSubscription.query.one().product_bid == MONTH
    assert CreditWallet.query.one().available_credits == 5
    assert notifications.call_count == 0


def test_immediate_replacement_moves_queued_periods_and_reserved_credits(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    first = _grant(app, "original")
    queued = _grant(app, "queued", PRO)
    later = _grant(app, "later")
    replacement = _grant(app, "now", YEAR, immediate=True)
    end = replacement.current_period_end_at
    assert end > first.current_period_end_at
    assert CreditWallet.query.one().available_credits == 10005
    for index, grant in enumerate([queued, later]):
        ledger = CreditLedgerEntry.query.filter_by(
            source_bid=grant.bill_order_bid
        ).one()
        assert ledger.consumable_from == end + timedelta(days=index * 30)
        assert ledger.expires_at == end + timedelta(days=(index + 1) * 30)
    assert next_plan_grant_start(BillingSubscription.query.one()) == end + timedelta(
        days=60
    )
    assert _run_boundary(app, monkeypatch, end) == queued.bill_order_bid
    assert CreditWallet.query.one().available_credits == 100
    assert CreditWallet.query.one().reserved_credits == 5


def _preorder_month(
    app: Flask, original: manual_plan_grants.ManualPlanGrantResult
) -> BillingOrder:
    boundary = original.current_period_end_at
    prepaid_end = boundary + timedelta(days=30)
    paid = make_billing_order(
        bill_order_bid="prepaid-month",
        creator_bid=original.user_bid,
        subscription_bid=original.subscription_bid,
        product_bid=MONTH,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        payment_provider="wechatpay",
        paid_amount=100,
        payable_amount=100,
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=now_utc(),
        metadata_json={
            "checkout_type": "subscription_preorder",
            "preorder_state": "pending_effective",
            "renewal_cycle_start_at": to_utc_iso(boundary),
            "renewal_cycle_end_at": to_utc_iso(prepaid_end),
        },
    )
    db.session.add(paid)
    db.session.flush()
    assert grant_paid_order_credits(app, paid)
    db.session.commit()
    return paid


@pytest.mark.parametrize("preorder_first", [False, True])
def test_paid_preorder_and_operator_grant_use_distinct_cycles(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch, preorder_first: bool
) -> None:
    app = billing_renewal_app
    original = _grant(app, "original")
    boundary = original.current_period_end_at
    if not preorder_first:
        _grant(app, "queued", PRO)
    paid = _preorder_month(app, original)
    prepaid_end = boundary + timedelta(days=30)
    queued = _grant(app, "queued", PRO)
    assert not grant_paid_order_credits(app, paid)
    assert next_plan_grant_start(
        BillingSubscription.query.one()
    ) == prepaid_end + timedelta(days=30)
    assert queued.current_period_start_at == prepaid_end
    assert BillingSubscription.query.one().next_product_bid == MONTH
    assert (
        _run_boundary(
            app,
            monkeypatch,
            boundary,
            event_type=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
        )
        == paid.bill_order_bid
    )
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 100
    assert _run_boundary(app, monkeypatch, prepaid_end) == queued.bill_order_bid
    assert BillingSubscription.query.one().product_bid == PRO
    assert CreditWallet.query.one().available_credits == 100


@pytest.mark.parametrize("worker_delayed", [False, True])
def test_operator_and_referral_rewards_append_in_both_directions(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch, worker_delayed: bool
) -> None:
    app = billing_renewal_app
    original = _grant(app, "initial")
    second = _grant(app, "queued")
    if worker_delayed:
        monkeypatch.setattr(
            "flaskr.service.billing.referral_plan_rewards.now_utc",
            lambda: original.current_period_end_at + timedelta(minutes=1),
        )
    referral = grant_referral_plan_reward(
        app,
        request=ReferralPlanRewardRequest(
            reward_bid="invitation",
            inviter_user_bid=original.user_bid,
            campaign_bid="campaign",
            reward_rule_bid="one-month",
            product_code="creator-plan-monthly-pro",
            cycle_count=1,
            credit_amount=None,
            credit_validity_days=30,
            timing_policy="immediate_extend_or_defer",
            rule_snapshot={},
        ),
    )
    assert referral.subscription_bid == original.subscription_bid
    assert BillingSubscription.query.count() == 1
    assert (
        _run_boundary(app, monkeypatch, original.current_period_end_at)
        == second.bill_order_bid
    )
    monkeypatch.setattr(
        manual_plan_grants,
        "now_utc",
        lambda: original.current_period_end_at + timedelta(minutes=2),
    )
    last = _grant(app, "last")
    assert last.current_period_start_at == second.current_period_end_at + timedelta(
        days=30
    )
    assert (
        _run_boundary(app, monkeypatch, second.current_period_end_at)
        == referral.bill_order_bid
    )
    assert CreditWallet.query.one().available_credits == 100
    assert (
        _run_boundary(app, monkeypatch, last.current_period_start_at)
        == last.bill_order_bid
    )
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 0


def test_longer_referral_overlapping_preorder_runs_before_operator_grant(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    original = _grant(app, "original")
    boundary = original.current_period_end_at
    paid = _preorder_month(app, original)
    referral = grant_referral_plan_reward(
        app,
        request=ReferralPlanRewardRequest(
            reward_bid="annual-invitation",
            inviter_user_bid=original.user_bid,
            campaign_bid="campaign",
            reward_rule_bid="one-year",
            product_code="creator-plan-yearly",
            cycle_count=1,
            credit_amount=None,
            credit_validity_days=365,
            timing_policy="immediate_extend_or_defer",
            rule_snapshot={},
        ),
    )
    referral_entry = CreditLedgerEntry.query.filter_by(
        source_bid=referral.bill_order_bid
    ).one()
    preview = next_plan_grant_start(BillingSubscription.query.one())
    # The read-only preview must not change an existing queue.
    assert referral_entry.consumable_from == boundary
    queued = _grant(app, "queued", PRO)
    prepaid_end = boundary + timedelta(days=30)
    assert referral_entry.consumable_from == prepaid_end
    referral_end = referral_entry.expires_at
    assert referral_end - prepaid_end in (timedelta(days=365), timedelta(days=366))
    assert queued.current_period_start_at == preview == referral_end

    assert (
        _run_boundary(
            app,
            monkeypatch,
            boundary,
            event_type=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
        )
        == paid.bill_order_bid
    )
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 10100
    assert _run_boundary(app, monkeypatch, prepaid_end) == referral.bill_order_bid
    assert BillingSubscription.query.one().product_bid == YEAR
    assert BillingSubscription.query.one().current_period_end_at == referral_end
    assert CreditWallet.query.one().available_credits == 10000
    assert CreditWallet.query.one().reserved_credits == 100
    assert _run_boundary(app, monkeypatch, referral_end) == queued.bill_order_bid
    assert BillingSubscription.query.one().product_bid == PRO
    assert CreditWallet.query.one().available_credits == 100
    assert CreditWallet.query.one().reserved_credits == 0


def test_immediate_grant_preserves_a_custom_reserved_reward_window(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    original = _grant(app, "original")
    start = original.current_period_end_at
    duration = timedelta(days=60)
    reward = make_billing_order(
        bill_order_bid="two-month-reward",
        creator_bid=original.user_bid,
        subscription_bid=original.subscription_bid,
        product_bid=MONTH,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        payment_provider="manual",
        paid_amount=0,
        payable_amount=0,
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=now_utc(),
        metadata_json={
            "checkout_type": "referral_invitation_reward",
            "renewal_cycle_start_at": to_utc_iso(start),
            "renewal_cycle_end_at": to_utc_iso(start + duration),
        },
    )
    with unit_of_work():
        db.session.add(reward)
        db.session.flush()
        assert grant_paid_order_credits(app, reward)
    assert next_plan_grant_start(BillingSubscription.query.one()) == start + duration
    boundary = _grant(app, "now", YEAR, immediate=True).current_period_end_at
    entry = CreditLedgerEntry.query.filter_by(source_bid=reward.bill_order_bid).one()
    assert entry.consumable_from == boundary
    assert entry.expires_at == boundary + duration
    assert _grant(app, "later").current_period_start_at == boundary + duration
    assert _run_boundary(app, monkeypatch, boundary) == reward.bill_order_bid
    assert BillingSubscription.query.one().current_period_end_at == boundary + duration


def test_absorbed_preorder_does_not_block_grant_at_same_boundary(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    original = _grant(app, "original")
    boundary = original.current_period_end_at
    paid = _preorder_month(app, original)
    queued = _grant(app, "queued", YEAR)
    upgrade = make_billing_order(
        bill_order_bid="upgrade-month",
        creator_bid=original.user_bid,
        subscription_bid=original.subscription_bid,
        product_bid=PRO,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        payment_provider="wechatpay",
        paid_amount=200,
        payable_amount=200,
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=original.current_period_start_at,
        metadata_json={
            "checkout_type": "subscription_upgrade",
            "prepaid_offset_amount": 100,
            "preorder_order_bid": paid.bill_order_bid,
        },
    )
    db.session.add(upgrade)
    db.session.flush()
    assert grant_paid_order_credits(app, upgrade)
    db.session.commit()
    assert BillingSubscription.query.one().current_period_end_at == boundary
    assert _run_boundary(app, monkeypatch, boundary) == queued.bill_order_bid
    assert CreditWallet.query.one().available_credits == 10000


def test_grant_waits_for_an_overdue_reserved_renewal(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    first = _grant(app, "first")
    queued = _grant(app, "queued", PRO)
    boundary = first.current_period_end_at
    monkeypatch.setattr(
        manual_plan_grants, "now_utc", lambda: boundary + timedelta(minutes=1)
    )
    with pytest.raises(AppError) as exc:
        _grant(app, "later", YEAR)
    assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantBusy"]
    assert BillingSubscription.query.count() == 1
    assert _run_boundary(app, monkeypatch, boundary) == queued.bill_order_bid
    assert (
        _grant(app, "later", YEAR).current_period_start_at
        == queued.current_period_end_at
    )


def test_late_preorder_payment_after_immediate_replacement_preserves_queued_grant(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app

    def open_monthly_checkout(action: str) -> BillingOrder:
        # Persist the actual pending checkout without issuing a provider charge.
        request = checkout._prepare_subscription_checkout(
            app,
            normalized_creator_bid="operator-plan-target",
            product_bid=MONTH,
            checkout_action=action,
            payment_provider="wechatpay",
            channel="wx_pub_qr",
        )
        return BillingOrder.query.filter_by(
            bill_order_bid=request.bill_order_bid, status=BILLING_ORDER_STATUS_PENDING
        ).one()

    def settle(order: BillingOrder) -> None:
        with unit_of_work():
            order.status = BILLING_ORDER_STATUS_PAID
            order.paid_amount = order.payable_amount
            order.paid_at = now_utc()
            assert grant_paid_order_credits(app, order)

    settle(open_monthly_checkout("upgrade_immediate"))
    original_end = BillingSubscription.query.one().current_period_end_at
    preorder = open_monthly_checkout("preorder")
    assert preorder.metadata_json["renewal_cycle_start_at"] == to_utc_iso(original_end)
    queued = _grant(app, "queued", PRO)
    replacement = _grant(app, "replace-now", YEAR, immediate=True)
    boundary = replacement.current_period_end_at
    assert boundary > original_end + timedelta(days=30)
    settle(preorder)

    prepaid_end = boundary + timedelta(days=30)
    paid_entry = CreditLedgerEntry.query.filter_by(
        source_bid=preorder.bill_order_bid
    ).one()
    queued_entry = CreditLedgerEntry.query.filter_by(
        source_bid=queued.bill_order_bid
    ).one()
    assert paid_entry.consumable_from == boundary
    assert paid_entry.expires_at == queued_entry.consumable_from == prepaid_end
    assert queued_entry.expires_at == prepaid_end + timedelta(days=30)
    assert (
        next_plan_grant_start(BillingSubscription.query.one())
        == queued_entry.expires_at
    )
    assert (
        _run_boundary(
            app,
            monkeypatch,
            boundary,
            event_type=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
        )
        == preorder.bill_order_bid
    )
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 100
    assert _run_boundary(app, monkeypatch, prepaid_end) == queued.bill_order_bid
    assert CreditWallet.query.one().available_credits == 100
    assert CreditWallet.query.one().reserved_credits == 0

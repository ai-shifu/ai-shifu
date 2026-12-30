"""Verify that a scheduled operator plan waits for all existing entitlements."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.billing import manual_plan_grants, renewal
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_PRODUCT_STATUS_INACTIVE,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
    CREDIT_LEDGER_ENTRY_TYPE_GRANT,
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
from flaskr.service.billing.plan_grant_schedule import next_plan_grant_start
from flaskr.service.billing.queries import load_latest_billing_order_by_subscription
from flaskr.service.billing.referral_plan_rewards import (
    ReferralPlanRewardRequest,
    grant_referral_plan_reward,
)
from flaskr.service.billing.subscriptions import (
    cancel_billing_subscription,
    resume_billing_subscription,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.util.datetime import now_utc, to_utc_iso

from tests.common.fixtures.model_factories import make_billing_order
from tests.service.billing.billing_write_routes_test_helpers import seed_creator_user
from tests.service.billing.module_patches import (
    patch_order_payment_provider,
    patch_subscription_clock,
)
from tests.service.billing.renewal_execution_test_helpers import (
    create_renewal_subscription,
)

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

pytest_plugins = ["tests.service.billing.renewal_execution_app_fixture"]

USER = "operator-plan-target"
MONTH = "bill-product-plan-monthly"
PRO = "bill-product-plan-monthly-pro"
YEAR = "bill-product-plan-yearly"
CYCLE = timedelta(days=30)


@pytest.fixture(autouse=True)
def notifications(billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch) -> Mock:
    seed_creator_user(billing_renewal_app, creator_bid=USER)
    patch_order_payment_provider(monkeypatch, Mock(side_effect=AssertionError))
    notify = Mock(return_value={})
    monkeypatch.setattr(
        manual_plan_grants, "stage_credit_granted_notification_for_order", notify
    )
    monkeypatch.setattr(renewal, "_stage_credit_granted_notification_for_order", notify)
    return notify


def _grant(
    app: Flask, key: str, product: str = MONTH, *, immediate: bool = False
) -> manual_plan_grants.ManualPlanGrantResult:
    return manual_plan_grants.grant_manual_plan_to_user(
        app,
        user_bid=USER,
        operator_user_bid="operator",
        product_bid=product,
        request_id=key,
        effective_mode="immediate" if immediate else "after_current",
    )


def _balances_and_plan() -> tuple:
    # Compare persisted rows, including every ledger and the lifetime counters.
    return tuple(
        db.session.execute(db.select(model.__table__).order_by(model.id)).all()
        for model in (
            BillingSubscription,
            CreditWallet,
            CreditWalletBucket,
            CreditLedgerEntry,
        )
    )


def _event(boundary: datetime, event_type: int) -> str:
    return (
        BillingRenewalEvent.query.filter_by(
            event_type=event_type,
            scheduled_at=boundary,
            status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
        )
        .one()
        .renewal_event_bid
    )


def _at_boundary(monkeypatch: pytest.MonkeyPatch, boundary: datetime) -> None:
    monkeypatch.setattr(renewal, "now_utc", lambda: boundary)
    monkeypatch.setattr(manual_plan_grants, "now_utc", lambda: boundary)
    patch_subscription_clock(monkeypatch, lambda: boundary)


def _run(
    app: Flask, monkeypatch: pytest.MonkeyPatch, boundary: datetime, event_type: int
) -> None:
    bid = _event(boundary, event_type)
    _at_boundary(monkeypatch, boundary)
    result = renewal.run_billing_renewal_event(app, renewal_event_bid=bid)
    assert result.status == "applied"
    assert (
        renewal.run_billing_renewal_event(app, renewal_event_bid=bid).status
        != "applied"
    )


def _assert_month(order_bid: str, product: str, start: datetime) -> None:
    subscription = BillingSubscription.query.one()
    assert subscription.product_bid == product
    assert subscription.current_period_start_at == start
    assert subscription.current_period_end_at == start + CYCLE
    entry = CreditLedgerEntry.query.filter_by(
        source_bid=order_bid, entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT
    ).one()
    assert entry.consumable_from == start
    assert entry.expires_at == start + CYCLE
    wallet = CreditWallet.query.one()
    assert wallet.available_credits == entry.amount == (100 if product == PRO else 5)
    assert wallet.reserved_credits == 0


def _issue(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    grant: manual_plan_grants.ManualPlanGrantResult,
    start: datetime,
) -> None:
    assert not CreditLedgerEntry.query.filter_by(
        source_bid=grant.bill_order_bid
    ).count()
    _run(app, monkeypatch, start, BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT)
    order = BillingOrder.query.filter_by(bill_order_bid=grant.bill_order_bid).one()
    assert order.payable_amount == order.paid_amount == 0
    _assert_month(grant.bill_order_bid, grant.product_bid, start)


@pytest.mark.parametrize(
    "expiry_first", [True, False], ids=["expiry-first", "gift-first"]
)
def test_schedule_does_not_pay_or_credit_until_each_boundary(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    notifications: Mock,
    expiry_first: bool,
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    current = BillingSubscription.query.one()
    before = _balances_and_plan()
    boundary = current.current_period_end_at
    expiry = _event(boundary, BILLING_RENEWAL_EVENT_TYPE_EXPIRE)
    first = _grant(app, "first", PRO)
    second = _grant(app, "second")
    assert first.effective_mode == second.effective_mode == "after_current"
    assert first.subscription_bid == second.subscription_bid == current.subscription_bid
    assert first.current_period_start_at == boundary
    assert (
        first.current_period_end_at
        == second.current_period_start_at
        == boundary + CYCLE
    )
    assert second.current_period_end_at == boundary + 2 * CYCLE
    replay = _grant(app, "first", PRO)
    assert replay.reused_existing_request
    assert replay.bill_order_bid == first.bill_order_bid
    assert BillingOrder.query.count() == 3
    for grant in (first, second):
        order = BillingOrder.query.filter_by(bill_order_bid=grant.bill_order_bid).one()
        assert order.payable_amount == order.paid_amount == 0
        assert order.paid_at is None
        assert order.status != BILLING_ORDER_STATUS_PAID

    assert _event(boundary, BILLING_RENEWAL_EVENT_TYPE_EXPIRE) == expiry
    event = _event(boundary, BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT)
    renewal.run_billing_renewal_event(app, renewal_event_bid=event)
    assert _balances_and_plan() == before
    notifications.assert_not_called()

    _at_boundary(monkeypatch, boundary)
    event_order = (expiry, event) if expiry_first else (event, expiry)
    for bid in (*event_order, event):
        renewal.run_billing_renewal_event(app, renewal_event_bid=bid)
    _assert_month(first.bill_order_bid, PRO, boundary)
    notifications.assert_called_once()
    assert notifications.call_args.kwargs["bill_order_bid"] == first.bill_order_bid
    notifications.reset_mock()

    _issue(app, monkeypatch, second, boundary + CYCLE)
    notifications.assert_called_once()
    assert notifications.call_args.kwargs["bill_order_bid"] == second.bill_order_bid
    notifications.reset_mock()
    replay = _grant(app, "first", PRO)
    assert replay.reused_existing_request
    assert replay.current_period_start_at == boundary
    assert CreditWallet.query.one().lifetime_granted_credits == 110
    assert BillingSubscription.query.one().product_bid == MONTH
    notifications.assert_not_called()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", BILLING_PRODUCT_STATUS_INACTIVE),
        ("deleted", 1),
        ("credit_amount", 0),
        ("billing_interval_count", 0),
    ],
)
def test_unavailable_gift_waits_without_blocking_the_next_plan(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    notifications: Mock,
    field: str,
    value: int,
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    first = _grant(app, "first", PRO)
    second = _grant(app, "second")
    start = first.current_period_start_at
    with unit_of_work():
        product = BillingProduct.query.filter_by(product_bid=PRO).one()
        original = getattr(product, field)
        setattr(product, field, value)

    assert next_plan_grant_start(BillingSubscription.query.one()) == start + CYCLE
    waiting = _grant(app, "first", PRO)
    assert waiting.bill_order_bid == first.bill_order_bid
    assert waiting.current_period_start_at is waiting.current_period_end_at is None
    assert _grant(app, "second").current_period_start_at == start
    _issue(app, monkeypatch, second, start)
    notifications.assert_called_once()
    assert notifications.call_args.kwargs["bill_order_bid"] == second.bill_order_bid

    # The remaining gift retains its original order for review and recovery.
    boundary = start + CYCLE
    event = _event(boundary, BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT)
    _at_boundary(monkeypatch, boundary)
    result = renewal.run_billing_renewal_event(app, renewal_event_bid=event)
    assert result.status == "failed"
    assert not CreditLedgerEntry.query.filter_by(
        source_bid=first.bill_order_bid
    ).count()
    notifications.assert_called_once()
    with unit_of_work():
        setattr(product, field, original)
    notifications.reset_mock()
    assert (
        renewal.run_billing_renewal_event(app, renewal_event_bid=event).status
        == "applied"
    )
    _assert_month(first.bill_order_bid, PRO, boundary)
    notifications.assert_called_once()
    assert notifications.call_args.kwargs["bill_order_bid"] == first.bill_order_bid
    assert BillingOrder.query.count() == 3


def _pending_order(
    kind: int, provider: str = "wechatpay", *, preorder: bool = False
) -> BillingOrder:
    metadata = {}
    product = MONTH
    with unit_of_work():
        if kind == BILLING_ORDER_TYPE_SUBSCRIPTION_START:
            db.session.add(
                create_renewal_subscription(
                    "native",
                    creator_bid=USER,
                    billing_provider=provider,
                    status=BILLING_SUBSCRIPTION_STATUS_DRAFT,
                )
            )
        elif kind == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE:
            product = YEAR
            metadata["checkout_type"] = "subscription_upgrade"
        else:
            boundary = BillingSubscription.query.one().current_period_end_at
            metadata["renewal_cycle_start_at"] = to_utc_iso(boundary)
            metadata["renewal_cycle_end_at"] = to_utc_iso(boundary + CYCLE)
            if preorder:
                metadata.update(
                    checkout_type="subscription_preorder",
                    preorder_state="pending_effective",
                )
        order = make_billing_order(
            bill_order_bid=f"native-{kind}",
            creator_bid=USER,
            subscription_bid="native",
            product_bid=product,
            order_type=kind,
            payment_provider=provider,
            channel="wx_pub_qr" if provider == "wechatpay" else "alipay_qr",
            payable_amount=990 if product == MONTH else 1500000,
            status=BILLING_ORDER_STATUS_PENDING,
            metadata_json=metadata,
        )
        db.session.add(order)
    return order


def _settle(app: Flask, order: BillingOrder) -> None:
    with unit_of_work():
        order.status = BILLING_ORDER_STATUS_PAID
        order.paid_amount = order.payable_amount
        order.paid_at = now_utc()
        assert grant_paid_order_credits(app, order)
        assert not grant_paid_order_credits(app, order)


def test_explicit_immediate_month_replaces_year_but_preserves_unused_credits(
    billing_renewal_app: Flask,
) -> None:
    app = billing_renewal_app
    previous = _grant(app, "year", YEAR)
    balance = CreditWallet.query.one().available_credits
    month = _grant(app, "shorter", MONTH, immediate=True)
    assert month.effective_mode == "immediate"
    assert month.subscription_bid == previous.subscription_bid
    assert month.current_period_start_at <= now_utc() < month.current_period_end_at
    assert month.current_period_end_at < previous.current_period_end_at
    assert BillingSubscription.query.one().product_bid == MONTH
    assert CreditWallet.query.one().available_credits == balance + 5


@pytest.mark.parametrize("provider", ["alipay", "wechatpay"])
def test_canceling_a_plan_prevents_scheduling_until_resumed(
    billing_renewal_app: Flask, notifications: Mock, provider: str
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START, provider))
    payload = {"subscription_bid": "native"}
    cancel_billing_subscription(app, USER, payload)
    before = _balances_and_plan()
    with pytest.raises(AppError) as exc:
        _grant(app, "queued", PRO)
    assert (
        exc.value.code
        == ERROR_CODE["server.billing.manualPlanGrantScheduleUnavailable"]
    )
    assert _balances_and_plan() == before
    assert BillingOrder.query.count() == 1
    assert not BillingRenewalEvent.query.filter_by(
        event_type=BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT
    ).count()
    notifications.assert_not_called()

    resume_billing_subscription(app, USER, payload)
    gift = _grant(app, "queued", PRO)
    assert not gift.reused_existing_request
    assert gift.effective_mode == "after_current"


@pytest.mark.parametrize(
    ("status", "cancel_at_end"),
    [(BILLING_SUBSCRIPTION_STATUS_ACTIVE, 1), (BILLING_SUBSCRIPTION_STATUS_PAUSED, 0)],
)
def test_schedule_checks_both_subscription_status_and_cancellation_flag(
    billing_renewal_app: Flask, status: int, cancel_at_end: int
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    with unit_of_work():
        current = BillingSubscription.query.one()
        current.status = status
        current.cancel_at_period_end = cancel_at_end
    with pytest.raises(AppError) as exc:
        _grant(app, "queued")
    assert (
        exc.value.code
        == ERROR_CODE["server.billing.manualPlanGrantScheduleUnavailable"]
    )


@pytest.mark.parametrize(
    ("provider", "preorder"),
    [("wechatpay", False), ("alipay", False), ("wechatpay", True)],
)
@pytest.mark.parametrize(
    "paid_first", [False, True], ids=["settled-after-gift", "already-paid"]
)
def test_paid_month_always_precedes_gifted_pro(
    billing_renewal_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    preorder: bool,
    paid_first: bool,
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START, provider))
    boundary = BillingSubscription.query.one().current_period_end_at
    order = _pending_order(
        BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL, provider, preorder=preorder
    )
    if paid_first:
        _settle(app, order)
    before = _balances_and_plan()
    gift = _grant(app, "queued", PRO)
    assert _balances_and_plan() == before
    stale_bid = None
    if paid_first:
        assert gift.current_period_start_at == boundary + CYCLE
    else:
        with pytest.raises(AppError) as exc:
            _grant(app, "replace", YEAR, immediate=True)
        assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
        assert _balances_and_plan() == before
        # A worker may already have fetched the old schedule before payment.
        stale_bid = _event(boundary, BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT)
        _settle(app, order)
    event_type = (
        BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE
        if preorder
        else BILLING_RENEWAL_EVENT_TYPE_EXPIRE
    )
    paid_bid = _event(boundary, event_type)
    _at_boundary(monkeypatch, boundary)
    if stale_bid:
        renewal.run_billing_renewal_event(app, renewal_event_bid=stale_bid)
    renewal.run_billing_renewal_event(app, renewal_event_bid=paid_bid)
    _assert_month(order.bill_order_bid, MONTH, boundary)
    assert _grant(app, "queued", PRO).current_period_start_at == boundary + CYCLE
    _issue(app, monkeypatch, gift, boundary + CYCLE)


@pytest.mark.parametrize("action", ["paid-upgrade", "immediate"])
def test_replacement_moves_both_gifts_after_new_entitlement(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    first = _grant(app, "first", PRO)
    second = _grant(app, "second")
    if action == "paid-upgrade":
        _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE))
    else:
        assert _grant(app, "now", YEAR, immediate=True).effective_mode == "immediate"
    subscription = BillingSubscription.query.one()
    boundary = subscription.current_period_end_at
    assert subscription.product_bid == YEAR
    assert boundary > second.current_period_end_at
    assert CreditWallet.query.one().reserved_credits == 0
    _issue(app, monkeypatch, first, boundary)
    _issue(app, monkeypatch, second, boundary + CYCLE)


@pytest.mark.parametrize("referral_first", [False, True])
def test_referral_reward_has_priority_in_either_submission_order(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch, referral_first: bool
) -> None:
    app = billing_renewal_app
    current = _grant(app, "current")
    assert current.effective_mode == "immediate"
    if not referral_first:
        _grant(app, "queued")
    referral = grant_referral_plan_reward(
        app,
        request=ReferralPlanRewardRequest(
            reward_bid="invitation",
            inviter_user_bid=USER,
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
    boundary = current.current_period_end_at
    gift = _grant(app, "queued")
    assert gift.current_period_start_at == boundary + CYCLE
    _run(app, monkeypatch, boundary, BILLING_RENEWAL_EVENT_TYPE_EXPIRE)
    _assert_month(referral.bill_order_bid, PRO, boundary)
    _issue(app, monkeypatch, gift, boundary + CYCLE)


@pytest.mark.parametrize("immediate", [False, True], ids=["scheduled", "immediate"])
@pytest.mark.parametrize("preorder", [False, True], ids=["renewal", "preorder"])
@pytest.mark.parametrize("problem", ["dates", "missing", "available"])
def test_inconsistent_paid_evidence_cannot_issue_an_overlapping_gift(
    billing_renewal_app: Flask,
    notifications: Mock,
    immediate: bool,
    preorder: bool,
    problem: str,
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    paid = _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL, preorder=preorder)
    _settle(app, paid)
    with unit_of_work():
        entry = CreditLedgerEntry.query.filter_by(source_bid=paid.bill_order_bid).one()
        if problem == "missing":
            db.session.delete(entry)
        elif problem == "available":
            entry.metadata_json = {
                **entry.metadata_json,
                "bucket_credit_state": "available",
            }
        else:
            entry.expires_at += timedelta(days=1)
    notifications.reset_mock()
    before = _balances_and_plan()
    with pytest.raises(AppError) as exc:
        _grant(app, "gift", PRO, immediate=immediate)
    assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantLedgerConflict"]
    assert BillingOrder.query.count() == 2
    assert _balances_and_plan() == before
    notifications.assert_not_called()


def _expired_session(reference: str, payment: str = "unpaid") -> dict:
    return {
        "checkout_session": {
            "id": reference,
            "status": "expired",
            "payment_status": payment,
        }
    }


def _trade(reference: str, **state: str) -> dict:
    return {"trade": {"out_trade_no": reference, **state}}


@pytest.mark.parametrize(
    ("provider", "reference", "evidence", "blocked"),
    [
        ("wechatpay", "", {}, False),
        ("pingxx", "retired", {}, False),
        ("wechatpay", "wx", _trade("wx", trade_state="CLOSED"), False),
        ("alipay", "ali", _trade("ali", trade_status="TRADE_CLOSED"), False),
        ("stripe", "cs", _expired_session("cs"), False),
        ("stripe", "cs", _expired_session("old"), True),
        ("stripe", "cs", _expired_session("cs", "paid"), True),
        ("wechatpay", "wx", _trade("wx", trade_state="NOTPAY"), True),
        ("alipay", "ali", {}, True),
    ],
)
def test_timed_out_checkout_blocks_only_while_payment_is_uncertain(
    billing_renewal_app: Flask,
    provider: str,
    reference: str,
    evidence: dict,
    blocked: bool,
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    old = _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE, provider)
    with unit_of_work():
        old.status = BILLING_ORDER_STATUS_TIMEOUT
        old.failure_code = "timeout"
        old.expires_at = now_utc() - timedelta(days=60)
        old.created_at = old.expires_at - timedelta(minutes=30)
        old.provider_reference_id = reference
        old.metadata_json = {
            "latest_source": "sync",
            "latest_provider_payload": evidence,
        }
    if blocked:
        with pytest.raises(AppError) as exc:
            _grant(app, "now", immediate=True)
        assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
    else:
        assert _grant(app, "now", immediate=True).effective_mode == "immediate"
    assert old.status == BILLING_ORDER_STATUS_TIMEOUT


def test_unissued_expired_checkout_cannot_stall_a_due_gift(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    gift = _grant(app, "queued", PRO)
    stale = _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE)
    with unit_of_work():
        stale.provider_reference_id = ""
        stale.expires_at = gift.current_period_start_at - timedelta(days=1)
    _issue(app, monkeypatch, gift, gift.current_period_start_at)


def test_unopened_renewal_reminder_does_not_block_a_gift(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    with unit_of_work():
        BillingProduct.query.filter_by(product_bid=MONTH).one().auto_renew_enabled = 1
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    boundary = BillingSubscription.query.one().current_period_end_at
    gift = _grant(app, "queued", PRO)
    reminder = boundary - timedelta(days=7)
    _at_boundary(monkeypatch, reminder)
    result = renewal.run_billing_renewal_event(
        app, renewal_event_bid=_event(reminder, BILLING_RENEWAL_EVENT_TYPE_RENEWAL)
    )
    assert result.bill_order_bid != gift.bill_order_bid
    draft = BillingOrder.query.filter_by(bill_order_bid=result.bill_order_bid).one()
    assert draft.status == BILLING_ORDER_STATUS_PENDING
    assert not draft.provider_reference_id
    # The customer can still open this reminder during the checkout window.
    with unit_of_work():
        draft.created_at = reminder
    with pytest.raises(AppError) as exc:
        _grant(app, "replace", immediate=True)
    assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
    _issue(app, monkeypatch, gift, boundary)


def test_late_worker_cannot_lose_a_gift_behind_a_paid_renewal(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    boundary = BillingSubscription.query.one().current_period_end_at
    paid = _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL)
    gift = _grant(app, "queued", PRO)
    # The Stripe webhook fallback must never mistake the gift for a payment.
    assert (
        load_latest_billing_order_by_subscription("native").bill_order_bid
        == paid.bill_order_bid
    )
    _settle(app, paid)
    _at_boundary(monkeypatch, boundary + timedelta(hours=1))
    with pytest.raises(AppError) as exc:
        _grant(app, "second")
    assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantBusy"]
    for kind in (
        BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
        BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    ):
        renewal.run_billing_renewal_event(app, renewal_event_bid=_event(boundary, kind))
    _assert_month(paid.bill_order_bid, MONTH, boundary)
    _issue(app, monkeypatch, gift, boundary + CYCLE)


def test_bootstrap_never_offers_a_paid_period_with_missing_ledgers(
    billing_renewal_app: Flask,
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    sub = BillingSubscription.query.one()
    boundary = sub.current_period_end_at
    with unit_of_work():
        for index, days in enumerate((30, 60)):
            db.session.add(
                make_billing_order(
                    bill_order_bid=f"overlap-{index}",
                    creator_bid=USER,
                    subscription_bid=sub.subscription_bid,
                    product_bid=MONTH,
                    payment_provider="manual",
                    order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                    status=BILLING_ORDER_STATUS_PAID,
                    metadata_json={
                        "renewal_cycle_start_at": to_utc_iso(boundary),
                        "renewal_cycle_end_at": to_utc_iso(
                            boundary + timedelta(days=days)
                        ),
                    },
                )
            )
    assert next_plan_grant_start(sub) == boundary + 2 * CYCLE
    with pytest.raises(AppError) as exc:
        _grant(app, "queued", PRO)
    assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantLedgerConflict"]


@pytest.mark.parametrize("preorder", [False, True], ids=["fixed-renewal", "preorder"])
def test_immediate_replacement_cannot_strand_a_paid_month(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch, preorder: bool
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    paid = _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL, preorder=preorder)
    _settle(app, paid)
    gift = _grant(app, "queued", PRO)
    sub = BillingSubscription.query.one()
    if preorder:
        _grant(app, "now", YEAR, immediate=True)
        assert sub.product_bid == YEAR
    else:
        before = _balances_and_plan()
        with pytest.raises(AppError) as exc:
            _grant(app, "now", YEAR, immediate=True)
        assert (
            exc.value.code
            == ERROR_CODE["server.billing.manualPlanGrantRenewalConflict"]
        )
        assert _balances_and_plan() == before
    boundary = sub.current_period_end_at
    assert _grant(app, "queued", PRO).current_period_start_at == boundary + CYCLE
    _run(app, monkeypatch, boundary, BILLING_RENEWAL_EVENT_TYPE_EXPIRE)
    _assert_month(paid.bill_order_bid, MONTH, boundary)
    _issue(app, monkeypatch, gift, boundary + CYCLE)


def test_due_paid_renewal_cannot_be_replaced_by_a_first_grant(
    billing_renewal_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_renewal_app
    _settle(app, _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_START))
    paid = _pending_order(BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL)
    _settle(app, paid)
    boundary = BillingSubscription.query.one().current_period_end_at
    _at_boundary(monkeypatch, boundary)
    before = _balances_and_plan()
    with pytest.raises(AppError) as exc:
        _grant(app, "deferred", PRO)
    assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
    assert _balances_and_plan() == before
    _run(app, monkeypatch, boundary, BILLING_RENEWAL_EVENT_TYPE_EXPIRE)
    _assert_month(paid.bill_order_bid, MONTH, boundary)
    assert _grant(app, "deferred", PRO).current_period_start_at == boundary + CYCLE

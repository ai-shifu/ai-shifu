"""Exercise free preorders and checkout across a period boundary."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.dao import db
from flaskr.dao.uow import unit_of_work
from flaskr.service.billing import (
    checkout,
    manual_plan_grants,
    renewal,
)
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
)
from flaskr.service.billing.models import (
    BillingOrder,
    BillingProduct,
    BillingRenewalEvent,
    BillingSubscription,
    CreditWallet,
)
from flaskr.service.billing.paid_order_grants import grant_paid_order_credits
from flaskr.service.billing.preorders import is_active_preorder_order
from flaskr.service.billing.referral_plan_rewards import (
    ReferralPlanRewardRequest,
    grant_referral_plan_reward,
)
from flaskr.service.billing.reserved_renewal_activation import (
    load_grant_ledger_entry_for_order,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.user.account_cancellation import (
    cancel_account_subscription_renewals,
    cancel_user_account,
    get_account_cancellation_preview,
)
from flaskr.service.user.models import UserInfo
from flaskr.util.datetime import now_utc, to_utc_iso

from tests.common.fixtures.model_factories import make_billing_order
from tests.service.billing import billing_write_routes_test_helpers
from tests.service.billing.module_patches import patch_subscription_clock
from tests.service.billing.renewal_execution_test_helpers import (
    create_renewal_subscription,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime

    from flask import Flask
    from flask.testing import FlaskClient


@pytest.fixture
def billing_write_client(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[dict[str, object]]:
    notifications = Mock(return_value={})
    monkeypatch.setattr(
        manual_plan_grants, "stage_credit_granted_notification_for_order", notifications
    )
    monkeypatch.setattr(
        renewal, "_stage_credit_granted_notification_for_order", notifications
    )
    for context in billing_write_routes_test_helpers.billing_write_client(monkeypatch):
        billing_write_routes_test_helpers.seed_creator_user(context["app"])
        context["notifications"] = notifications
        yield context


def _paid_plan(
    app: Flask, *, product: str = "bill-product-plan-monthly"
) -> BillingSubscription:
    with unit_of_work():
        subscription = create_renewal_subscription(
            "native",
            creator_bid="creator-1",
            product_bid=product,
            billing_provider="wechatpay",
            status=BILLING_SUBSCRIPTION_STATUS_DRAFT,
        )
        order = make_billing_order(
            bill_order_bid="paid-plan",
            creator_bid=subscription.creator_bid,
            subscription_bid=subscription.subscription_bid,
            product_bid=product,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_START,
            payment_provider="wechatpay",
            channel="wx_pub_qr",
            payable_amount=990,
            paid_amount=990,
            status=BILLING_ORDER_STATUS_PAID,
            paid_at=now_utc(),
            metadata_json={},
        )
        db.session.add_all([subscription, order])
        db.session.flush()
        assert grant_paid_order_credits(app, order)
    return BillingSubscription.query.one()


def _grant(
    app: Flask,
    key: str,
    *,
    immediate: bool = False,
    product: str = "bill-product-plan-monthly",
) -> manual_plan_grants.ManualPlanGrantResult:
    return manual_plan_grants.grant_manual_plan_to_user(
        app,
        user_bid="creator-1",
        product_bid=product,
        operator_user_bid="operator",
        request_id=key,
        effective_mode="immediate" if immediate else "after_current",
    )


def _upgrade(client: FlaskClient, provider: str = "stripe") -> dict:
    return client.post(
        "/api/billing/subscriptions/checkout",
        json={
            "product_bid": "bill-product-plan-monthly-pro",
            "payment_provider": provider,
            "action": "upgrade_immediate",
        },
    ).get_json(force=True)


def _preorder(client: FlaskClient) -> dict:
    return client.post(
        "/api/billing/subscriptions/checkout",
        json={
            "product_bid": "bill-product-plan-monthly",
            "action": "preorder",
            "payment_provider": "alipay",
        },
    ).get_json(force=True)


def _event_bid() -> str:
    return (
        BillingRenewalEvent.query.filter_by(
            event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
            status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
        )
        .one()
        .renewal_event_bid
    )


def _set_worker_time(monkeypatch: pytest.MonkeyPatch, when: datetime) -> None:
    patch_subscription_clock(monkeypatch, lambda: when)
    monkeypatch.setattr(renewal, "now_utc", lambda: when)


def test_first_grant_requires_an_active_account(
    billing_write_client: dict[str, object],
) -> None:
    UserInfo.query.filter_by(user_bid="creator-1").one().deleted = 1
    db.session.commit()
    with pytest.raises(AppError) as exc:
        _grant(billing_write_client["app"], "first")
    assert exc.value.code == ERROR_CODE["server.user.userNotFound"]
    assert not BillingSubscription.query.count()
    assert not BillingOrder.query.count()


def test_checkout_after_expiry_without_reservations_is_available(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _paid_plan(app)
    monkeypatch.setattr(checkout, "now_utc", lambda: current.current_period_end_at)
    assert _upgrade(client)["code"] == 0
    assert len(billing_write_client["stripe_requests"]) == 1


@pytest.mark.parametrize("next_cycle", ["none", "queued", "activated"])
@pytest.mark.parametrize(
    "expire_during",
    [
        pytest.param("_load_catalog_product", id="catalog"),
        pytest.param("_load_primary_active_subscription", id="locked_read"),
        pytest.param(None, id="at_expiry"),
    ],
)
def test_native_upgrade_at_plan_expiry(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    next_cycle: str,
    expire_during: str | None,
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _paid_plan(app)
    boundary = current.current_period_end_at
    assert boundary is not None
    if next_cycle != "none":
        queued = _grant(app, "queued")
        if next_cycle == "activated":
            # The worker's commit is already visible when the locking read runs.
            _set_worker_time(monkeypatch, boundary)
            activated = renewal.run_billing_renewal_event(
                app, renewal_event_bid=_event_bid()
            )
            assert activated.bill_order_bid == queued.bill_order_bid

    now = boundary
    if expire_during:
        now -= timedelta(milliseconds=1)
        load = getattr(checkout, expire_during)

        def load_across_expiry(*args: object, **kwargs: object) -> object:
            nonlocal now
            if expire_during == "_load_catalog_product" or kwargs.get("for_update"):
                now = boundary
            return load(*args, **kwargs)

        monkeypatch.setattr(checkout, expire_during, load_across_expiry)
    monkeypatch.setattr(checkout, "now_utc", lambda: now)
    response = _upgrade(client, "alipay")
    assert now == boundary
    assert not billing_write_client["stripe_requests"]
    if next_cycle == "queued":
        assert response["code"] == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
        assert not billing_write_client["native_requests"]
        assert BillingOrder.query.count() == 2
        assert BillingSubscription.query.count() == 1
        return

    assert response["code"] == 0
    assert len(billing_write_client["native_requests"]) == 1
    order = BillingOrder.query.filter_by(status=BILLING_ORDER_STATUS_PENDING).one()
    assert order.bill_order_bid == response["data"]["bill_order_bid"]
    if next_cycle == "none":
        assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_START
        assert BillingSubscription.query.count() == 2
        draft = BillingSubscription.query.filter_by(
            status=BILLING_SUBSCRIPTION_STATUS_DRAFT
        ).one()
        assert order.subscription_bid == draft.subscription_bid
        assert draft.subscription_bid != current.subscription_bid
    else:
        assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
        assert order.subscription_bid == current.subscription_bid
        assert BillingSubscription.query.count() == 1


def test_checkout_sees_preorder_activated_during_due_check(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _paid_plan(app)
    queued = _grant(app, "queued")
    boundary = current.current_period_end_at
    monkeypatch.setattr(checkout, "now_utc", lambda: boundary)
    _set_worker_time(monkeypatch, boundary)
    check = checkout._has_due_preorder

    def activate_before_check(creator_bid: str, *, as_of: datetime) -> bool:
        # The worker finishes after the active lookup misses the expired
        # period, but before the reservation check sees the new state.
        activated = renewal.run_billing_renewal_event(
            app, renewal_event_bid=_event_bid()
        )
        assert activated.bill_order_bid == queued.bill_order_bid
        return check(creator_bid, as_of=as_of)

    monkeypatch.setattr(checkout, "_has_due_preorder", activate_before_check)
    response = _upgrade(client, "alipay")
    assert response["code"] == 0
    order = BillingOrder.query.filter_by(status=BILLING_ORDER_STATUS_PENDING).one()
    assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    assert order.subscription_bid == current.subscription_bid
    assert BillingSubscription.query.count() == 1


@pytest.mark.parametrize(
    ("plan", "active_credits"), [("monthly", 5), ("monthly-pro", 100)]
)
@pytest.mark.parametrize("delay", [timedelta(0), timedelta(minutes=5)])
def test_free_preorder_reserves_until_normal_renewal(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    plan: str,
    active_credits: int,
    delay: timedelta,
) -> None:
    app = billing_write_client["app"]
    active = _paid_plan(app, product=f"bill-product-plan-{plan}")
    boundary = active.current_period_end_at
    first = _grant(app, "free")
    assert first.effective_mode == "after_current"
    assert first.subscription_bid == active.subscription_bid
    assert first.current_period_start_at == boundary
    assert first.current_period_end_at == boundary + timedelta(days=30)
    order = BillingOrder.query.filter_by(bill_order_bid=first.bill_order_bid).one()
    assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
    assert order.status == BILLING_ORDER_STATUS_PAID
    assert order.payable_amount == order.paid_amount == 0
    assert order.payment_provider == order.channel == "manual"
    assert order.metadata_json["checkout_type"] == "subscription_preorder"
    assert order.metadata_json["preorder_state"] == "pending_effective"
    assert order.metadata_json["checkout_started"] is False
    assert not billing_write_client["native_requests"]
    assert not billing_write_client["stripe_requests"]
    sub = BillingSubscription.query.one()
    assert sub.product_bid == f"bill-product-plan-{plan}"
    assert sub.next_product_bid == first.product_bid
    assert sub.current_period_end_at == boundary
    assert sub.billing_provider == "wechatpay"
    assert CreditWallet.query.one().available_credits == active_credits
    assert CreditWallet.query.one().reserved_credits == 5
    assert _grant(app, "free").reused_existing_request
    notifications = billing_write_client["notifications"]
    notifications.assert_not_called()

    _set_worker_time(monkeypatch, boundary + delay)
    event = _event_bid()
    result = renewal.run_billing_renewal_event(app, renewal_event_bid=event)
    assert result.bill_order_bid == first.bill_order_bid
    sub = BillingSubscription.query.one()
    assert sub.product_bid == first.product_bid
    assert sub.current_period_start_at == boundary
    assert sub.current_period_end_at == first.current_period_end_at
    assert not sub.next_product_bid
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 0
    replay = _grant(app, "free", immediate=True)
    assert replay.bill_order_bid == first.bill_order_bid
    assert replay.effective_mode == "after_current"
    assert replay.current_period_start_at == boundary
    assert replay.current_period_end_at == first.current_period_end_at
    assert BillingOrder.query.count() == 2
    notifications.assert_called_once()


def test_free_preorder_occupies_the_normal_preorder_slot(
    billing_write_client: dict[str, object],
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    _paid_plan(app)
    _grant(app, "first")
    for immediate in (False, True):
        with pytest.raises(AppError) as exc:
            _grant(app, "another", immediate=immediate)
        assert (
            exc.value.code
            == ERROR_CODE["server.billing.subscriptionPreorderAlreadyExists"]
        )
    payload = _preorder(client)
    assert (
        payload["code"]
        == ERROR_CODE["server.billing.subscriptionPreorderAlreadyExists"]
    )
    assert (
        _upgrade(client, "alipay")["code"]
        == ERROR_CODE["server.billing.subscriptionPreorderProviderUnsupported"]
    )
    assert not billing_write_client["native_requests"]
    assert not billing_write_client["stripe_requests"]
    assert BillingOrder.query.count() == 2
    assert CreditWallet.query.one().reserved_credits == 5


def test_higher_tier_requires_explicit_immediate_activation(
    billing_write_client: dict[str, object],
) -> None:
    app = billing_write_client["app"]
    _paid_plan(app)
    with pytest.raises(AppError) as exc:
        _grant(app, "higher", product="bill-product-plan-monthly-pro")
    assert (
        exc.value.code == ERROR_CODE["server.billing.subscriptionPreorderTargetInvalid"]
    )
    assert BillingOrder.query.count() == 1
    assert CreditWallet.query.one().reserved_credits == 0
    assert (
        _grant(
            app, "higher", product="bill-product-plan-monthly-pro", immediate=True
        ).effective_mode
        == "immediate"
    )
    assert CreditWallet.query.one().available_credits == 105


def test_first_grant_is_immediate_and_manual_subscriptions_cannot_preorder(
    billing_write_client: dict[str, object],
) -> None:
    app = billing_write_client["app"]
    assert _grant(app, "current").effective_mode == "immediate"
    with pytest.raises(AppError) as exc:
        _grant(app, "another")
    assert (
        exc.value.code
        == ERROR_CODE["server.billing.subscriptionPreorderProviderUnsupported"]
    )
    assert BillingOrder.query.count() == 1
    assert _grant(app, "another", immediate=True).effective_mode == "immediate"
    assert CreditWallet.query.one().available_credits == 10


def test_immediate_month_replaces_a_year_and_preserves_unused_credits(
    billing_write_client: dict[str, object],
) -> None:
    app = billing_write_client["app"]
    current = _paid_plan(app, product="bill-product-plan-yearly")
    original_end = current.current_period_end_at
    balance = CreditWallet.query.one().available_credits
    month = _grant(app, "shorter", immediate=True)
    assert month.effective_mode == "immediate"
    assert month.subscription_bid == current.subscription_bid
    assert month.current_period_start_at <= now_utc() < month.current_period_end_at
    assert month.current_period_end_at < original_end
    assert BillingSubscription.query.one().product_bid == month.product_bid
    assert CreditWallet.query.one().available_credits == balance + 5


@pytest.mark.parametrize(
    ("gate", "error"),
    [
        ("trial", "subscriptionPreorderUnavailable"),
        ("canceling", "subscriptionPreorderUnavailable"),
        ("currency", "subscriptionPreorderProviderUnsupported"),
        ("prepaid", "subscriptionPreorderAlreadyExists"),
    ],
)
def test_rejected_preorder_never_falls_back_to_immediate(
    billing_write_client: dict[str, object],
    gate: str,
    error: str,
) -> None:
    app = billing_write_client["app"]
    current = _paid_plan(app)
    product = BillingProduct.query.filter_by(product_bid=current.product_bid).one()
    if gate == "trial":
        product.metadata_json = {"public_trial_offer": True}
    elif gate == "canceling":
        current.cancel_at_period_end = 1
    elif gate == "currency":
        current.product_bid = "bill-product-plan-monthly-pro"
        product.currency = "USD"
    elif gate == "prepaid":
        current.current_period_end_at += timedelta(days=30)
    db.session.commit()
    with pytest.raises(AppError) as exc:
        _grant(app, "rejected")
    assert exc.value.code == ERROR_CODE[f"server.billing.{error}"]
    assert BillingOrder.query.count() == 1
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 0


def test_operator_cannot_replace_a_users_pending_or_paid_preorder(
    billing_write_client: dict[str, object],
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    _paid_plan(app)
    checkout_result = _preorder(client)
    order_bid = checkout_result["data"]["bill_order_bid"]
    with pytest.raises(AppError) as exc:
        _grant(app, "pending")
    assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
    sync = client.post(f"/api/billing/orders/{order_bid}/sync").get_json(force=True)
    assert sync["data"]["status"] == "paid"
    for immediate in (False, True):
        with pytest.raises(AppError) as exc:
            _grant(app, "after-payment", immediate=immediate)
        assert (
            exc.value.code
            == ERROR_CODE["server.billing.subscriptionPreorderAlreadyExists"]
        )
    assert BillingOrder.query.count() == 2
    assert CreditWallet.query.one().reserved_credits == 5


@pytest.mark.parametrize("free", [True, False], ids=["operator", "paid"])
def test_account_cancellation_voids_only_the_free_preorder(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    free: bool,
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    boundary = _paid_plan(
        app, product="bill-product-plan-monthly-pro"
    ).current_period_end_at
    if free:
        order_bid = _grant(app, "next-month").bill_order_bid
    else:
        order_bid = _preorder(client)["data"]["bill_order_bid"]
        sync = client.post(f"/api/billing/orders/{order_bid}/sync").get_json(force=True)
        assert sync["data"]["status"] == "paid"

    user = {"user_bid": "creator-1", "operator_user_bid": "operator"}
    cancel_account_subscription_renewals(app, **user)
    preview = get_account_cancellation_preview(app, **user)
    assert preview["can_cancel"]
    assert preview["paid_preorder_count"] == (0 if free else 1)
    assert CreditWallet.query.one().reserved_credits == 5
    assert (
        BillingSubscription.query.one().next_product_bid == "bill-product-plan-monthly"
    )

    result = cancel_user_account(
        app,
        **user,
        cancellation_bid="close-account",
        idempotency_key="close-account",
        preview_version=preview["preview_version"],
        reason="Requested by account owner",
    )
    assert result["status"] == "completed"
    order = BillingOrder.query.filter_by(bill_order_bid=order_bid).one()
    subscription = BillingSubscription.query.one()
    if free:
        assert CreditWallet.query.one().reserved_credits == 0
        assert not subscription.next_product_bid
        assert not subscription.metadata_json.get("preorder_order_bid")
        assert order.status == BILLING_ORDER_STATUS_CANCELED
        assert not is_active_preorder_order(order)
        credit = load_grant_ledger_entry_for_order(order)
        assert credit.metadata_json["absorbed_by_cancellation_bid"] == "close-account"
    else:
        assert order.status == BILLING_ORDER_STATUS_PAID
        assert is_active_preorder_order(order)
    assert preview["preorder_packages"][0]["product_bid"] == "bill-product-plan-monthly"

    event = BillingRenewalEvent.query.filter_by(
        event_type=BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE
    ).one()
    _set_worker_time(monkeypatch, boundary)
    renewal.run_billing_renewal_event(app, renewal_event_bid=event.renewal_event_bid)
    assert (
        BillingSubscription.query.one().status == BILLING_SUBSCRIPTION_STATUS_CANCELED
    )
    assert CreditWallet.query.one().available_credits == 0
    if free:
        assert CreditWallet.query.one().reserved_credits == 0
        billing_write_client["notifications"].assert_not_called()


def _pay_regular_renewal(
    app: Flask, sub: BillingSubscription, provider: str
) -> BillingOrder:
    start = sub.current_period_end_at
    with unit_of_work():
        order = make_billing_order(
            bill_order_bid="regular-renewal",
            creator_bid=sub.creator_bid,
            subscription_bid=sub.subscription_bid,
            product_bid=sub.product_bid,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            payment_provider=provider,
            channel="wx_pub_qr" if provider == "wechatpay" else "alipay_qr",
            payable_amount=9900,
            paid_amount=9900,
            status=BILLING_ORDER_STATUS_PAID,
            paid_at=now_utc(),
            metadata_json={
                "checkout_type": "subscription_renewal",
                "renewal_cycle_start_at": to_utc_iso(start),
                "renewal_cycle_end_at": to_utc_iso(start + timedelta(days=30)),
            },
        )
        db.session.add(order)
        db.session.flush()
        assert grant_paid_order_credits(app, order)
    return order


@pytest.mark.parametrize("provider", ["alipay", "wechatpay"])
def test_paid_renewal_keeps_its_plan_and_period(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
) -> None:
    app = billing_write_client["app"]
    sub = _paid_plan(app, product="bill-product-plan-monthly-pro")
    boundary = sub.current_period_end_at
    paid = _pay_regular_renewal(app, sub, provider)
    assert CreditWallet.query.one().reserved_credits == 100
    with pytest.raises(AppError) as exc:
        _grant(app, "free-basic")
    assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantRenewalConflict"]
    assert not BillingSubscription.query.one().next_product_bid
    assert BillingOrder.query.count() == 2
    assert CreditWallet.query.one().reserved_credits == 100

    _set_worker_time(monkeypatch, boundary)
    activated = renewal.run_billing_renewal_event(app, renewal_event_bid=_event_bid())
    assert activated.bill_order_bid == paid.bill_order_bid
    assert (
        BillingSubscription.query.one().product_bid == "bill-product-plan-monthly-pro"
    )
    assert CreditWallet.query.one().available_credits == 100
    assert CreditWallet.query.one().reserved_credits == 0
    monkeypatch.setattr(checkout, "now_utc", lambda: boundary)
    monkeypatch.setattr(manual_plan_grants, "now_utc", lambda: boundary)
    assert _grant(app, "free-basic").current_period_start_at == boundary + timedelta(
        days=30
    )


@pytest.mark.parametrize("reservation", ["renewal", "preorder"])
def test_expired_plan_explains_pending_reservations_before_a_new_grant(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    reservation: str,
) -> None:
    app = billing_write_client["app"]
    sub = _paid_plan(app)
    boundary = sub.current_period_end_at
    if reservation == "renewal":
        _pay_regular_renewal(app, sub, "wechatpay")
    else:
        _grant(app, "reserved")
    monkeypatch.setattr(checkout, "now_utc", lambda: boundary)
    monkeypatch.setattr(manual_plan_grants, "now_utc", lambda: boundary)

    with pytest.raises(AppError) as exc:
        _grant(app, "new-plan", immediate=True)
    assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantRenewalConflict"]
    assert manual_plan_grants.load_manual_plan_grant_options(
        None, creator_bid=sub.creator_bid
    ) == (None, "renewal_pending")
    assert BillingSubscription.query.count() == 1
    assert BillingOrder.query.count() == 2
    assert CreditWallet.query.one().reserved_credits == 5


@pytest.mark.parametrize("operator", [False, True], ids=["customer", "operator"])
def test_a_referral_reservation_is_not_a_preorder(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    operator: bool,
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    boundary = _paid_plan(
        app, product="bill-product-plan-monthly-pro"
    ).current_period_end_at
    grant_referral_plan_reward(
        app,
        request=ReferralPlanRewardRequest(
            reward_bid="invitation",
            inviter_user_bid="creator-1",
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
    assert CreditWallet.query.one().reserved_credits == 100
    if operator:
        with pytest.raises(AppError) as exc:
            _grant(app, "replace", immediate=True, product="bill-product-plan-yearly")
        assert (
            exc.value.code
            == ERROR_CODE["server.billing.manualPlanGrantRenewalConflict"]
        )
        preorder_bid = _grant(app, "free").bill_order_bid
    else:
        preorder_bid = _preorder(client)["data"]["bill_order_bid"]
        sync = client.post(f"/api/billing/orders/{preorder_bid}/sync").get_json(
            force=True
        )
        assert sync["data"]["status"] == "paid"
    assert CreditWallet.query.one().reserved_credits == 105
    _set_worker_time(monkeypatch, boundary)
    applied = renewal.run_billing_renewal_event(app, renewal_event_bid=_event_bid())
    assert applied.bill_order_bid == preorder_bid
    assert BillingSubscription.query.one().current_period_start_at == boundary
    assert CreditWallet.query.one().available_credits == 105
    assert CreditWallet.query.one().reserved_credits == 0


def test_expiry_during_preorder_rolls_back_the_order_and_reservation(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_write_client["app"]
    boundary = _paid_plan(app).current_period_end_at

    def cross_boundary(app: Flask, order: BillingOrder) -> bool:
        monkeypatch.setattr(manual_plan_grants, "now_utc", lambda: boundary)
        return grant_paid_order_credits(app, order)

    monkeypatch.setattr(manual_plan_grants, "grant_paid_order_credits", cross_boundary)
    with pytest.raises(AppError) as exc:
        _grant(app, "too-late")
    assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantBusy"]
    assert BillingOrder.query.count() == 1
    assert not BillingSubscription.query.one().next_product_bid
    assert CreditWallet.query.one().reserved_credits == 0
    billing_write_client["notifications"].assert_not_called()


def test_payable_stripe_session_outlives_local_checkout_timeout(
    billing_write_client: dict[str, object],
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    _grant(app, "current")
    pending = _upgrade(client)
    assert pending["code"] == 0
    order = BillingOrder.query.filter_by(
        bill_order_bid=pending["data"]["bill_order_bid"]
    ).one()
    order.expires_at = now_utc() - timedelta(seconds=1)
    order.metadata_json = {
        **order.metadata_json,
        "checkout": {
            **order.metadata_json["checkout"],
            "expires_at": to_utc_iso(now_utc() + timedelta(hours=1)),
        },
    }
    db.session.commit()
    client.post(
        f"/api/billing/orders/{order.bill_order_bid}/checkout",
        json={"channel": "checkout_session"},
    )
    db.session.refresh(order)
    assert order.status == BILLING_ORDER_STATUS_TIMEOUT
    with pytest.raises(AppError) as exc:
        _grant(app, "immediate", immediate=True)
    assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]

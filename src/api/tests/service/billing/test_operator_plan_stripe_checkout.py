"""Keep queued operator grants and Stripe-managed renewals mutually exclusive."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.dao import db
from flaskr.service.billing import (
    checkout,
    checkout_replacement,
    manual_plan_grants,
    renewal,
)
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_PENDING_ORDER_TIMEOUT_DELTA,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
)
from flaskr.service.billing.models import (
    BillingOrder,
    BillingRenewalEvent,
    BillingSubscription,
    CreditWallet,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.user.models import UserInfo
from flaskr.util.datetime import now_utc, to_utc_iso

from tests.service.billing import billing_write_routes_test_helpers
from tests.service.billing.module_patches import patch_order_payment_provider

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime

    from flask import Flask
    from flask.testing import FlaskClient

    from tests.common.fixtures.fake_redis import FakeRedis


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
        yield context


def _grant(
    app: Flask, key: str, *, immediate: bool = False
) -> manual_plan_grants.ManualPlanGrantResult:
    return manual_plan_grants.grant_manual_plan_to_user(
        app,
        user_bid="creator-1",
        product_bid="bill-product-plan-monthly",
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


def test_first_grant_requires_an_active_account_after_provider_probe(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = billing_write_client["app"]

    def cancel_before_grant(_app: Flask, creator_bid: str) -> set[str]:
        UserInfo.query.filter_by(user_bid=creator_bid).one().deleted = 1
        db.session.commit()
        return set()

    monkeypatch.setattr(
        manual_plan_grants, "confirmed_expired_upgrade_sessions", cancel_before_grant
    )
    with pytest.raises(AppError) as exc:
        _grant(app, "first")
    assert exc.value.code == ERROR_CODE["server.user.userNotFound"]
    assert not BillingSubscription.query.count()
    assert not BillingOrder.query.count()


def test_stripe_upgrade_waits_for_queued_grant_to_activate(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
    queued = _grant(app, "queued")

    blocked = _upgrade(client)
    assert billing_write_client["stripe_requests"] == []
    assert blocked["code"] == ERROR_CODE["server.billing.stripeUpgradePendingGrant"]
    assert not BillingOrder.query.filter_by(
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    ).count()

    boundary = current.current_period_end_at
    event = BillingRenewalEvent.query.filter_by(
        subscription_bid=current.subscription_bid,
        event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
        scheduled_at=boundary,
        status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
    ).one()
    monkeypatch.setattr(renewal, "now_utc", lambda: boundary)
    monkeypatch.setattr(checkout, "now_utc", lambda: boundary)
    for provider in ("stripe", "alipay"):
        blocked = _upgrade(client, provider)
        assert blocked["code"] == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
    assert BillingSubscription.query.count() == 1
    assert BillingOrder.query.count() == 2
    assert not billing_write_client["stripe_requests"]
    assert not billing_write_client["native_requests"]
    result = renewal.run_billing_renewal_event(
        app, renewal_event_bid=event.renewal_event_bid
    )
    assert result.bill_order_bid == queued.bill_order_bid
    assert CreditWallet.query.one().reserved_credits == 0
    assert _upgrade(client)["code"] == 0
    assert len(billing_write_client["stripe_requests"]) == 1
    assert (
        BillingOrder.query.filter_by(
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
            subscription_bid=current.subscription_bid,
            status=BILLING_ORDER_STATUS_PENDING,
        ).count()
        == 1
    )


def test_checkout_after_expiry_without_reservations_is_available(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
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
    current = _grant(app, "current")
    boundary = current.current_period_end_at
    assert boundary is not None
    if next_cycle != "none":
        queued = _grant(app, "queued")
        if next_cycle == "activated":
            # The worker's commit is already visible when the locking read runs.
            monkeypatch.setattr(renewal, "now_utc", lambda: boundary)
            activated = renewal.run_billing_renewal_event(
                app, subscription_bid=current.subscription_bid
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


def test_checkout_sees_grant_activated_during_overdue_check(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
    queued = _grant(app, "queued")
    boundary = current.current_period_end_at
    monkeypatch.setattr(checkout, "now_utc", lambda: boundary)
    monkeypatch.setattr(renewal, "now_utc", lambda: boundary)
    check = checkout.has_overdue_plan_grant

    def activate_before_check(creator_bid: str, *, as_of: datetime) -> bool:
        # The worker finishes after the active lookup misses the expired
        # period, but before the reservation check sees the new state.
        activated = renewal.run_billing_renewal_event(
            app, subscription_bid=current.subscription_bid
        )
        assert activated.bill_order_bid == queued.bill_order_bid
        return check(creator_bid, as_of=as_of)

    monkeypatch.setattr(checkout, "has_overdue_plan_grant", activate_before_check)
    response = _upgrade(client, "alipay")
    assert response["code"] == 0
    order = BillingOrder.query.filter_by(status=BILLING_ORDER_STATUS_PENDING).one()
    assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    assert order.subscription_bid == current.subscription_bid
    assert BillingSubscription.query.count() == 1


def test_native_upgrade_remains_available_with_queued_grant(
    billing_write_client: dict[str, object],
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    _grant(app, "current")
    _grant(app, "queued")
    assert _upgrade(client, "alipay")["code"] == 0
    assert len(billing_write_client["native_requests"]) == 1
    assert _grant(app, "later").effective_mode == "after_current"


@pytest.mark.parametrize("immediate", [False, True])
@pytest.mark.parametrize("plan_expired", [False, True])
def test_operator_cannot_grant_during_payable_stripe_upgrade(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    immediate: bool,
    plan_expired: bool,
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
    boundary = current.current_period_end_at
    assert boundary is not None
    if plan_expired:
        monkeypatch.setattr(
            checkout, "now_utc", lambda: boundary - timedelta(seconds=1)
        )
    pending = _upgrade(client)
    assert pending["code"] == 0
    if plan_expired:
        monkeypatch.setattr(checkout, "now_utc", lambda: boundary)
        monkeypatch.setattr(checkout_replacement, "now_utc", lambda: boundary)
        monkeypatch.setattr(manual_plan_grants, "now_utc", lambda: boundary)
    with pytest.raises(AppError) as exc:
        _grant(app, "new-plan", immediate=immediate)
    assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
    assert BillingOrder.query.count() == 2
    assert BillingSubscription.query.one().subscription_bid == current.subscription_bid
    order = BillingOrder.query.filter_by(status=BILLING_ORDER_STATUS_PENDING).one()
    assert order.bill_order_bid == pending["data"]["bill_order_bid"]
    assert CreditWallet.query.one().available_credits == 5
    assert CreditWallet.query.one().reserved_credits == 0


@pytest.mark.parametrize(
    ("lease_lost", "immediate", "plan_expired"),
    [
        (False, False, False),
        (True, False, False),
        (True, True, False),
        (True, True, True),
    ],
)
def test_reopening_stripe_upgrade_cannot_overlap_grant_past_local_deadline(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: FakeRedis,
    lease_lost: bool,
    immediate: bool,
    plan_expired: bool,
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
    if plan_expired:
        # The subscription ends as the grant acquires the abandoned lease.
        boundary = current.current_period_end_at
        assert boundary is not None
        start = boundary - BILLING_PENDING_ORDER_TIMEOUT_DELTA - timedelta(seconds=31)
        monkeypatch.setattr(checkout, "now_utc", lambda: start)
    # Leave the upgrade pending with no session, as after a provider outage.
    pending = checkout._prepare_subscription_checkout(
        app,
        normalized_creator_bid="creator-1",
        product_bid="bill-product-plan-monthly-pro",
        checkout_action="upgrade_immediate",
        payment_provider="stripe",
        channel="checkout_session",
    )
    order = BillingOrder.query.filter_by(bill_order_bid=pending.bill_order_bid).one()
    assert not order.provider_reference_id
    deadline = order.expires_at
    provider = checkout_replacement.get_payment_provider("stripe")
    create_subscription = provider.create_subscription
    expire_session = provider.expire_checkout_session

    def create_across_deadline(*, request: object, app: Flask) -> object:
        after_deadline = deadline + timedelta(seconds=31 if lease_lost else 1)
        monkeypatch.setattr(checkout, "now_utc", lambda: after_deadline)
        monkeypatch.setattr(checkout_replacement, "now_utc", lambda: after_deadline)
        monkeypatch.setattr(manual_plan_grants, "now_utc", lambda: after_deadline)
        if lease_lost:
            key = checkout.subscription_checkout_lock_key(app, "creator-1")
            mock_redis_client._locks.pop(key)
            grant = _grant(app, "racing", immediate=immediate)
            assert grant.effective_mode == (
                "immediate" if immediate else "after_current"
            )
            if plan_expired:
                assert grant.subscription_bid != current.subscription_bid
                assert grant.current_period_start_at == current.current_period_end_at
        else:
            with pytest.raises(AppError) as exc:
                _grant(app, "racing")
            assert exc.value.code == ERROR_CODE["server.billing.manualPlanGrantBusy"]
        return create_subscription(request=request, app=app)

    def expire_conflict(*, session_id: str, app: Flask) -> object:
        assert not db.session().in_transaction()
        return expire_session(session_id=session_id, app=app)

    monkeypatch.setattr(provider, "create_subscription", create_across_deadline)
    monkeypatch.setattr(provider, "expire_checkout_session", expire_conflict)
    patch_order_payment_provider(monkeypatch, lambda _: provider)
    monkeypatch.setattr(checkout, "now_utc", lambda: deadline - timedelta(seconds=1))
    reopened = client.post(
        f"/api/billing/orders/{pending.bill_order_bid}/checkout",
        json={"channel": "checkout_session"},
    ).get_json(force=True)
    assert len(billing_write_client["stripe_requests"]) == 1
    if lease_lost:
        expected_error = (
            "server.order.orderPayExpired"
            if immediate
            else "server.billing.stripeUpgradePendingGrant"
        )
        assert reopened["code"] == ERROR_CODE[expected_error]
        assert not (reopened.get("data") or {}).get("redirect_url")
        assert billing_write_client["stripe_expire_requests"] == [
            {"session_id": f"cs_{pending.bill_order_bid}"}
        ]
        assert CreditWallet.query.one().reserved_credits == (0 if immediate else 5)
        if immediate:
            monkeypatch.setattr(provider, "create_subscription", create_subscription)
            fresh = _upgrade(client)
            assert fresh["code"] == 0
            assert fresh["data"]["bill_order_bid"] != pending.bill_order_bid
            assert fresh["data"]["redirect_url"]
    else:
        assert reopened["code"] == 0
        assert reopened["data"]["redirect_url"]
        assert CreditWallet.query.one().reserved_credits == 0


def test_expired_upgrade_allows_grant_but_cannot_be_reopened_over_it(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    _grant(app, "current")
    pending = _upgrade(client)
    assert pending["code"] == 0
    order = BillingOrder.query.filter_by(
        bill_order_bid=pending["data"]["bill_order_bid"]
    ).one()
    order.expires_at = now_utc() - timedelta(seconds=1)
    session_id = order.provider_reference_id
    db.session.commit()
    provider = checkout_replacement.get_payment_provider("stripe")
    monkeypatch.setattr(
        provider,
        "retrieve_checkout_session",
        Mock(
            return_value={
                "id": session_id,
                "status": "expired",
                "payment_status": "unpaid",
            }
        ),
    )
    patch_order_payment_provider(monkeypatch, lambda _: provider)
    assert _grant(app, "queued").effective_mode == "after_current"

    # Simulate a checkout saved before the two operations became exclusive.
    order.expires_at = now_utc() + timedelta(minutes=5)
    db.session.commit()
    reopened = client.post(
        f"/api/billing/orders/{order.bill_order_bid}/checkout",
        json={"channel": "checkout_session"},
    ).get_json(force=True)
    assert reopened["code"] == ERROR_CODE["server.billing.stripeUpgradePendingGrant"]
    assert len(billing_write_client["stripe_requests"]) == 1
    assert billing_write_client["stripe_expire_requests"] == []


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
        _grant(app, "queued")
    assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]


@pytest.mark.parametrize(
    ("immediate", "plan_expired"), [(False, False), (True, False), (False, True)]
)
@pytest.mark.parametrize(
    ("status", "payment_status"),
    [
        ("complete", "paid"),
        ("open", "unpaid"),
        ("unreachable", ""),
        ("expired", "unpaid"),
    ],
)
def test_timed_out_upgrade_needs_provider_confirmation_before_reserving(
    billing_write_client: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    mock_redis_client: FakeRedis,
    status: str,
    payment_status: str,
    immediate: bool,
    plan_expired: bool,
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
    pending = _upgrade(client)
    assert pending["code"] == 0
    bid = pending["data"]["bill_order_bid"]
    order = BillingOrder.query.filter_by(bill_order_bid=bid).one()
    session_id = order.provider_reference_id
    order.expires_at = now_utc() - timedelta(hours=1)
    order.metadata_json = {
        **order.metadata_json,
        "checkout": {
            **order.metadata_json["checkout"],
            "expires_at": to_utc_iso(now_utc() - timedelta(seconds=1)),
        },
    }
    db.session.commit()
    client.post(
        f"/api/billing/orders/{bid}/checkout",
        json={"channel": "checkout_session"},
    )
    db.session.refresh(order)
    assert order.status == BILLING_ORDER_STATUS_TIMEOUT
    provider = checkout_replacement.get_payment_provider("stripe")
    probes = []

    def retrieve(*, session_id: str, app: Flask) -> dict:
        assert app is billing_write_client["app"]
        key = checkout.subscription_checkout_lock_key(app, "creator-1")
        probes.append(
            (session_id, db.session().in_transaction(), key in mock_redis_client._locks)
        )
        if status == "unreachable":
            raise TimeoutError
        return {"id": session_id, "status": status, "payment_status": payment_status}

    monkeypatch.setattr(provider, "retrieve_checkout_session", retrieve)
    patch_order_payment_provider(monkeypatch, lambda _: provider)
    if plan_expired:
        monkeypatch.setattr(checkout, "now_utc", lambda: current.current_period_end_at)
        monkeypatch.setattr(
            checkout_replacement, "now_utc", lambda: current.current_period_end_at
        )
        monkeypatch.setattr(
            manual_plan_grants, "now_utc", lambda: current.current_period_end_at
        )
    if status == "expired":
        granted = _grant(app, "new-plan", immediate=immediate)
        starts_now = immediate or plan_expired
        assert granted.effective_mode == (
            "immediate" if starts_now else "after_current"
        )
        assert CreditWallet.query.one().reserved_credits == (0 if starts_now else 5)
        if plan_expired:
            assert granted.subscription_bid != current.subscription_bid
            assert granted.current_period_start_at == current.current_period_end_at
            assert BillingSubscription.query.count() == 2
    else:
        with pytest.raises(AppError) as exc:
            _grant(app, "new-plan", immediate=immediate)
        assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]
        assert BillingSubscription.query.count() == 1
        assert BillingOrder.query.count() == 2
        assert CreditWallet.query.one().reserved_credits == 0
    assert probes == [(session_id, False, False)]

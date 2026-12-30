"""Exercise checkout priority and operator gifts across a period boundary."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.dao import db
from flaskr.service.billing import (
    checkout,
    manual_plan_grants,
    provider_state,
    renewal,
)
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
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
from tests.service.billing.module_patches import patch_subscription_clock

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


def _event_bid() -> str:
    return (
        BillingRenewalEvent.query.filter_by(
            event_type=BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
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


def test_checkout_sees_grant_activated_during_overdue_check(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
    queued = _grant(app, "queued")
    boundary = current.current_period_end_at
    monkeypatch.setattr(checkout, "now_utc", lambda: boundary)
    _set_worker_time(monkeypatch, boundary)
    check = checkout.has_overdue_plan_grant

    def activate_before_check(creator_bid: str, *, as_of: datetime) -> bool:
        # The worker finishes after the active lookup misses the expired
        # period, but before the reservation check sees the new state.
        activated = renewal.run_billing_renewal_event(
            app, renewal_event_bid=_event_bid()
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


def test_stripe_purchase_wins_over_a_scheduled_gift(
    billing_write_client: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = billing_write_client["app"], billing_write_client["client"]
    current = _grant(app, "current")
    gift = _grant(app, "queued")
    assert _upgrade(client)["code"] == 0
    assert len(billing_write_client["stripe_requests"]) == 1
    with pytest.raises(AppError) as exc:
        _grant(app, "immediate", immediate=True)
    assert exc.value.code == ERROR_CODE["server.billing.subscriptionCheckoutBusy"]

    bid = _event_bid()
    _set_worker_time(monkeypatch, current.current_period_end_at)
    assert (
        renewal.run_billing_renewal_event(app, renewal_event_bid=bid).status
        == "pending_payment"
    )
    sub = BillingSubscription.query.one()
    assert provider_state.apply_billing_subscription_provider_update(
        app,
        sub,
        provider="stripe",
        event_type="customer.subscription.updated",
        payload={},
        data_object={
            "id": "sub_managed",
            "status": "active",
            "current_period_end": to_utc_iso(
                sub.current_period_end_at + timedelta(days=30)
            ),
        },
    )
    db.session.commit()
    assert (
        renewal.run_billing_renewal_event(app, renewal_event_bid=bid).status == "failed"
    )
    assert BillingSubscription.query.one().billing_provider == "stripe"
    assert (
        BillingOrder.query.filter_by(bill_order_bid=gift.bill_order_bid).one().paid_at
        is None
    )
    assert CreditWallet.query.one().reserved_credits == 0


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

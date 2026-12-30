"""Verify the behavior that depends on the named billing status sets and providers."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import Mock
from uuid import uuid4

import pytest
from flaskr.dao import db
from flaskr.service.billing import (
    notifications,
    order_sync,
    provider_event_lookups,
    provider_state,
    renewal,
    serializers,
    subscription_repairs,
    subscriptions,
    trials,
)
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_INIT,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_REFUNDED,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_TOPUP,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    BILLING_SUBSCRIPTION_STATUS_EXPIRED,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
)
from flaskr.service.billing.models import BillingOrder, BillingSubscription
from flaskr.service.common.models import AppError
from flaskr.util.datetime import now_utc

from tests.common.fixtures.model_factories import make_billing_order
from tests.service.billing.test_checkout_state_transition_contracts import _seed

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

# Every subscription status, with whether the subscription has started and has
# not ended. The expectations are written out here instead of being read from
# the constants under test.
_SUBSCRIPTION_STATUS_CASES = [
    pytest.param(BILLING_SUBSCRIPTION_STATUS_DRAFT, False, id="draft"),
    pytest.param(BILLING_SUBSCRIPTION_STATUS_ACTIVE, True, id="active"),
    pytest.param(BILLING_SUBSCRIPTION_STATUS_PAST_DUE, True, id="past_due"),
    pytest.param(BILLING_SUBSCRIPTION_STATUS_PAUSED, True, id="paused"),
    pytest.param(
        BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED, True, id="cancel_scheduled"
    ),
    pytest.param(BILLING_SUBSCRIPTION_STATUS_CANCELED, False, id="canceled"),
    pytest.param(BILLING_SUBSCRIPTION_STATUS_EXPIRED, False, id="expired"),
]

# Every order status, with whether a renewal order in it still waits for a
# successful payment.
_ORDER_STATUS_CASES = [
    pytest.param(BILLING_ORDER_STATUS_INIT, False, id="init"),
    pytest.param(BILLING_ORDER_STATUS_PENDING, True, id="pending"),
    pytest.param(BILLING_ORDER_STATUS_PAID, False, id="paid"),
    pytest.param(BILLING_ORDER_STATUS_FAILED, True, id="failed"),
    pytest.param(BILLING_ORDER_STATUS_REFUNDED, False, id="refunded"),
    pytest.param(BILLING_ORDER_STATUS_CANCELED, False, id="canceled"),
    pytest.param(BILLING_ORDER_STATUS_TIMEOUT, False, id="timeout"),
]


def _seed_subscription(status: int) -> BillingSubscription:
    _, _, plan = _seed(subscription=True)
    assert plan is not None
    plan.status = status
    db.session.commit()
    return plan


def _seed_renewal_order(
    status: int,
    *,
    cycle_start_at: datetime | None = None,
    cycle_end_at: datetime | None = None,
) -> BillingOrder:
    metadata: dict[str, object] = {}
    if cycle_start_at is not None:
        metadata["renewal_cycle_start_at"] = cycle_start_at.isoformat()
    if cycle_end_at is not None:
        metadata["renewal_cycle_end_at"] = cycle_end_at.isoformat()
    order = make_billing_order(
        bill_order_bid=uuid4().hex,
        creator_bid=uuid4().hex,
        product_bid=uuid4().hex,
        subscription_bid=uuid4().hex,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        payment_provider="stripe",
        status=status,
        payable_amount=1000,
        metadata_json=metadata,
    )
    db.session.add(order)
    db.session.commit()
    return order


def _subscription_user_count() -> int:
    lines: list[str] = []
    notifications._append_subscription_user_count_line(lines)
    assert len(lines) == 1
    return int(lines[0].rsplit("：", 1)[1])


@pytest.mark.parametrize(("status", "is_live"), _SUBSCRIPTION_STATUS_CASES)
def test_only_a_live_subscription_past_its_period_end_is_shown_as_expired(
    status: int, is_live: bool
) -> None:
    ended = BillingSubscription(
        status=status, current_period_end_at=now_utc() - timedelta(days=1)
    )
    running = BillingSubscription(
        status=status, current_period_end_at=now_utc() + timedelta(days=1)
    )
    open_ended = BillingSubscription(status=status, current_period_end_at=None)

    assert serializers._resolve_runtime_subscription_status(ended) == (
        BILLING_SUBSCRIPTION_STATUS_EXPIRED if is_live else status
    )
    assert serializers._resolve_runtime_subscription_status(running) == status
    assert serializers._resolve_runtime_subscription_status(open_ended) == status


@pytest.mark.parametrize(("status", "is_live"), _SUBSCRIPTION_STATUS_CASES)
def test_cancel_is_accepted_only_for_a_live_subscription(
    status: int, is_live: bool, app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Mock(
        cancel_subscription=Mock(
            return_value=SimpleNamespace(raw_response={"cancel_at_period_end": True})
        )
    )
    monkeypatch.setattr(
        subscriptions, "get_payment_provider", Mock(return_value=provider)
    )
    with app.app_context():
        plan = _seed_subscription(status)
        plan.provider_subscription_id = "sub_test"
        db.session.commit()
        payload = {"subscription_bid": plan.subscription_bid}

        if is_live:
            subscriptions.cancel_billing_subscription(app, plan.creator_bid, payload)
        else:
            with pytest.raises(AppError):
                subscriptions.cancel_billing_subscription(
                    app, plan.creator_bid, payload
                )

        db.session.expire_all()
        if is_live:
            assert plan.status == BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED
            assert plan.cancel_at_period_end == 1
            provider.cancel_subscription.assert_called_once()
        else:
            assert plan.status == status
            assert plan.cancel_at_period_end == 0
            provider.cancel_subscription.assert_not_called()


@pytest.mark.parametrize(("status", "is_live"), _SUBSCRIPTION_STATUS_CASES)
def test_trial_lookup_finds_only_a_live_subscription(
    status: int, is_live: bool, app: Flask
) -> None:
    with app.app_context():
        plan = _seed_subscription(status)

        found = trials._load_active_creator_subscription(plan.creator_bid)

        assert (found is not None) is is_live
        if is_live:
            assert found.subscription_bid == plan.subscription_bid


@pytest.mark.parametrize(("status", "is_live"), _SUBSCRIPTION_STATUS_CASES)
def test_topup_credits_expire_only_with_a_live_subscription(
    status: int, is_live: bool, app: Flask
) -> None:
    with app.app_context():
        plan = _seed_subscription(status)

        found = subscription_repairs._load_topup_expiry_subscription_for_bucket(
            plan.creator_bid,
            bucket_effective_from=now_utc(),
            bucket_effective_to=None,
        )

        assert (found is not None) is is_live
        if is_live:
            assert found.subscription_bid == plan.subscription_bid


@pytest.mark.parametrize(("status", "is_live"), _SUBSCRIPTION_STATUS_CASES)
def test_paid_notification_counts_only_creators_with_a_live_subscription(
    status: int, is_live: bool, app: Flask
) -> None:
    with app.app_context():
        before = _subscription_user_count()
        _seed_subscription(status)

        assert _subscription_user_count() - before == int(is_live)


@pytest.mark.parametrize(("status", "is_unsettled"), _ORDER_STATUS_CASES)
@pytest.mark.parametrize(
    "stripe_status", ["past_due", "unpaid", "incomplete_expired", "canceled"]
)
def test_failed_stripe_subscription_event_finds_only_an_unsettled_renewal_order(
    stripe_status: str, status: int, is_unsettled: bool, app: Flask
) -> None:
    with app.app_context():
        order = _seed_renewal_order(status)

        found = provider_state.load_billing_renewal_order_for_stripe_event(
            order.subscription_bid, {"status": stripe_status}
        )

        assert (found is not None) is is_unsettled
        if is_unsettled:
            assert found.bill_order_bid == order.bill_order_bid


@pytest.mark.parametrize(("status", "is_unsettled"), _ORDER_STATUS_CASES)
@pytest.mark.parametrize("stripe_status", ["active", "trialing"])
def test_paid_stripe_subscription_event_finds_only_an_unsettled_order_of_its_cycle(
    stripe_status: str, status: int, is_unsettled: bool, app: Flask
) -> None:
    cycle_start_at = now_utc().replace(microsecond=0)
    cycle_end_at = cycle_start_at + timedelta(days=30)
    with app.app_context():
        order = _seed_renewal_order(
            status, cycle_start_at=cycle_start_at, cycle_end_at=cycle_end_at
        )
        other_cycle = make_billing_order(
            bill_order_bid=uuid4().hex,
            creator_bid=order.creator_bid,
            product_bid=order.product_bid,
            subscription_bid=order.subscription_bid,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            payment_provider="stripe",
            status=BILLING_ORDER_STATUS_PENDING,
            payable_amount=1000,
            metadata_json={
                "renewal_cycle_start_at": cycle_end_at.isoformat(),
                "renewal_cycle_end_at": (cycle_end_at + timedelta(days=30)).isoformat(),
            },
        )
        db.session.add(other_cycle)
        db.session.commit()

        found = provider_state.load_billing_renewal_order_for_stripe_event(
            order.subscription_bid,
            {
                "status": stripe_status,
                "current_period_start": cycle_start_at,
                "current_period_end": cycle_end_at,
            },
        )

        assert (found is not None) is is_unsettled
        if is_unsettled:
            assert found.bill_order_bid == order.bill_order_bid


@pytest.mark.parametrize(("status", "is_unsettled"), _ORDER_STATUS_CASES)
def test_renewal_retry_targets_only_an_unsettled_renewal_order(
    status: int, is_unsettled: bool, app: Flask
) -> None:
    with app.app_context():
        order = _seed_renewal_order(status)

        found = renewal._resolve_retry_target_order(
            event=None, subscription_bid=order.subscription_bid
        )

        assert (found is not None) is is_unsettled
        if is_unsettled:
            assert found.bill_order_bid == order.bill_order_bid


@pytest.mark.parametrize(
    ("provider", "order_type", "metadata", "expected"),
    [
        pytest.param(
            "stripe",
            BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            {},
            "subscription",
            id="stripe-renewal",
        ),
        pytest.param(
            "stripe",
            BILLING_ORDER_TYPE_SUBSCRIPTION_START,
            {},
            "checkout_session",
            id="stripe-start",
        ),
        pytest.param(
            "stripe",
            BILLING_ORDER_TYPE_TOPUP,
            {},
            "checkout_session",
            id="stripe-topup",
        ),
        pytest.param(
            "alipay",
            BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            {},
            "payment",
            id="alipay-renewal",
        ),
        pytest.param(
            "wechatpay", BILLING_ORDER_TYPE_TOPUP, {}, "payment", id="wechatpay-topup"
        ),
        pytest.param(
            "pingxx", BILLING_ORDER_TYPE_SUBSCRIPTION_START, {}, "", id="pingxx"
        ),
        pytest.param(
            "manual", BILLING_ORDER_TYPE_SUBSCRIPTION_START, {}, "", id="manual"
        ),
        pytest.param(
            "alipay",
            BILLING_ORDER_TYPE_TOPUP,
            {"provider_reference_type": "Charge"},
            "charge",
            id="metadata-wins",
        ),
    ],
)
def test_provider_reference_type_follows_the_payment_provider(
    provider: str, order_type: int, metadata: dict[str, object], expected: str
) -> None:
    order = BillingOrder(
        payment_provider=provider, order_type=order_type, metadata_json=metadata
    )

    assert order_sync._resolve_billing_order_provider_reference_type(order) == expected


@pytest.mark.parametrize(
    ("provider", "is_found"),
    [
        pytest.param("stripe", True, id="stripe"),
        pytest.param("alipay", False, id="alipay"),
        pytest.param("wechatpay", False, id="wechatpay"),
    ],
)
def test_stripe_checkout_session_event_finds_only_a_stripe_order(
    provider: str, is_found: bool, app: Flask
) -> None:
    session_id = f"cs_{uuid4().hex}"
    with app.app_context():
        order = make_billing_order(
            bill_order_bid=uuid4().hex,
            creator_bid=uuid4().hex,
            product_bid=uuid4().hex,
            order_type=BILLING_ORDER_TYPE_TOPUP,
            payment_provider=provider,
            status=BILLING_ORDER_STATUS_PENDING,
            payable_amount=1000,
            provider_reference_id=session_id,
            metadata_json={},
        )
        db.session.add(order)
        db.session.commit()

        found = provider_event_lookups.load_billing_order_for_stripe_event(
            bill_order_bid="", data_object={"id": session_id}
        )

        assert (found is not None) is is_found
        if is_found:
            assert found.bill_order_bid == order.bill_order_bid


def test_stripe_event_without_a_checkout_session_id_finds_no_order(app: Flask) -> None:
    reference_id = f"pi_{uuid4().hex}"
    with app.app_context():
        order = make_billing_order(
            bill_order_bid=uuid4().hex,
            creator_bid=uuid4().hex,
            product_bid=uuid4().hex,
            order_type=BILLING_ORDER_TYPE_TOPUP,
            payment_provider="stripe",
            status=BILLING_ORDER_STATUS_PENDING,
            payable_amount=1000,
            provider_reference_id=reference_id,
            metadata_json={},
        )
        db.session.add(order)
        db.session.commit()

        assert (
            provider_event_lookups.load_billing_order_for_stripe_event(
                bill_order_bid="", data_object={"id": reference_id}
            )
            is None
        )

"""Pin what account cancellation reads from and does to a user's subscriptions."""

from __future__ import annotations

import uuid
from datetime import timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.dao import db
from flaskr.service.billing import subscriptions as billing_subscriptions
from flaskr.service.billing.consts import (
    BILLING_PRODUCT_TYPE_PLAN,
    BILLING_RENEWAL_EVENT_STATUS_CANCELED,
    BILLING_RENEWAL_EVENT_STATUS_FAILED,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
    BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED,
    BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_RENEWAL_EVENT_TYPE_RECONCILE,
    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
    BILLING_RENEWAL_EVENT_TYPE_RETRY,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    BILLING_SUBSCRIPTION_STATUS_EXPIRED,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
)
from flaskr.service.billing.models import (
    BillingOrder,
    BillingProduct,
    BillingRenewalEvent,
    BillingSubscription,
)
from flaskr.service.common.models import AppError
from flaskr.service.user.account_cancellation import (
    cancel_account_subscription_renewals,
    get_account_cancellation_preview,
)
from flaskr.service.user.consts import USER_STATE_REGISTERED
from flaskr.service.user.models import AuthCredential, UserInfo, UserToken
from flaskr.service.user.repository import create_user_entity
from flaskr.util.datetime import now_utc

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask import Flask

_TABLES = (
    BillingRenewalEvent,
    BillingOrder,
    BillingSubscription,
    BillingProduct,
    UserToken,
    AuthCredential,
    UserInfo,
)


@pytest.fixture(autouse=True)
def _isolated_tables(app: Flask) -> Iterator[None]:
    def clear() -> None:
        with app.app_context():
            for model in _TABLES:
                db.session.query(model).delete()
            db.session.commit()

    clear()
    yield
    clear()


def _user(*, is_operator: bool = False) -> str:
    user_bid = uuid.uuid4().hex[:32]
    user = create_user_entity(
        user_bid=user_bid,
        identify=f"{user_bid[:8]}@example.com",
        nickname="Subscriber",
        language="en-US",
        state=USER_STATE_REGISTERED,
    )
    user.is_operator = 1 if is_operator else 0
    db.session.commit()
    return user_bid


def _subscription(creator_bid: str, **overrides: object) -> BillingSubscription:
    now = now_utc()
    values: dict[str, object] = {
        "subscription_bid": uuid.uuid4().hex,
        "creator_bid": creator_bid,
        "product_bid": "product",
        "status": BILLING_SUBSCRIPTION_STATUS_ACTIVE,
        "billing_provider": "manual",
        "current_period_start_at": now - timedelta(days=1),
        "current_period_end_at": now + timedelta(days=29),
    }
    values.update(overrides)
    row = BillingSubscription(**values)
    db.session.add(row)
    db.session.commit()
    return row


def _event(subscription: BillingSubscription, *, event_type: int, status: int) -> str:
    event_bid = uuid.uuid4().hex
    db.session.add(
        BillingRenewalEvent(
            renewal_event_bid=event_bid,
            subscription_bid=subscription.subscription_bid,
            creator_bid=subscription.creator_bid,
            event_type=event_type,
            scheduled_at=now_utc() + timedelta(days=29),
            status=status,
        )
    )
    db.session.commit()
    return event_bid


def _event_status(event_bid: str) -> int:
    db.session.expire_all()
    return (
        BillingRenewalEvent.query.filter(
            BillingRenewalEvent.renewal_event_bid == event_bid
        )
        .one()
        .status
    )


def _events(subscription: BillingSubscription) -> list[tuple[int, int]]:
    db.session.expire_all()
    return [
        (row.event_type, row.status)
        for row in BillingRenewalEvent.query.filter(
            BillingRenewalEvent.subscription_bid == subscription.subscription_bid
        )
    ]


def _state(subscription: BillingSubscription) -> tuple[int, int]:
    db.session.expire_all()
    return subscription.status, subscription.cancel_at_period_end


_CANCEL_SCHEDULED = (BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED, 1)


@pytest.mark.parametrize(
    ("overrides", "is_renewing"),
    [
        ({"status": BILLING_SUBSCRIPTION_STATUS_ACTIVE}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_PAST_DUE}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_PAUSED}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED}, False),
        ({"status": BILLING_SUBSCRIPTION_STATUS_DRAFT}, False),
        ({"status": BILLING_SUBSCRIPTION_STATUS_CANCELED}, False),
        ({"status": BILLING_SUBSCRIPTION_STATUS_EXPIRED}, False),
        ({"cancel_at_period_end": 1}, False),
        ({"deleted": 1}, False),
    ],
)
def test_only_a_subscription_that_would_still_renew_is_counted_and_cancelled(
    overrides: dict[str, object], is_renewing: bool, app: Flask
) -> None:
    with app.app_context():
        user_bid = _user()
        subscription = _subscription(user_bid, **overrides)
        before = _state(subscription)

        preview = get_account_cancellation_preview(
            app, user_bid=user_bid, operator_user_bid="operator"
        )
        result = cancel_account_subscription_renewals(
            app, user_bid=user_bid, operator_user_bid="operator"
        )

        assert preview["subscription_renewal_count"] == (1 if is_renewing else 0)
        assert (
            {"code": "subscription_cancellation_required", "count": 1}
            in preview["blockers"]
        ) is is_renewing
        assert result["cancelled_subscription_count"] == (1 if is_renewing else 0)
        assert _state(subscription) == (_CANCEL_SCHEDULED if is_renewing else before)
        assert result["preview"]["subscription_renewal_count"] == 0


def test_another_users_subscription_is_left_alone(app: Flask) -> None:
    with app.app_context():
        user_bid = _user()
        other = _subscription(_user())

        result = cancel_account_subscription_renewals(
            app, user_bid=user_bid, operator_user_bid="operator"
        )

        assert result["cancelled_subscription_count"] == 0
        assert _state(other) == (BILLING_SUBSCRIPTION_STATUS_ACTIVE, 0)


def test_a_manual_subscription_is_scheduled_to_end_and_loses_its_open_events(
    app: Flask,
) -> None:
    with app.app_context():
        user_bid = _user()
        subscription = _subscription(user_bid)
        untouched = _subscription(user_bid, cancel_at_period_end=1)
        started_at = now_utc()
        open_events = [
            _event(subscription, event_type=event_type, status=status)
            for event_type, status in [
                (
                    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
                    BILLING_RENEWAL_EVENT_STATUS_PENDING,
                ),
                (BILLING_RENEWAL_EVENT_TYPE_RETRY, BILLING_RENEWAL_EVENT_STATUS_FAILED),
                (
                    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
                    BILLING_RENEWAL_EVENT_STATUS_PENDING,
                ),
            ]
        ]
        kept_events = {
            _event(subscription, event_type=event_type, status=status): status
            for event_type, status in [
                (
                    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
                    BILLING_RENEWAL_EVENT_STATUS_SUCCEEDED,
                ),
                (
                    BILLING_RENEWAL_EVENT_TYPE_RETRY,
                    BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
                ),
                (
                    BILLING_RENEWAL_EVENT_TYPE_RECONCILE,
                    BILLING_RENEWAL_EVENT_STATUS_PENDING,
                ),
            ]
        }
        kept_events[
            _event(
                untouched,
                event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
                status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
            )
        ] = BILLING_RENEWAL_EVENT_STATUS_PENDING

        result = cancel_account_subscription_renewals(
            app, user_bid=user_bid, operator_user_bid="operator"
        )

        assert result["cancelled_subscription_count"] == 1
        assert _state(subscription) == _CANCEL_SCHEDULED
        assert subscription.updated_at >= started_at.replace(microsecond=0)
        assert [_event_status(bid) for bid in open_events] == [
            BILLING_RENEWAL_EVENT_STATUS_CANCELED
        ] * 3
        assert {bid: _event_status(bid) for bid in kept_events} == kept_events


def test_a_provider_subscription_is_cancelled_at_the_provider(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Mock(
        cancel_subscription=Mock(
            return_value=SimpleNamespace(raw_response={"cancel_at_period_end": True})
        )
    )
    get_provider = Mock(return_value=provider)
    monkeypatch.setattr(billing_subscriptions, "get_payment_provider", get_provider)
    with app.app_context():
        user_bid = _user()
        subscription = _subscription(
            user_bid, billing_provider="stripe", provider_subscription_id="sub_live"
        )
        subscription_bid = subscription.subscription_bid
        stale_retry = _event(
            subscription,
            event_type=BILLING_RENEWAL_EVENT_TYPE_RETRY,
            status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
        )

        result = cancel_account_subscription_renewals(
            app, user_bid=user_bid, operator_user_bid="operator"
        )

        assert result["cancelled_subscription_count"] == 1
        get_provider.assert_called_once_with("stripe")
        provider.cancel_subscription.assert_called_once_with(
            subscription_bid=subscription_bid,
            provider_subscription_id="sub_live",
            app=app,
        )
        assert _state(subscription) == _CANCEL_SCHEDULED
        assert subscription.metadata_json["latest_source"] == "api_cancel"
        assert _event_status(stale_retry) == BILLING_RENEWAL_EVENT_STATUS_CANCELED


def test_manual_and_provider_subscriptions_are_cancelled_in_one_call(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    get_provider = Mock()
    monkeypatch.setattr(billing_subscriptions, "get_payment_provider", get_provider)
    with app.app_context():
        user_bid = _user()
        manual = _subscription(user_bid, billing_provider=" Manual ")
        native = _subscription(user_bid, billing_provider="alipay")

        result = cancel_account_subscription_renewals(
            app, user_bid=f" {user_bid} ", operator_user_bid="operator"
        )

        assert result["cancelled_subscription_count"] == 2
        assert _state(manual) == _CANCEL_SCHEDULED
        assert _state(native) == _CANCEL_SCHEDULED
        # Only the subscription a provider renews gets an event that ends it.
        assert _events(manual) == []
        assert _events(native) == [
            (
                BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
                BILLING_RENEWAL_EVENT_STATUS_PENDING,
            )
        ]
        # Without a provider subscription id there is nothing to cancel remotely.
        get_provider.assert_not_called()


@pytest.mark.parametrize("blocker", ["self", "operator"])
def test_renewals_are_not_cancelled_for_an_account_that_cannot_be_cancelled(
    blocker: str, app: Flask
) -> None:
    with app.app_context():
        user_bid = _user(is_operator=blocker == "operator")
        subscription = _subscription(user_bid)

        with pytest.raises(AppError):
            cancel_account_subscription_renewals(
                app,
                user_bid=user_bid,
                operator_user_bid=user_bid if blocker == "self" else "operator",
            )

        assert _state(subscription) == (BILLING_SUBSCRIPTION_STATUS_ACTIVE, 0)


def test_preview_lists_the_packages_that_renew_through_a_provider(app: Flask) -> None:
    with app.app_context():
        user_bid = _user()
        db.session.add_all(
            [
                BillingProduct(
                    product_bid="plan-provider",
                    product_code="plan-provider-code",
                    product_type=BILLING_PRODUCT_TYPE_PLAN,
                    display_name_i18n_key="plan.provider",
                ),
                BillingProduct(
                    product_bid="plan-manual",
                    product_code="plan-manual-code",
                    product_type=BILLING_PRODUCT_TYPE_PLAN,
                    display_name_i18n_key="plan.manual",
                ),
            ]
        )
        _subscription(user_bid, product_bid="plan-provider", billing_provider="stripe")
        _subscription(user_bid, product_bid="plan-provider", billing_provider="stripe")
        _subscription(user_bid, product_bid="plan-manual", billing_provider="MANUAL")
        _subscription(
            user_bid,
            product_bid="plan-ended",
            billing_provider="stripe",
            status=BILLING_SUBSCRIPTION_STATUS_EXPIRED,
        )

        preview = get_account_cancellation_preview(
            app, user_bid=user_bid, operator_user_bid="operator"
        )

        assert preview["subscription_renewal_count"] == 3
        assert preview["renewing_packages"] == [
            {
                "product_bid": "plan-provider",
                "product_code": "plan-provider-code",
                "product_name_i18n_key": "plan.provider",
            }
        ]
        assert preview["paid_packages"] == []
        assert preview["can_cancel"] is False

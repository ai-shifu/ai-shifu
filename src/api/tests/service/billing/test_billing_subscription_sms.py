"""Verify billing subscription SMS behavior."""

from __future__ import annotations

import sys
import types
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from flask import Flask
from flaskr import dao
from flaskr.i18n import load_translations
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_ORDER_TYPE_TOPUP,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    BILLING_TRIAL_PRODUCT_BID,
)
from flaskr.service.billing.models import (
    BillingOrder,
    BillingSubscription,
    CreditWalletBucket,
)
from flaskr.service.billing.notifications import (
    BILLING_PAID_FEISHU_TASK_NAME,
    deliver_subscription_purchase_sms,
    requeue_subscription_purchase_sms,
)
from flaskr.service.billing.notifications import (
    TASK_NAME as SUBSCRIPTION_SMS_TASK_NAME,
)
from flaskr.service.billing.order_sync import sync_billing_order
from flaskr.service.billing.tasks import (
    BillingPaidFeishuRetryableError,
    SubscriptionPurchaseSmsRetryableError,
    send_billing_paid_feishu_task,
    send_subscription_purchase_sms_task,
)
from flaskr.service.billing.webhooks import (
    apply_billing_native_notification,
    apply_billing_stripe_notification,
)
from flaskr.service.order.payment_providers.base import PaymentNotificationResult
from flaskr.service.user.consts import USER_STATE_REGISTERED
from flaskr.service.user.models import UserConversion
from flaskr.service.user.repository import create_user_entity, upsert_credential
from flaskr.util.datetime import now_utc

from tests.common.fixtures.bill_products import build_bill_products
from tests.common.fixtures.model_factories import make_billing_order

if TYPE_CHECKING:
    from collections.abc import Iterator


def _utc_epoch(value: datetime) -> int:
    return int(value.replace(tzinfo=UTC).timestamp())


@pytest.fixture
def billing_subscription_sms_app(tmp_path: object) -> Iterator[Flask]:
    db_path = tmp_path / "billing-subscription-sms.sqlite"
    db_uri = f"sqlite:///{db_path}"

    app = Flask(__name__)
    app.testing = True
    app.config.update(
        SQLALCHEMY_DATABASE_URI=db_uri,
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": db_uri,
            "ai_shifu_admin": db_uri,
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"check_same_thread": False}},
        TZ="UTC",
        ALIBABA_CLOUD_SMS_SIGN_NAME="TestSign",
        ALIBABA_CLOUD_SMS_SUBSCRIPTION_SUCCESS_TEMPLATE_CODE="TPL-SUB-001",
    )
    dao.db.init_app(app)
    with app.app_context():
        load_translations(app)
        dao.db.create_all()
        dao.db.session.add_all(build_bill_products())
        dao.db.session.commit()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def _seed_creator(
    app: Flask,
    *,
    creator_bid: str = "creator-1",
    mobile: str | None = "13800000000",
    language: str = "zh-CN",
) -> None:
    identify = mobile or creator_bid
    with app.app_context():
        create_user_entity(
            user_bid=creator_bid,
            identify=identify,
            nickname="Creator",
            language=language,
            state=USER_STATE_REGISTERED,
        )
        if mobile:
            upsert_credential(
                app,
                user_bid=creator_bid,
                provider_name="phone",
                subject_id=mobile,
                subject_format="phone",
                identifier=mobile,
                metadata={},
                verified=True,
            )
        dao.db.session.commit()


def _notification_payload(
    status: str = "pending",
) -> dict[str, dict[str, dict[str, str]]]:
    return {
        "notifications": {
            "subscription_purchase_sms": {
                "status": status,
                "requested_at": "2026-04-20T00:00:00",
            }
        }
    }


def _billing_paid_feishu_payload(
    status: str = "pending",
) -> dict[str, dict[str, dict[str, str]]]:
    return {
        "notifications": {
            "billing_paid_feishu": {
                "status": status,
                "requested_at": "2026-04-20T00:00:00",
            }
        }
    }


def _raise_if_send_notify_called(*args: object, **kwargs: object) -> None:
    _ = (args, kwargs)
    message = "billing paid Feishu delivery should run in a Celery task"
    raise AssertionError(message)


def _create_subscription(
    *,
    subscription_bid: str,
    creator_bid: str = "creator-1",
    product_bid: str = "bill-product-plan-monthly",
    current_period_start_at: datetime,
    current_period_end_at: datetime | None,
) -> BillingSubscription:
    return BillingSubscription(
        subscription_bid=subscription_bid,
        creator_bid=creator_bid,
        product_bid=product_bid,
        status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
        billing_provider="stripe",
        provider_subscription_id=f"sub_{subscription_bid}",
        provider_customer_id=f"customer-{subscription_bid}",
        current_period_start_at=current_period_start_at,
        current_period_end_at=current_period_end_at,
        cancel_at_period_end=0,
        next_product_bid="",
        metadata_json={},
        created_at=current_period_start_at - timedelta(days=1),
        updated_at=current_period_start_at - timedelta(days=1),
    )


def _create_renewal_order(
    *,
    bill_order_bid: str,
    subscription_bid: str,
    creator_bid: str = "creator-1",
    cycle_start_at: datetime,
    cycle_end_at: datetime,
) -> BillingOrder:
    return make_billing_order(
        bill_order_bid=bill_order_bid,
        creator_bid=creator_bid,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        product_bid="bill-product-plan-monthly",
        subscription_bid=subscription_bid,
        payable_amount=990,
        payment_provider="stripe",
        channel="subscription",
        provider_reference_id=f"sub_{subscription_bid}",
        status=BILLING_ORDER_STATUS_PENDING,
        metadata_json={
            "provider_reference_type": "subscription",
            "renewal_cycle_start_at": cycle_start_at.isoformat(),
            "renewal_cycle_end_at": cycle_end_at.isoformat(),
        },
    )


def _create_paid_start_order(
    *,
    bill_order_bid: str,
    subscription_bid: str,
    creator_bid: str = "creator-1",
    paid_at: datetime,
    metadata_json: dict | None = None,
) -> BillingOrder:
    return make_billing_order(
        bill_order_bid=bill_order_bid,
        creator_bid=creator_bid,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_START,
        product_bid="bill-product-plan-monthly",
        subscription_bid=subscription_bid,
        payable_amount=990,
        paid_amount=990,
        payment_provider="stripe",
        channel="checkout_session",
        provider_reference_id="cs_subscription_sms",
        status=BILLING_ORDER_STATUS_PAID,
        paid_at=paid_at,
        metadata_json=metadata_json or _notification_payload(),
    )


def _create_pending_topup_order(
    *,
    bill_order_bid: str,
    creator_bid: str = "creator-1",
    provider_attempt_id: str = "alipay-billing-feishu-topup-1",
) -> BillingOrder:
    return make_billing_order(
        bill_order_bid=bill_order_bid,
        creator_bid=creator_bid,
        order_type=BILLING_ORDER_TYPE_TOPUP,
        product_bid="bill-product-topup-small",
        payable_amount=5000,
        payment_provider="alipay",
        channel="alipay_qr",
        provider_reference_id=provider_attempt_id,
        status=BILLING_ORDER_STATUS_PENDING,
        metadata_json={},
    )


def test_sync_billing_order_enqueues_subscription_purchase_sms_once(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    cycle_start_at = datetime(2026, 5, 1, 0, 0, 0)
    cycle_end_at = datetime(2026, 6, 1, 0, 0, 0)
    enqueued: list[str] = []

    class FakeStripeProvider:
        def sync_reference(
            self, *, provider_reference: str, reference_type: str, app: object
        ) -> object:
            _ = app
            assert reference_type == "subscription"
            return PaymentNotificationResult(
                order_bid="",
                status="manual_sync",
                provider_payload={
                    "subscription": {
                        "id": provider_reference,
                        "customer": "cus_sync_sms_1",
                        "status": "active",
                        "current_period_start": _utc_epoch(cycle_start_at),
                        "current_period_end": _utc_epoch(cycle_end_at),
                        "cancel_at_period_end": False,
                    }
                },
                charge_id=None,
            )

    monkeypatch.setattr(
        "flaskr.service.billing.order_sync.get_payment_provider",
        lambda _channel: FakeStripeProvider(),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.paid_side_effects._enqueue_subscription_purchase_sms",
        lambda _app, *, bill_order_bid: (
            enqueued.append(bill_order_bid) or {"status": "enqueued"}
        ),
    )

    with app.app_context():
        subscription = _create_subscription(
            subscription_bid="sub-sync-sms-1",
            current_period_start_at=cycle_start_at - timedelta(days=30),
            current_period_end_at=cycle_start_at,
        )
        order = _create_renewal_order(
            bill_order_bid="billing-sync-sms-1",
            subscription_bid=subscription.subscription_bid,
            cycle_start_at=cycle_start_at,
            cycle_end_at=cycle_end_at,
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    first_payload = sync_billing_order(
        app,
        "creator-1",
        "billing-sync-sms-1",
        {},
    )
    second_payload = sync_billing_order(
        app,
        "creator-1",
        "billing-sync-sms-1",
        {},
    )

    assert first_payload.status == "paid"
    assert second_payload.status == "paid"
    assert enqueued == ["billing-sync-sms-1"]

    with app.app_context():
        order = BillingOrder.query.filter_by(bill_order_bid="billing-sync-sms-1").one()
        notification = order.metadata_json["notifications"]["subscription_purchase_sms"]
        assert notification["status"] == "pending"
        assert notification["requested_at"].endswith("Z")


def test_stripe_subscription_webhook_enqueues_subscription_purchase_sms_once(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    cycle_start_at = datetime(2026, 7, 1, 0, 0, 0)
    cycle_end_at = datetime(2026, 8, 1, 0, 0, 0)
    enqueued: list[str] = []

    monkeypatch.setattr(
        "flaskr.service.billing.paid_side_effects._enqueue_subscription_purchase_sms",
        lambda _app, *, bill_order_bid: (
            enqueued.append(bill_order_bid) or {"status": "enqueued"}
        ),
    )

    with app.app_context():
        subscription = _create_subscription(
            subscription_bid="sub-webhook-sms-1",
            current_period_start_at=cycle_start_at - timedelta(days=30),
            current_period_end_at=cycle_start_at,
        )
        order = _create_renewal_order(
            bill_order_bid="billing-webhook-sms-1",
            subscription_bid=subscription.subscription_bid,
            cycle_start_at=cycle_start_at,
            cycle_end_at=cycle_end_at,
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    notification = PaymentNotificationResult(
        order_bid="",
        status="customer.subscription.updated",
        provider_payload={
            "type": "customer.subscription.updated",
            "created": _utc_epoch(cycle_end_at),
            "data": {
                "object": {
                    "id": "sub_sub-webhook-sms-1",
                    "customer": "cus_webhook_sms_1",
                    "status": "active",
                    "currency": "usd",
                    "current_period_start": _utc_epoch(cycle_start_at),
                    "current_period_end": _utc_epoch(cycle_end_at),
                    "cancel_at_period_end": False,
                    "metadata": {},
                }
            },
        },
        charge_id=None,
    )

    first_payload, first_status = apply_billing_stripe_notification(app, notification)
    second_payload, second_status = apply_billing_stripe_notification(app, notification)

    assert first_status == 200
    assert second_status == 200
    assert first_payload["status"] == "paid"
    assert second_payload["status"] == "paid"
    assert enqueued == ["billing-webhook-sms-1"]

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-webhook-sms-1"
        ).one()
        notification_payload = order.metadata_json["notifications"][
            "subscription_purchase_sms"
        ]
        assert notification_payload["status"] == "pending"


@pytest.mark.parametrize(
    ("checkout_payload", "expected_failure_code"),
    [
        ({"amount_total": 989, "currency": "cny"}, "provider_amount_mismatch"),
        ({"currency": "cny"}, "provider_amount_missing"),
        ({"amount_total": 990}, "provider_currency_missing"),
    ],
)
def test_stripe_checkout_webhook_rejects_invalid_paid_amount_before_subscription_activation(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
    checkout_payload: dict[str, object],
    expected_failure_code: str,
) -> None:
    app = billing_subscription_sms_app
    now = datetime(2026, 7, 1, 0, 0, 0, tzinfo=UTC)
    enqueued: list[str] = []

    monkeypatch.setattr(
        "flaskr.service.billing.paid_side_effects._enqueue_subscription_purchase_sms",
        lambda _app, *, bill_order_bid: (
            enqueued.append(bill_order_bid) or {"status": "enqueued"}
        ),
    )

    with app.app_context():
        subscription = BillingSubscription(
            subscription_bid="sub-webhook-amount-guard",
            creator_bid="creator-amount-guard",
            product_bid="bill-product-plan-monthly",
            status=BILLING_SUBSCRIPTION_STATUS_DRAFT,
            billing_provider="stripe",
            provider_subscription_id="",
            provider_customer_id="",
            current_period_start_at=now,
            current_period_end_at=None,
            cancel_at_period_end=0,
            next_product_bid="",
            metadata_json={},
        )
        order = make_billing_order(
            bill_order_bid="billing-webhook-amount-guard",
            creator_bid="creator-amount-guard",
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_START,
            product_bid="bill-product-plan-monthly",
            subscription_bid=subscription.subscription_bid,
            payable_amount=990,
            payment_provider="stripe",
            channel="checkout_session",
            provider_reference_id="cs_amount_guard",
            status=BILLING_ORDER_STATUS_PENDING,
            metadata_json={"checkout_type": "subscription"},
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    notification = PaymentNotificationResult(
        order_bid="",
        status="checkout.session.completed",
        provider_payload={
            "type": "checkout.session.completed",
            "created": _utc_epoch(now),
            "data": {
                "object": {
                    "id": "cs_amount_guard",
                    "payment_status": "paid",
                    "payment_intent": "pi_amount_guard",
                    "subscription": "sub_provider_amount_guard",
                    "customer": "cus_provider_amount_guard",
                    "metadata": {"bill_order_bid": "billing-webhook-amount-guard"},
                    **checkout_payload,
                }
            },
        },
        charge_id=None,
    )

    payload, status_code = apply_billing_stripe_notification(app, notification)

    lifecycle_notification = PaymentNotificationResult(
        order_bid="",
        status="customer.subscription.updated",
        provider_payload={
            "type": "customer.subscription.updated",
            "created": _utc_epoch(now + timedelta(seconds=1)),
            "data": {
                "object": {
                    "id": "sub_provider_amount_guard",
                    "customer": "cus_provider_amount_guard",
                    "status": "active",
                    "current_period_start": _utc_epoch(now),
                    "current_period_end": _utc_epoch(now + timedelta(days=30)),
                    "cancel_at_period_end": False,
                    "metadata": {
                        "bill_order_bid": "billing-webhook-amount-guard",
                        "subscription_bid": "sub-webhook-amount-guard",
                    },
                }
            },
        },
        charge_id=None,
    )
    lifecycle_payload, lifecycle_status_code = apply_billing_stripe_notification(
        app, lifecycle_notification
    )

    assert status_code == 200
    assert payload["status"] == "failed"
    assert lifecycle_status_code == 200
    assert lifecycle_payload["status"] == "acknowledged"
    assert enqueued == []

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-webhook-amount-guard"
        ).one()
        subscription = BillingSubscription.query.filter_by(
            subscription_bid="sub-webhook-amount-guard"
        ).one()
        assert order.status == BILLING_ORDER_STATUS_FAILED
        assert order.paid_amount == 0
        assert order.failure_code == expected_failure_code
        assert subscription.status != BILLING_SUBSCRIPTION_STATUS_ACTIVE
        assert subscription.provider_subscription_id == "sub_provider_amount_guard"
        assert (
            CreditWalletBucket.query.filter_by(
                source_bid="billing-webhook-amount-guard"
            ).count()
            == 0
        )


def test_stripe_delayed_checkout_waits_for_async_payment_success(
    billing_subscription_sms_app: object,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    now = datetime(2026, 7, 1, 0, 0, 0, tzinfo=UTC)
    bill_order_bid = "billing-delayed-topup-1"

    with app.app_context():
        order = _create_pending_topup_order(
            bill_order_bid=bill_order_bid,
            provider_attempt_id="cs_delayed_topup_1",
        )
        order.payment_provider = "stripe"
        order.channel = "checkout_session"
        dao.db.session.add(order)
        dao.db.session.commit()

    def notification(event_type: str, *, paid: bool, created_at: datetime) -> object:
        return PaymentNotificationResult(
            order_bid=bill_order_bid,
            status=event_type,
            provider_payload={
                "type": event_type,
                "created": _utc_epoch(created_at),
                "data": {
                    "object": {
                        "id": "cs_delayed_topup_1",
                        "payment_status": "paid" if paid else "unpaid",
                        "amount_total": 5000,
                        "currency": "cny",
                        "metadata": {
                            "bill_order_bid": bill_order_bid,
                            "creator_bid": "creator-1",
                            "product_bid": "bill-product-topup-small",
                        },
                    }
                },
            },
            charge_id=None,
        )

    completed_payload, completed_status = apply_billing_stripe_notification(
        app,
        notification(
            "checkout.session.completed",
            paid=False,
            created_at=now,
        ),
    )

    assert completed_status == 200
    assert completed_payload["status"] == "acknowledged"
    with app.app_context():
        order = BillingOrder.query.filter_by(bill_order_bid=bill_order_bid).one()
        assert order.status == BILLING_ORDER_STATUS_PENDING
        assert (
            CreditWalletBucket.query.filter_by(source_bid=bill_order_bid).count() == 0
        )

    succeeded_payload, succeeded_status = apply_billing_stripe_notification(
        app,
        notification(
            "checkout.session.async_payment_succeeded",
            paid=True,
            created_at=now + timedelta(seconds=1),
        ),
    )

    assert succeeded_status == 200
    assert succeeded_payload["status"] == "paid"
    with app.app_context():
        order = BillingOrder.query.filter_by(bill_order_bid=bill_order_bid).one()
        assert order.status == BILLING_ORDER_STATUS_PAID
        assert (
            CreditWalletBucket.query.filter_by(source_bid=bill_order_bid).count() == 1
        )


def test_sync_billing_order_enqueues_subscription_paid_feishu_once(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    cycle_start_at = datetime(2026, 7, 1, 0, 0, 0)
    cycle_end_at = datetime(2026, 8, 1, 0, 0, 0)
    enqueued: list[str] = []

    class FakeStripeProvider:
        def sync_reference(
            self, *, provider_reference: str, reference_type: str, app: object
        ) -> object:
            _ = app
            assert reference_type == "subscription"
            return PaymentNotificationResult(
                order_bid="",
                status="manual_sync",
                provider_payload={
                    "subscription": {
                        "id": provider_reference,
                        "customer": "cus_sync_feishu_1",
                        "status": "active",
                        "current_period_start": _utc_epoch(cycle_start_at),
                        "current_period_end": _utc_epoch(cycle_end_at),
                        "cancel_at_period_end": False,
                    }
                },
                charge_id=None,
            )

    monkeypatch.setattr(
        "flaskr.service.billing.order_sync.get_payment_provider",
        lambda _channel: FakeStripeProvider(),
    )

    def enqueue_subscription_purchase_sms(
        app: object,
        *,
        bill_order_bid: str,
    ) -> dict[str, str]:
        del app, bill_order_bid
        return {"status": "enqueued"}

    monkeypatch.setattr(
        "flaskr.service.billing.paid_side_effects._enqueue_subscription_purchase_sms",
        enqueue_subscription_purchase_sms,
    )
    monkeypatch.setattr(
        "flaskr.service.billing.paid_side_effects._enqueue_billing_paid_feishu",
        lambda _app, *, bill_order_bid: (
            enqueued.append(bill_order_bid) or {"status": "enqueued"}
        ),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_notify",
        _raise_if_send_notify_called,
    )

    with app.app_context():
        dao.db.session.add(
            UserConversion(
                user_id="creator-1",
                conversion_id="conversion-sync-feishu-1",
                conversion_source="ads",
                conversion_status=1,
            )
        )
        subscription = _create_subscription(
            subscription_bid="sub-sync-feishu-1",
            current_period_start_at=cycle_start_at - timedelta(days=30),
            current_period_end_at=cycle_start_at,
        )
        order = _create_renewal_order(
            bill_order_bid="billing-sync-feishu-1",
            subscription_bid=subscription.subscription_bid,
            cycle_start_at=cycle_start_at,
            cycle_end_at=cycle_end_at,
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    first_payload = sync_billing_order(
        app,
        "creator-1",
        "billing-sync-feishu-1",
        {},
    )
    second_payload = sync_billing_order(
        app,
        "creator-1",
        "billing-sync-feishu-1",
        {},
    )

    assert first_payload.status == "paid"
    assert second_payload.status == "paid"
    assert enqueued == ["billing-sync-feishu-1"]

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-sync-feishu-1"
        ).one()
        notification = order.metadata_json["notifications"]["billing_paid_feishu"]
        assert notification["status"] == "pending"
        assert notification["requested_at"].endswith("Z")


def test_native_topup_webhook_enqueues_billing_paid_feishu_once(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    enqueued: list[str] = []

    monkeypatch.setattr(
        "flaskr.service.billing.paid_side_effects._enqueue_billing_paid_feishu",
        lambda _app, *, bill_order_bid: (
            enqueued.append(bill_order_bid) or {"status": "enqueued"}
        ),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_notify",
        _raise_if_send_notify_called,
    )

    with app.app_context():
        dao.db.session.add(
            UserConversion(
                user_id="creator-1",
                conversion_id="conversion-topup-feishu-1",
                conversion_source="campaign",
                conversion_status=1,
            )
        )
        dao.db.session.add(
            _create_pending_topup_order(
                bill_order_bid="billing-topup-feishu-1",
                provider_attempt_id="alipay-billing-feishu-topup-1",
            )
        )
        dao.db.session.commit()

    notification = PaymentNotificationResult(
        order_bid="alipay-billing-feishu-topup-1",
        status="TRADE_SUCCESS",
        provider_payload={
            "out_trade_no": "alipay-billing-feishu-topup-1",
            "trade_no": "trade-billing-feishu-topup-1",
            "trade_status": "TRADE_SUCCESS",
            "total_amount": "50.00",
        },
        charge_id="trade-billing-feishu-topup-1",
    )
    first_payload, first_status = apply_billing_native_notification(
        app, "alipay", notification
    )
    second_payload, second_status = apply_billing_native_notification(
        app, "alipay", notification
    )

    assert first_status == 200
    assert second_status == 200
    assert first_payload["status"] == "paid"
    assert second_payload["status"] == "paid"
    assert enqueued == ["billing-topup-feishu-1"]

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-topup-feishu-1"
        ).one()
        notification = order.metadata_json["notifications"]["billing_paid_feishu"]
        assert notification["status"] == "pending"


def test_sync_billing_topup_enqueues_billing_paid_feishu_once(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    enqueued: list[str] = []

    class FakeAlipayProvider:
        def sync_reference(
            self, *, provider_reference: str, reference_type: str, app: object
        ) -> object:
            _ = app
            assert provider_reference == "alipay-billing-feishu-topup-sync-1"
            assert reference_type == "payment"
            return PaymentNotificationResult(
                order_bid=provider_reference,
                status="manual_sync",
                provider_payload={
                    "trade": {
                        "out_trade_no": provider_reference,
                        "trade_no": "trade-billing-topup-sync-feishu-1",
                        "trade_status": "TRADE_SUCCESS",
                        "total_amount": "50.00",
                    }
                },
                charge_id="trade-billing-topup-sync-feishu-1",
            )

    monkeypatch.setattr(
        "flaskr.service.billing.order_sync.get_payment_provider",
        lambda _channel: FakeAlipayProvider(),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.paid_side_effects._enqueue_billing_paid_feishu",
        lambda _app, *, bill_order_bid: (
            enqueued.append(bill_order_bid) or {"status": "enqueued"}
        ),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_notify",
        _raise_if_send_notify_called,
    )

    with app.app_context():
        dao.db.session.add(
            UserConversion(
                user_id="creator-1",
                conversion_id="conversion-topup-sync-feishu-1",
                conversion_source="sync-campaign",
                conversion_status=1,
            )
        )
        dao.db.session.add(
            _create_pending_topup_order(
                bill_order_bid="billing-topup-sync-feishu-1",
                provider_attempt_id="alipay-billing-feishu-topup-sync-1",
            )
        )
        dao.db.session.commit()

    first_payload = sync_billing_order(
        app,
        "creator-1",
        "billing-topup-sync-feishu-1",
        {},
    )
    second_payload = sync_billing_order(
        app,
        "creator-1",
        "billing-topup-sync-feishu-1",
        {},
    )

    assert first_payload.status == "paid"
    assert second_payload.status == "paid"
    assert enqueued == ["billing-topup-sync-feishu-1"]

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-topup-sync-feishu-1"
        ).one()
        notification = order.metadata_json["notifications"]["billing_paid_feishu"]
        assert notification["status"] == "pending"


def test_sync_native_order_syncs_manual_trial_subscription_provider(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    paid_at = datetime(2026, 7, 31, 4, 0, 53)

    class FakeWechatPayProvider:
        def sync_reference(
            self, *, provider_reference: str, reference_type: str, app: object
        ) -> object:
            _ = app
            assert provider_reference == "wechatpay-trial-upgrade-sync-1"
            assert reference_type == "payment"
            return PaymentNotificationResult(
                order_bid=provider_reference,
                status="manual_sync",
                provider_payload={
                    "trade": {
                        "out_trade_no": provider_reference,
                        "transaction_id": "wx-trial-upgrade-sync-1",
                        "trade_state": "SUCCESS",
                        "success_time": paid_at.replace(tzinfo=UTC).isoformat(),
                        "amount": {"total": 9900, "payer_total": 9900},
                    }
                },
                charge_id="wx-trial-upgrade-sync-1",
            )

    monkeypatch.setattr(
        "flaskr.service.billing.order_sync.get_payment_provider",
        lambda _channel: FakeWechatPayProvider(),
    )

    with app.app_context():
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-trial-upgrade-sync-1",
                creator_bid="creator-1",
                product_bid=BILLING_TRIAL_PRODUCT_BID,
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="manual",
                current_period_start_at=paid_at - timedelta(days=1),
                current_period_end_at=paid_at + timedelta(days=14),
            )
        )
        dao.db.session.add(
            make_billing_order(
                bill_order_bid="billing-trial-upgrade-sync-1",
                creator_bid="creator-1",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
                product_bid="bill-product-plan-monthly",
                subscription_bid="sub-trial-upgrade-sync-1",
                payable_amount=9900,
                payment_provider="wechatpay",
                channel="wx_pub_qr",
                provider_reference_id="wechatpay-trial-upgrade-sync-1",
                status=BILLING_ORDER_STATUS_PENDING,
                metadata_json={"checkout_type": "subscription"},
            )
        )
        dao.db.session.commit()

    payload = sync_billing_order(
        app,
        "creator-1",
        "billing-trial-upgrade-sync-1",
        {},
    )

    assert payload.status == "paid"
    with app.app_context():
        subscription = BillingSubscription.query.filter_by(
            subscription_bid="sub-trial-upgrade-sync-1"
        ).one()
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-trial-upgrade-sync-1"
        ).one()
        assert order.status == BILLING_ORDER_STATUS_PAID
        assert subscription.product_bid == "bill-product-plan-monthly"
        assert subscription.billing_provider == "wechatpay"
        assert subscription.metadata_json["provider"] == "wechatpay"
        assert subscription.metadata_json["latest_source"] == "sync"
        subscription.cancel_at_period_end = 1
        subscription.status = BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED
        dao.db.session.commit()

    duplicate_payload = sync_billing_order(
        app,
        "creator-1",
        "billing-trial-upgrade-sync-1",
        {},
    )

    assert duplicate_payload.status == "paid"
    with app.app_context():
        subscription = BillingSubscription.query.filter_by(
            subscription_bid="sub-trial-upgrade-sync-1"
        ).one()
        assert subscription.cancel_at_period_end == 1
        assert subscription.status == BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED


@pytest.mark.parametrize(
    ("provider", "trade", "expected_failure_code"),
    [
        (
            "alipay",
            {"trade_status": "TRADE_SUCCESS", "total_amount": "99.00"},
            "",
        ),
        (
            "alipay",
            {"trade_status": "TRADE_SUCCESS", "total_amount": "98.99"},
            "provider_amount_mismatch",
        ),
        (
            # A WeChat-funded coupon lowers payer_total, not the order total.
            "wechatpay",
            {"trade_state": "SUCCESS", "amount": {"total": 9900, "payer_total": 9800}},
            "",
        ),
        (
            "wechatpay",
            {"trade_state": "SUCCESS", "amount": {"total": 9800, "payer_total": 9800}},
            "provider_amount_mismatch",
        ),
        (
            "wechatpay",
            {"trade_state": "SUCCESS"},
            "provider_amount_missing",
        ),
    ],
)
def test_sync_native_order_completes_only_on_the_payable_amount(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    trade: dict[str, object],
    expected_failure_code: str,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    now = datetime(2026, 7, 31, 4, 0, 53)
    attempt_id = f"billing-native-sync-{provider}-attempt"

    class FakeNativeProvider:
        def sync_reference(
            self, *, provider_reference: str, reference_type: str, app: object
        ) -> object:
            _ = app
            assert provider_reference == attempt_id
            assert reference_type == "payment"
            return PaymentNotificationResult(
                order_bid=provider_reference,
                status="manual_sync",
                provider_payload={
                    "trade": {"out_trade_no": provider_reference, **trade}
                },
                charge_id="native-transaction-1",
            )

    monkeypatch.setattr(
        "flaskr.service.billing.order_sync.get_payment_provider",
        lambda _channel: FakeNativeProvider(),
    )

    with app.app_context():
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-native-sync-1",
                creator_bid="creator-1",
                product_bid=BILLING_TRIAL_PRODUCT_BID,
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="manual",
                current_period_start_at=now - timedelta(days=1),
                current_period_end_at=now + timedelta(days=14),
            )
        )
        dao.db.session.add(
            make_billing_order(
                bill_order_bid="billing-native-sync-1",
                creator_bid="creator-1",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
                product_bid="bill-product-plan-monthly",
                subscription_bid="sub-native-sync-1",
                payable_amount=9900,
                payment_provider=provider,
                channel=provider,
                provider_reference_id=attempt_id,
                status=BILLING_ORDER_STATUS_PENDING,
                metadata_json={"checkout_type": "subscription"},
            )
        )
        dao.db.session.commit()

    sync_billing_order(app, "creator-1", "billing-native-sync-1", {})

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-native-sync-1"
        ).one()
        subscription = BillingSubscription.query.filter_by(
            subscription_bid="sub-native-sync-1"
        ).one()
        if expected_failure_code:
            assert order.status == BILLING_ORDER_STATUS_FAILED
            assert order.failure_code == expected_failure_code
            assert subscription.product_bid == BILLING_TRIAL_PRODUCT_BID
        else:
            assert order.status == BILLING_ORDER_STATUS_PAID
            assert subscription.product_bid == "bill-product-plan-monthly"


def test_send_billing_paid_feishu_task_marks_sent(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    now = now_utc()
    paid_at = now - timedelta(days=1)
    captured: list[dict[str, object]] = []

    monkeypatch.setattr(
        "flaskr.service.billing.tasks._create_task_app",
        lambda: app,
    )
    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_notify",
        lambda _app, title, msgs: (
            captured.append({"title": title, "msgs": list(msgs)}) or {"ok": True}
        ),
    )

    with app.app_context():
        dao.db.session.add(
            UserConversion(
                user_id="creator-1",
                conversion_id="conversion-feishu-task-1",
                conversion_source="task-campaign",
                conversion_status=1,
            )
        )
        dao.db.session.add(
            _create_subscription(
                subscription_bid="sub-feishu-task-sent-1",
                current_period_start_at=paid_at,
                current_period_end_at=now + timedelta(days=30),
            )
        )
        dao.db.session.add(
            _create_subscription(
                subscription_bid="sub-feishu-task-free-1",
                creator_bid="creator-free-trial",
                product_bid=BILLING_TRIAL_PRODUCT_BID,
                current_period_start_at=paid_at,
                current_period_end_at=now + timedelta(days=30),
            )
        )
        dao.db.session.add(
            _create_paid_start_order(
                bill_order_bid="billing-feishu-task-sent-1",
                subscription_bid="sub-feishu-task-sent-1",
                paid_at=paid_at,
                metadata_json=_billing_paid_feishu_payload(),
            )
        )
        dao.db.session.commit()

    payload = send_billing_paid_feishu_task(bill_order_bid="billing-feishu-task-sent-1")

    assert payload["status"] == "sent"
    assert payload["task_name"] == BILLING_PAID_FEISHU_TASK_NAME
    assert len(captured) == 1
    assert captured[0]["title"] == "购买订阅套餐通知"
    assert "手机号：13800000000" in captured[0]["msgs"]
    assert "昵称：Creator" in captured[0]["msgs"]
    assert "套餐名称：轻量版" in captured[0]["msgs"]
    assert "实付金额：CNY 9.90" in captured[0]["msgs"]
    assert "订单来源：用户购买 (Stripe)" in captured[0]["msgs"]
    assert "渠道：task-campaign" in captured[0]["msgs"]
    assert "订阅开通-轻量版-CNY 9.90" in captured[0]["msgs"]
    assert "订阅用户数：1" in captured[0]["msgs"]
    assert not any(
        str(line).startswith(("总付费用户数：", "总注册用户数：", "总访客数："))
        for line in captured[0]["msgs"]
    )

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-feishu-task-sent-1"
        ).one()
        notification = order.metadata_json["notifications"]["billing_paid_feishu"]
        assert notification["status"] == "sent"
        assert notification["sent_at"].endswith("Z")


def test_send_billing_paid_feishu_task_raises_retryable_error_on_provider_failure(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app, creator_bid="creator-feishu-failure")
    paid_at = datetime(2026, 4, 20, 0, 0, 0)

    monkeypatch.setattr(
        "flaskr.service.billing.tasks._create_task_app",
        lambda: app,
    )
    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_notify",
        lambda _app, _title, _msgs: None,
    )

    with app.app_context():
        dao.db.session.add(
            _create_paid_start_order(
                bill_order_bid="billing-feishu-task-failure-1",
                subscription_bid="sub-feishu-task-failure-1",
                creator_bid="creator-feishu-failure",
                paid_at=paid_at,
                metadata_json=_billing_paid_feishu_payload(),
            )
        )
        dao.db.session.commit()

    with pytest.raises(BillingPaidFeishuRetryableError):
        send_billing_paid_feishu_task(bill_order_bid="billing-feishu-task-failure-1")

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-feishu-task-failure-1"
        ).one()
        notification = order.metadata_json["notifications"]["billing_paid_feishu"]
        assert notification["status"] == "failed_provider"
        assert notification["error_code"] == "provider_failed"


def test_send_billing_paid_feishu_task_retries_failed_provider_notification(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app, creator_bid="creator-feishu-retry")
    paid_at = datetime(2026, 4, 20, 0, 0, 0)
    captured: list[dict[str, object]] = []

    monkeypatch.setattr(
        "flaskr.service.billing.tasks._create_task_app",
        lambda: app,
    )
    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_notify",
        lambda _app, title, msgs: (
            captured.append({"title": title, "msgs": list(msgs)}) or {"ok": True}
        ),
    )

    with app.app_context():
        dao.db.session.add(
            _create_paid_start_order(
                bill_order_bid="billing-feishu-task-retry-1",
                subscription_bid="sub-feishu-task-retry-1",
                creator_bid="creator-feishu-retry",
                paid_at=paid_at,
                metadata_json=_billing_paid_feishu_payload(status="failed_provider"),
            )
        )
        dao.db.session.commit()

    payload = send_billing_paid_feishu_task(
        bill_order_bid="billing-feishu-task-retry-1"
    )

    assert payload["status"] == "sent"
    assert len(captured) == 1
    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-feishu-task-retry-1"
        ).one()
        notification = order.metadata_json["notifications"]["billing_paid_feishu"]
        assert notification["status"] == "sent"
        assert notification["sent_at"].endswith("Z")


def test_deliver_subscription_purchase_sms_marks_sent_and_stays_idempotent(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app)
    cycle_start_at = datetime(2026, 4, 20, 0, 0, 0)
    cycle_end_at = datetime(2026, 5, 20, 0, 0, 0)
    captured: list[dict[str, object]] = []

    def capture_sms(
        app: object,
        mobile: object,
        *,
        template_code: object,
        template_params: object,
        sign_name: object = None,
    ) -> SimpleNamespace:
        del app, sign_name
        captured.append(
            {
                "mobile": mobile,
                "template_code": template_code,
                "template_params": dict(template_params),
            }
        )
        return SimpleNamespace(ok=True)

    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_sms_ali",
        capture_sms,
    )

    with app.app_context():
        subscription = _create_subscription(
            subscription_bid="sub-task-sent-1",
            current_period_start_at=cycle_start_at,
            current_period_end_at=cycle_end_at,
        )
        order = _create_paid_start_order(
            bill_order_bid="billing-task-sent-1",
            subscription_bid=subscription.subscription_bid,
            paid_at=cycle_start_at,
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    first_payload = deliver_subscription_purchase_sms(
        app,
        bill_order_bid="billing-task-sent-1",
    )
    second_payload = deliver_subscription_purchase_sms(
        app,
        bill_order_bid="billing-task-sent-1",
    )

    assert first_payload["status"] == "sent"
    assert second_payload["status"] == "noop"
    assert len(captured) == 1
    assert captured[0]["template_code"] == "TPL-SUB-001"
    assert captured[0]["mobile"] == "13800000000"
    assert captured[0]["template_params"]["product"] == "轻量版"
    assert captured[0]["template_params"]["date"] == "2026-05-20 00:00:00"

    with app.app_context():
        order = BillingOrder.query.filter_by(bill_order_bid="billing-task-sent-1").one()
        notification = order.metadata_json["notifications"]["subscription_purchase_sms"]
        assert notification["status"] == "sent"
        assert notification["sent_at"].endswith("Z")


def test_deliver_subscription_purchase_sms_skips_when_creator_has_no_mobile(
    billing_subscription_sms_app: object,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app, creator_bid="creator-no-mobile", mobile=None)
    cycle_start_at = datetime(2026, 4, 20, 0, 0, 0)
    cycle_end_at = datetime(2026, 5, 20, 0, 0, 0)

    with app.app_context():
        subscription = _create_subscription(
            subscription_bid="sub-task-no-mobile-1",
            creator_bid="creator-no-mobile",
            current_period_start_at=cycle_start_at,
            current_period_end_at=cycle_end_at,
        )
        order = _create_paid_start_order(
            bill_order_bid="billing-task-no-mobile-1",
            subscription_bid=subscription.subscription_bid,
            creator_bid="creator-no-mobile",
            paid_at=cycle_start_at,
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    payload = deliver_subscription_purchase_sms(
        app,
        bill_order_bid="billing-task-no-mobile-1",
    )

    assert payload["status"] == "skipped_no_mobile"

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-task-no-mobile-1"
        ).one()
        notification = order.metadata_json["notifications"]["subscription_purchase_sms"]
        assert notification["status"] == "skipped_no_mobile"
        assert notification["error_code"] == "missing_mobile"


def test_deliver_subscription_purchase_sms_fails_when_date_is_missing(
    billing_subscription_sms_app: object,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app, creator_bid="creator-missing-date")
    cycle_start_at = datetime(2026, 4, 20, 0, 0, 0)

    with app.app_context():
        subscription = _create_subscription(
            subscription_bid="sub-task-missing-date-1",
            creator_bid="creator-missing-date",
            current_period_start_at=cycle_start_at,
            current_period_end_at=None,
        )
        order = _create_paid_start_order(
            bill_order_bid="billing-task-missing-date-1",
            subscription_bid=subscription.subscription_bid,
            creator_bid="creator-missing-date",
            paid_at=cycle_start_at,
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    payload = deliver_subscription_purchase_sms(
        app,
        bill_order_bid="billing-task-missing-date-1",
    )

    assert payload["status"] == "failed_missing_date"

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-task-missing-date-1"
        ).one()
        notification = order.metadata_json["notifications"]["subscription_purchase_sms"]
        assert notification["status"] == "failed_missing_date"
        assert notification["error_code"] == "missing_date"


def test_send_subscription_purchase_sms_task_raises_retryable_error_on_provider_failure(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    _seed_creator(app, creator_bid="creator-provider-failure")
    cycle_start_at = datetime(2026, 4, 20, 0, 0, 0)
    cycle_end_at = datetime(2026, 5, 20, 0, 0, 0)

    with app.app_context():
        subscription = _create_subscription(
            subscription_bid="sub-task-provider-failure-1",
            creator_bid="creator-provider-failure",
            current_period_start_at=cycle_start_at,
            current_period_end_at=cycle_end_at,
        )
        order = _create_paid_start_order(
            bill_order_bid="billing-task-provider-failure-1",
            subscription_bid=subscription.subscription_bid,
            creator_bid="creator-provider-failure",
            paid_at=cycle_start_at,
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    monkeypatch.setitem(
        sys.modules,
        "app",
        types.SimpleNamespace(create_app=lambda: app),
    )

    def fail_sms(
        app: object,
        mobile: object,
        *,
        template_code: object,
        template_params: object,
        sign_name: object = None,
    ) -> None:
        del app, mobile, template_code, template_params, sign_name

    monkeypatch.setattr(
        "flaskr.service.billing.notifications.send_sms_ali",
        fail_sms,
    )

    with pytest.raises(SubscriptionPurchaseSmsRetryableError):
        send_subscription_purchase_sms_task(
            bill_order_bid="billing-task-provider-failure-1"
        )

    with app.app_context():
        order = BillingOrder.query.filter_by(
            bill_order_bid="billing-task-provider-failure-1"
        ).one()
        notification = order.metadata_json["notifications"]["subscription_purchase_sms"]
        assert notification["status"] == "failed_provider"
        assert notification["error_code"] == "provider_failed"


def test_requeue_subscription_purchase_sms_enqueues_failed_provider_order(
    billing_subscription_sms_app: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = billing_subscription_sms_app
    cycle_start_at = datetime(2026, 4, 20, 0, 0, 0)
    cycle_end_at = datetime(2026, 5, 20, 0, 0, 0)
    captured_kwargs: list[dict[str, str]] = []

    class FakeTask:
        def apply_async(self, kwargs: object) -> None:
            captured_kwargs.append(dict(kwargs))

    fake_celery = SimpleNamespace(tasks={SUBSCRIPTION_SMS_TASK_NAME: FakeTask()})

    def get_celery_app(flask_app: object | None = None) -> object:
        del flask_app
        return fake_celery

    monkeypatch.setattr(
        "flaskr.common.celery_app.get_celery_app",
        get_celery_app,
    )

    with app.app_context():
        subscription = _create_subscription(
            subscription_bid="sub-task-requeue-1",
            current_period_start_at=cycle_start_at,
            current_period_end_at=cycle_end_at,
        )
        order = _create_paid_start_order(
            bill_order_bid="billing-task-requeue-1",
            subscription_bid=subscription.subscription_bid,
            paid_at=cycle_start_at,
            metadata_json=_notification_payload(status="failed_provider"),
        )
        dao.db.session.add(subscription)
        dao.db.session.add(order)
        dao.db.session.commit()

    payload = requeue_subscription_purchase_sms(
        app,
        bill_order_bid="billing-task-requeue-1",
    )

    assert payload["status"] == "enqueued"
    assert payload["notification_status"] == "failed_provider"
    assert captured_kwargs == [{"bill_order_bid": "billing-task-requeue-1"}]

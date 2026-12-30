"""Verify billing admission behavior."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import flaskr.service.billing.api as billing_api
import pytest
from flask import Flask
from flaskr import dao
from flaskr.service.billing.admission import admit_creator_usage
from flaskr.service.billing.consts import (
    BILLING_ENTITLEMENT_PRIORITY_CLASS_VIP,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
    CREDIT_BUCKET_CATEGORY_TOPUP,
    CREDIT_BUCKET_STATUS_ACTIVE,
    CREDIT_SOURCE_TYPE_MANUAL,
    CREDIT_SOURCE_TYPE_SUBSCRIPTION,
)
from flaskr.service.billing.models import (
    BillingEntitlement,
    BillingSubscription,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.billing.subscription_repairs import (
    repair_subscription_cycle_mismatches,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
)
from flaskr.service.shifu.models import PublishedShifu
from flaskr.util.datetime import now_utc

from tests.common.fixtures.bill_products import build_bill_products
from tests.common.fixtures.model_factories import make_billing_order

if TYPE_CHECKING:
    from collections.abc import Iterator


def test_preview_admission_checks_resolved_owner_before_wallet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = Flask(__name__)
    calls: list[tuple[str, object]] = []
    expected_admission = object()

    monkeypatch.setattr(
        billing_api,
        "resolve_shifu_creator_bid",
        lambda _app, shifu_bid: "owner-1" if shifu_bid == "shifu-1" else None,
    )
    monkeypatch.setattr(
        billing_api,
        "assert_creator_debug_allowed",
        lambda _app, creator_bid: calls.append(("debug", creator_bid)),
    )
    monkeypatch.setattr(
        billing_api,
        "admit_creator_usage",
        lambda _app, **kwargs: (
            calls.append(("wallet", kwargs)),
            expected_admission,
        )[1],
    )

    admission = billing_api.admit_creator_preview_usage(
        app,
        shifu_bid="shifu-1",
    )

    assert admission is expected_admission
    assert calls == [
        ("debug", "owner-1"),
        (
            "wallet",
            {
                "creator_bid": "owner-1",
                "shifu_bid": "shifu-1",
                "usage_scene": BILL_USAGE_SCENE_PREVIEW,
            },
        ),
    ]


def test_preview_admission_stops_when_owner_softlimit_disables_debug(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = Flask(__name__)
    wallet_admission_called = False

    monkeypatch.setattr(
        billing_api,
        "resolve_shifu_creator_bid",
        lambda _app, _shifu_bid: "owner-softlimit",
    )

    def reject_debug(_app: Flask, _creator_bid: str) -> None:
        from flaskr.service.common.models import raise_error

        raise_error("server.billing.debugDisabledBySoftLimit")

    def capture_wallet_admission(_app: Flask, **_kwargs: object) -> None:
        nonlocal wallet_admission_called
        wallet_admission_called = True

    monkeypatch.setattr(billing_api, "assert_creator_debug_allowed", reject_debug)
    monkeypatch.setattr(
        billing_api,
        "admit_creator_usage",
        capture_wallet_admission,
    )

    with pytest.raises(AppError) as exc_info:
        billing_api.admit_creator_preview_usage(
            app,
            shifu_bid="shifu-softlimit",
        )

    assert exc_info.value.code == ERROR_CODE["server.billing.debugDisabledBySoftLimit"]
    assert wallet_admission_called is False


@pytest.fixture
def billing_admission_app(monkeypatch: object) -> Iterator[Flask]:
    app = Flask(__name__)
    app.testing = True
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": "sqlite:///:memory:",
            "ai_shifu_admin": "sqlite:///:memory:",
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        REDIS_KEY_PREFIX="billing-admission-test",
        TZ="UTC",
    )
    monkeypatch.setattr(
        "flaskr.service.billing.admission.is_billing_enabled",
        lambda: True,
    )
    dao.db.init_app(app)
    with app.app_context():
        dao.db.create_all()
        dao.db.session.add_all(build_bill_products())
        dao.db.session.commit()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def _create_wallet(creator_bid: str, available_credits: str) -> CreditWallet:
    return CreditWallet(
        wallet_bid=f"wallet-{creator_bid}",
        creator_bid=creator_bid,
        available_credits=Decimal(available_credits),
        reserved_credits=Decimal(0),
        lifetime_granted_credits=Decimal(0),
        lifetime_consumed_credits=Decimal(0),
    )


def _create_bucket(
    creator_bid: str,
    *,
    category: int,
    available_credits: str,
    effective_from: object = None,
    effective_to: object = None,
    source_type: int = 0,
    source_bid: str | None = None,
) -> CreditWalletBucket:
    return CreditWalletBucket(
        wallet_bucket_bid=f"bucket-{creator_bid}-{category}",
        wallet_bid=f"wallet-{creator_bid}",
        creator_bid=creator_bid,
        bucket_category=category,
        source_type=source_type,
        source_bid=source_bid or f"source-{creator_bid}-{category}",
        priority=10,
        original_credits=Decimal(available_credits),
        available_credits=Decimal(available_credits),
        reserved_credits=Decimal(0),
        consumed_credits=Decimal(0),
        expired_credits=Decimal(0),
        effective_from=effective_from or dao.db.func.now(),
        effective_to=effective_to,
        status=CREDIT_BUCKET_STATUS_ACTIVE,
    )


def _create_active_subscription(
    creator_bid: str,
    *,
    status: int = BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    current_period_start_at: object = None,
    current_period_end_at: object = None,
) -> BillingSubscription:
    now = now_utc()
    return BillingSubscription(
        subscription_bid=f"subscription-{creator_bid}",
        creator_bid=creator_bid,
        status=status,
        current_period_start_at=current_period_start_at or now - timedelta(days=1),
        current_period_end_at=current_period_end_at or now + timedelta(days=29),
    )


def test_admit_creator_usage_allows_topup_credits_during_active_subscription(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-topup-1",
                created_user_bid="creator-topup-1",
            )
        )
        dao.db.session.add(_create_wallet("creator-topup-1", "25.0000000000"))
        dao.db.session.add(_create_active_subscription("creator-topup-1"))
        dao.db.session.add(
            _create_bucket(
                "creator-topup-1",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                available_credits="25.0000000000",
            )
        )
        dao.db.session.commit()

    payload = admit_creator_usage(
        billing_admission_app,
        shifu_bid="shifu-topup-1",
        usage_scene=BILL_USAGE_SCENE_PREVIEW,
    )

    assert payload["allowed"] is True
    assert payload["creator_bid"] == "creator-topup-1"
    assert payload["usage_scene"] == BILL_USAGE_SCENE_PREVIEW
    assert payload["wallet_available_credits"] == Decimal("25.0000000000")


def test_admit_creator_usage_rejects_topup_credits_without_active_subscription(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-topup-no-sub-1",
                created_user_bid="creator-topup-no-sub-1",
            )
        )
        dao.db.session.add(_create_wallet("creator-topup-no-sub-1", "25.0000000000"))
        dao.db.session.add(
            _create_bucket(
                "creator-topup-no-sub-1",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                available_credits="25.0000000000",
            )
        )
        dao.db.session.commit()

    with pytest.raises(AppError) as exc_info:
        admit_creator_usage(
            billing_admission_app,
            shifu_bid="shifu-topup-no-sub-1",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )

    assert exc_info.value.code == ERROR_CODE["server.billing.subscriptionInactive"]


def test_admit_creator_usage_allows_manual_grant_without_active_subscription(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-manual-no-sub-1",
                created_user_bid="creator-manual-no-sub-1",
            )
        )
        dao.db.session.add(_create_wallet("creator-manual-no-sub-1", "6.0000000000"))
        dao.db.session.add(
            _create_bucket(
                "creator-manual-no-sub-1",
                category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                available_credits="6.0000000000",
                source_type=CREDIT_SOURCE_TYPE_MANUAL,
            )
        )
        dao.db.session.commit()

    payload = admit_creator_usage(
        billing_admission_app,
        shifu_bid="shifu-manual-no-sub-1",
        usage_scene=BILL_USAGE_SCENE_PREVIEW,
    )

    assert payload["allowed"] is True
    assert payload["creator_bid"] == "creator-manual-no-sub-1"
    assert payload["wallet_available_credits"] == Decimal("6.0000000000")


def test_admit_creator_usage_prefers_manual_grant_balance_when_topup_exists_without_subscription(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-manual-topup-no-sub-1",
                created_user_bid="creator-manual-topup-no-sub-1",
            )
        )
        dao.db.session.add(
            _create_wallet("creator-manual-topup-no-sub-1", "10.0000000000")
        )
        dao.db.session.add(
            _create_bucket(
                "creator-manual-topup-no-sub-1",
                category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                available_credits="4.0000000000",
                source_type=CREDIT_SOURCE_TYPE_MANUAL,
            )
        )
        dao.db.session.add(
            _create_bucket(
                "creator-manual-topup-no-sub-1",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                available_credits="6.0000000000",
            )
        )
        dao.db.session.commit()

    payload = admit_creator_usage(
        billing_admission_app,
        shifu_bid="shifu-manual-topup-no-sub-1",
        usage_scene=BILL_USAGE_SCENE_PREVIEW,
    )

    assert payload["allowed"] is True
    assert payload["wallet_available_credits"] == Decimal("4.0000000000")


def test_admit_creator_usage_rejects_missing_credits(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-empty-1",
                created_user_bid="creator-empty-1",
            )
        )
        dao.db.session.commit()

    with pytest.raises(AppError) as exc_info:
        admit_creator_usage(
            billing_admission_app,
            shifu_bid="shifu-empty-1",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )

    assert (
        exc_info.value.code == ERROR_CODE["server.billing.creditInsufficient"] == 7101
    )


def test_admit_creator_usage_skips_credit_checks_when_billing_disabled(
    billing_admission_app: Flask,
    monkeypatch: object,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-disabled-1",
                created_user_bid="creator-disabled-1",
            )
        )
        dao.db.session.commit()

    monkeypatch.setattr(
        "flaskr.service.billing.admission.is_billing_enabled", lambda: False
    )

    payload = admit_creator_usage(
        billing_admission_app,
        shifu_bid="shifu-disabled-1",
        usage_scene=BILL_USAGE_SCENE_PREVIEW,
    )

    assert payload["allowed"] is True
    assert payload["creator_bid"] == "creator-disabled-1"
    assert payload["wallet_available_credits"] == Decimal(0)
    assert payload["priority_class"] == "standard"


def test_admit_creator_usage_rejects_inactive_subscription_only_balance(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-subscription-1",
                created_user_bid="creator-subscription-1",
            )
        )
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="subscription-1",
                creator_bid="creator-subscription-1",
                status=BILLING_SUBSCRIPTION_STATUS_CANCELED,
            )
        )
        dao.db.session.add(_create_wallet("creator-subscription-1", "50.0000000000"))
        dao.db.session.add(
            _create_bucket(
                "creator-subscription-1",
                category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                available_credits="50.0000000000",
            )
        )
        dao.db.session.commit()

    with pytest.raises(AppError) as exc_info:
        admit_creator_usage(
            billing_admission_app,
            shifu_bid="shifu-subscription-1",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )

    assert exc_info.value.code == ERROR_CODE["server.billing.subscriptionInactive"]


def test_admit_creator_usage_accepts_direct_creator_bid_for_debug(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(_create_wallet("creator-debug-1", "12.5000000000"))
        dao.db.session.add(_create_active_subscription("creator-debug-1"))
        dao.db.session.add(
            _create_bucket(
                "creator-debug-1",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                available_credits="12.5000000000",
            )
        )
        dao.db.session.commit()

    payload = admit_creator_usage(
        billing_admission_app,
        creator_bid="creator-debug-1",
        usage_scene=BILL_USAGE_SCENE_DEBUG,
    )

    assert payload["allowed"] is True
    assert payload["creator_bid"] == "creator-debug-1"
    assert payload["usage_scene"] == BILL_USAGE_SCENE_DEBUG


def test_admit_creator_usage_resolves_priority_class(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(_create_wallet("creator-priority-1", "12.5000000000"))
        dao.db.session.add(_create_active_subscription("creator-priority-1"))
        dao.db.session.add(
            _create_bucket(
                "creator-priority-1",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                available_credits="12.5000000000",
            )
        )
        dao.db.session.add(
            BillingEntitlement(
                entitlement_bid="entitlement-priority-1",
                creator_bid="creator-priority-1",
                source_type=CREDIT_SOURCE_TYPE_MANUAL,
                source_bid="manual-priority-1",
                priority_class=BILLING_ENTITLEMENT_PRIORITY_CLASS_VIP,
                effective_from=now_utc() - timedelta(minutes=5),
                effective_to=None,
            )
        )
        dao.db.session.commit()

    payload = admit_creator_usage(
        billing_admission_app,
        creator_bid="creator-priority-1",
        usage_scene=BILL_USAGE_SCENE_DEBUG,
    )

    assert payload["priority_class"] == "vip"


def test_admit_creator_usage_rejects_expired_topup_bucket_even_if_wallet_snapshot_positive(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-expired-topup-1",
                created_user_bid="creator-expired-topup-1",
            )
        )
        dao.db.session.add(_create_wallet("creator-expired-topup-1", "15.0000000000"))
        dao.db.session.add(
            _create_bucket(
                "creator-expired-topup-1",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                available_credits="15.0000000000",
                effective_from=now_utc() - timedelta(days=7),
                effective_to=now_utc() - timedelta(minutes=1),
            )
        )
        dao.db.session.commit()

    with pytest.raises(AppError) as exc_info:
        admit_creator_usage(
            billing_admission_app,
            shifu_bid="shifu-expired-topup-1",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )

    assert exc_info.value.code == ERROR_CODE["server.billing.creditInsufficient"]


def test_admit_creator_usage_rejects_future_bucket_before_effective_time(
    billing_admission_app: Flask,
) -> None:
    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-future-bucket-1",
                created_user_bid="creator-future-bucket-1",
            )
        )
        dao.db.session.add(_create_wallet("creator-future-bucket-1", "18.0000000000"))
        dao.db.session.add(
            _create_bucket(
                "creator-future-bucket-1",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                available_credits="18.0000000000",
                effective_from=now_utc() + timedelta(minutes=30),
                effective_to=None,
            )
        )
        dao.db.session.commit()

    with pytest.raises(AppError) as exc_info:
        admit_creator_usage(
            billing_admission_app,
            shifu_bid="shifu-future-bucket-1",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )

    assert exc_info.value.code == ERROR_CODE["server.billing.creditInsufficient"]


def test_repair_subscription_cycle_mismatches_restores_admission_for_current_bucket(
    billing_admission_app: Flask,
) -> None:
    reference_now = now_utc().replace(microsecond=0)
    paid_at = reference_now - timedelta(days=30)
    cycle_end_at = reference_now + timedelta(days=1)
    corrupted_start_at = reference_now + timedelta(hours=2)
    corrupted_end_at = corrupted_start_at + timedelta(days=1)

    with billing_admission_app.app_context():
        dao.db.session.add(
            PublishedShifu(
                shifu_bid="shifu-repair-cycle-1",
                created_user_bid="creator-repair-cycle-1",
            )
        )
        dao.db.session.add(_create_wallet("creator-repair-cycle-1", "5.0000000000"))
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="subscription-repair-cycle-1",
                creator_bid="creator-repair-cycle-1",
                product_bid="bill-product-plan-monthly",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="pingxx",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=corrupted_start_at,
                current_period_end_at=corrupted_end_at,
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
                created_at=paid_at,
                updated_at=corrupted_start_at,
            )
        )
        dao.db.session.add(
            make_billing_order(
                bill_order_bid="bill-order-repair-cycle-1",
                creator_bid="creator-repair-cycle-1",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_START,
                product_bid="bill-product-plan-monthly",
                subscription_bid="subscription-repair-cycle-1",
                payable_amount=990,
                paid_amount=990,
                payment_provider="pingxx",
                channel="alipay_qr",
                provider_reference_id="ch_repair_cycle_1",
                status=BILLING_ORDER_STATUS_PAID,
                paid_at=paid_at,
                metadata_json={},
            )
        )
        dao.db.session.add(
            _create_bucket(
                "creator-repair-cycle-1",
                category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                available_credits="5.0000000000",
                effective_from=paid_at,
                effective_to=cycle_end_at,
                source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                source_bid="bill-order-repair-cycle-1",
            )
        )
        dao.db.session.commit()

    with pytest.raises(AppError) as exc_info:
        admit_creator_usage(
            billing_admission_app,
            shifu_bid="shifu-repair-cycle-1",
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )

    assert exc_info.value.code == ERROR_CODE["server.billing.subscriptionInactive"]

    repair_payload = repair_subscription_cycle_mismatches(
        billing_admission_app,
        creator_bid="creator-repair-cycle-1",
    )

    assert repair_payload["status"] == "repaired"
    assert repair_payload["repaired_subscription_count"] == 1
    assert repair_payload["repaired_records"][0]["subscription_bid"] == (
        "subscription-repair-cycle-1"
    )
    assert repair_payload["repaired_records"][0]["current_period_start_at"] == paid_at
    assert (
        repair_payload["repaired_records"][0]["current_period_end_at"] == cycle_end_at
    )

    payload = admit_creator_usage(
        billing_admission_app,
        shifu_bid="shifu-repair-cycle-1",
        usage_scene=BILL_USAGE_SCENE_PREVIEW,
    )

    assert payload["allowed"] is True
    assert payload["creator_bid"] == "creator-repair-cycle-1"

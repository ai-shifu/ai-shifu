"""Verify admin billing HTTP route behavior."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from typing import TYPE_CHECKING, Never

import flaskr.service.billing.campaigns as billing_campaigns_module
import flaskr.service.billing.customization as billing_customization_module
import flaskr.service.billing.queries as billing_queries_module
import flaskr.service.billing.serializers as billing_serializers_module
import flaskr.service.billing.wallets as billing_wallets_module
import flaskr.service.common.contact_identifiers as contact_identifiers_module
import pytest
from flask import Flask, jsonify, request
from flaskr import dao
from flaskr.i18n import _translations, load_translations, set_language
from flaskr.service.billing.admin_ledger_adjustments import (
    adjust_admin_billing_ledger,
)
from flaskr.service.billing.campaigns import (
    build_admin_billing_campaign_detail,
    build_admin_billing_campaign_product_options,
    build_admin_billing_campaigns_page,
)
from flaskr.service.billing.consts import (
    BILLING_CAMPAIGN_BENEFIT_TYPE_BONUS,
    BILLING_CAMPAIGN_BENEFIT_TYPE_DISCOUNT,
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_TOPUP,
    BILLING_PRODUCT_TYPE_PLAN,
    BILLING_PROVIDER_PRICE_STATUS_ACTIVE,
    BILLING_PROVIDER_PRICE_STATUS_DRAFT,
    BILLING_PROVIDER_PRICE_STATUS_RETIRED,
    BILLING_RENEWAL_EVENT_STATUS_FAILED,
    BILLING_RENEWAL_EVENT_TYPE_RETRY,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    CREDIT_BUCKET_CATEGORY_FREE,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
    CREDIT_BUCKET_STATUS_ACTIVE,
    CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
    CREDIT_SOURCE_TYPE_GIFT,
    CREDIT_SOURCE_TYPE_MANUAL,
    CREDIT_SOURCE_TYPE_SUBSCRIPTION,
)
from flaskr.service.billing.dtos import (
    AdminBillingCampaignDetailDTO,
    AdminBillingCampaignProductOptionsDTO,
    AdminBillingCampaignsPageDTO,
    AdminBillingDailyLedgerSummaryPageDTO,
    AdminBillingDailyUsageMetricsPageDTO,
    AdminBillingFocusTeachersPageDTO,
    BillingEntitlementsPageDTO,
    BillingLedgerAdjustResultDTO,
    BillingSubscriptionsPageDTO,
)
from flaskr.service.billing.models import (
    BillingCampaign,
    BillingCampaignProduct,
    BillingEntitlement,
    BillingProduct,
    BillingProductProviderPrice,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.billing.provider_price_mappings import ProviderPriceMappingError
from flaskr.service.billing.read_models import (
    build_admin_bill_daily_ledger_summary_page,
    build_admin_bill_daily_usage_metrics_page,
    build_admin_bill_entitlements_page,
    build_admin_bill_subscriptions_page,
    build_admin_billing_focus_teachers_page,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.user.models import AuthCredential, UserInfo
from flaskr.service.user.repository import create_user_entity, upsert_credential

from tests.common.fixtures.bill_products import build_bill_products
from tests.common.fixtures.model_factories import make_billing_order
from tests.service.billing.module_patches import patch_admin_draft_clear
from tests.service.billing.route_loader import (
    load_billing_routes_module,
    load_register_billing_routes,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

billing_routes_module = load_billing_routes_module()
register_billing_routes = load_register_billing_routes()


def _resolve_existing_target(creator_bid: str = "", creator_mobile: str = "") -> str:
    del creator_mobile
    return creator_bid or "creator-1"


def _no_saas(required: object = None) -> None:
    del required


def _set_login_methods(monkeypatch: pytest.MonkeyPatch, methods: str) -> None:
    """Pin the login methods this deployment accepts.

    Billing admin flows infer whether a course owner is addressed by phone or by
    email from LOGIN_METHODS_ENABLED, so tests patch the lookup directly rather
    than fighting the config cache.
    """
    monkeypatch.setattr(
        contact_identifiers_module,
        "get_config",
        lambda key, default=None: (
            methods if key == "LOGIN_METHODS_ENABLED" else default
        ),
    )


def _freeze_billing_wall_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            current = cls(2026, 4, 6, 12, 0, 0)
            if tz is not None:
                return current.replace(tzinfo=tz)
            return current

    _frozen_now = _FixedDateTime(2026, 4, 6, 12, 0, 0)

    monkeypatch.setattr(billing_queries_module, "now_utc", lambda: _frozen_now)
    monkeypatch.setattr(billing_wallets_module, "datetime", _FixedDateTime)
    monkeypatch.setattr(billing_wallets_module, "now_utc", lambda: _frozen_now)
    monkeypatch.setattr(billing_campaigns_module, "now_utc", lambda: _frozen_now)
    monkeypatch.setattr(billing_serializers_module, "now_utc", lambda: _frozen_now)


@pytest.fixture
def admin_billing_client(monkeypatch: object) -> Iterator[dict[str, object]]:
    _freeze_billing_wall_clock(monkeypatch)

    app = Flask(__name__)
    app.testing = True
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": "sqlite:///:memory:",
            "ai_shifu_admin": "sqlite:///:memory:",
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        TZ="UTC",
    )

    dao.db.init_app(app)
    load_translations(app)

    @app.errorhandler(AppError)
    def _handle_app_exception(error: AppError) -> object:
        response = jsonify(
            {
                "code": error.code,
                "message": error.message,
                **(error.payload or {}),
            }
        )
        response.status_code = 200
        return response

    @app.before_request
    def _inject_request_user() -> None:
        request.user = SimpleNamespace(
            user_id=request.headers.get("X-User-Id", "admin-creator"),
            language="en-US",
            is_creator=request.headers.get("X-Creator", "1") == "1",
            is_operator=request.headers.get("X-Operator", "1") == "1",
        )
        set_language(request.user.language)

    monkeypatch.setattr(
        billing_routes_module,
        "is_billing_enabled",
        lambda: True,
    )
    patch_admin_draft_clear(monkeypatch, lambda *_args, **_kwargs: {"status": "noop"})

    register_billing_routes(app=app)

    with app.app_context():
        dao.db.create_all()
        dao.db.session.add_all(build_bill_products())
        dao.db.session.add_all(
            [
                CreditWallet(
                    wallet_bid="wallet-1",
                    creator_bid="creator-1",
                    available_credits=Decimal("110.0000000000"),
                    reserved_credits=Decimal(0),
                    lifetime_granted_credits=Decimal("110.0000000000"),
                    lifetime_consumed_credits=Decimal(0),
                ),
                CreditWallet(
                    wallet_bid="wallet-2",
                    creator_bid="creator-2",
                    available_credits=Decimal("5.0000000000"),
                    reserved_credits=Decimal(0),
                    lifetime_granted_credits=Decimal("5.0000000000"),
                    lifetime_consumed_credits=Decimal(0),
                ),
            ]
        )
        dao.db.session.add_all(
            [
                create_user_entity(
                    user_bid="creator-1",
                    identify="13800138001",
                    nickname="Teacher One",
                    state=1102,
                ),
                create_user_entity(
                    user_bid="creator-2",
                    identify="13800138002",
                    nickname="Teacher Two",
                    state=1102,
                ),
            ]
        )
        upsert_credential(
            app,
            user_bid="creator-1",
            provider_name="phone",
            subject_id="13800138001",
            subject_format="phone",
            identifier="13800138001",
            metadata={},
            verified=True,
        )
        upsert_credential(
            app,
            user_bid="creator-2",
            provider_name="phone",
            subject_id="13800138002",
            subject_format="phone",
            identifier="13800138002",
            metadata={},
            verified=True,
        )
        dao.db.session.add_all(
            [
                BillingSubscription(
                    subscription_bid="sub-active",
                    creator_bid="creator-1",
                    product_bid="bill-product-plan-monthly",
                    status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                    billing_provider="stripe",
                    provider_subscription_id="sub_provider_active",
                    provider_customer_id="cus_active",
                    current_period_start_at=datetime(2026, 4, 1, 0, 0, 0),
                    current_period_end_at=datetime(2026, 5, 1, 0, 0, 0),
                    cancel_at_period_end=0,
                    last_renewed_at=datetime(2026, 4, 1, 0, 0, 0),
                ),
                BillingSubscription(
                    subscription_bid="sub-past-due",
                    creator_bid="creator-2",
                    product_bid="bill-product-plan-yearly",
                    status=BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
                    billing_provider="stripe",
                    provider_subscription_id="sub_provider_past_due",
                    provider_customer_id="cus_past_due",
                    current_period_start_at=datetime(2026, 3, 1, 0, 0, 0),
                    current_period_end_at=datetime(2026, 4, 1, 0, 0, 0),
                    grace_period_end_at=datetime(2026, 4, 8, 0, 0, 0),
                    cancel_at_period_end=0,
                    last_renewed_at=datetime(2026, 3, 1, 0, 0, 0),
                    last_failed_at=datetime(2026, 4, 2, 12, 0, 0),
                ),
            ]
        )
        dao.db.session.add(
            BillingRenewalEvent(
                renewal_event_bid="renewal-failed",
                subscription_bid="sub-past-due",
                creator_bid="creator-2",
                event_type=BILLING_RENEWAL_EVENT_TYPE_RETRY,
                scheduled_at=datetime(2026, 4, 3, 8, 0, 0),
                status=BILLING_RENEWAL_EVENT_STATUS_FAILED,
                attempt_count=2,
                last_error="card_declined",
                payload_json={"bill_order_bid": "order-failed"},
                processed_at=datetime(2026, 4, 3, 8, 5, 0),
            )
        )
        dao.db.session.add_all(
            [
                make_billing_order(
                    bill_order_bid="order-paid",
                    creator_bid="creator-1",
                    order_type=BILLING_ORDER_TYPE_TOPUP,
                    product_bid="bill-product-topup-small",
                    payable_amount=19900,
                    paid_amount=19900,
                    payment_provider="pingxx",
                    channel="alipay_qr",
                    provider_reference_id="charge_paid",
                    status=BILLING_ORDER_STATUS_PAID,
                    paid_at=datetime(2026, 4, 4, 9, 0, 0),
                    created_at=datetime(2026, 4, 4, 8, 0, 0),
                ),
                make_billing_order(
                    bill_order_bid="order-failed",
                    creator_bid="creator-2",
                    order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                    product_bid="bill-product-plan-yearly",
                    subscription_bid="sub-past-due",
                    payable_amount=99900,
                    payment_provider="stripe",
                    channel="checkout_session",
                    provider_reference_id="cs_failed",
                    status=BILLING_ORDER_STATUS_FAILED,
                    failure_code="card_declined",
                    failure_message="Card was declined",
                    failed_at=datetime(2026, 4, 3, 8, 0, 0),
                    created_at=datetime(2026, 4, 3, 7, 55, 0),
                ),
            ]
        )
        dao.db.session.add_all(
            [
                CreditWalletBucket(
                    wallet_bucket_bid="bucket-free",
                    wallet_bid="wallet-1",
                    creator_bid="creator-1",
                    bucket_category=CREDIT_BUCKET_CATEGORY_FREE,
                    source_type=CREDIT_SOURCE_TYPE_GIFT,
                    source_bid="gift-1",
                    priority=10,
                    original_credits=Decimal("10.0000000000"),
                    available_credits=Decimal("10.0000000000"),
                    reserved_credits=Decimal(0),
                    consumed_credits=Decimal(0),
                    expired_credits=Decimal(0),
                    effective_from=datetime(2026, 4, 1, 0, 0, 0),
                    effective_to=None,
                    status=CREDIT_BUCKET_STATUS_ACTIVE,
                ),
                CreditWalletBucket(
                    wallet_bucket_bid="bucket-subscription",
                    wallet_bid="wallet-1",
                    creator_bid="creator-1",
                    bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                    source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                    source_bid="sub-active",
                    priority=20,
                    original_credits=Decimal("100.0000000000"),
                    available_credits=Decimal("100.0000000000"),
                    reserved_credits=Decimal(0),
                    consumed_credits=Decimal(0),
                    expired_credits=Decimal(0),
                    effective_from=datetime(2026, 4, 1, 0, 0, 0),
                    effective_to=datetime(2026, 5, 1, 0, 0, 0),
                    status=CREDIT_BUCKET_STATUS_ACTIVE,
                ),
            ]
        )
        dao.db.session.commit()

        with app.test_client() as client:
            yield {"app": app, "client": client}

        dao.db.session.remove()
        dao.db.drop_all()


class TestAdminBillingRoutes:
    """Verify admin billing routes behavior."""

    def test_admin_bill_subscriptions_returns_wallet_and_renewal_context(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/subscriptions?page_index=1&page_size=10"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["total"] == 2
        first_item = payload["data"]["items"][0]
        assert first_item["subscription_bid"] == "sub-past-due"
        assert first_item["creator_bid"] == "creator-2"
        assert first_item["status"] == "past_due"
        assert first_item["wallet"]["available_credits"] == 5
        assert first_item["has_attention"] is True
        assert first_item["latest_renewal_event"]["event_type"] == "retry"
        assert first_item["latest_renewal_event"]["status"] == "failed"
        assert first_item["latest_renewal_event"]["last_error"] == "card_declined"

    def test_admin_bill_subscriptions_support_attention_only_filter(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/subscriptions?page_index=1&page_size=1&attention_only=true"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["total"] == 1
        assert payload["data"]["page_count"] == 1
        assert len(payload["data"]["items"]) == 1
        assert payload["data"]["items"][0]["subscription_bid"] == "sub-past-due"
        assert payload["data"]["items"][0]["has_attention"] is True

    def test_admin_bill_subscriptions_support_creator_keyword_filter(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/subscriptions?page_index=1&page_size=10&creator_keyword=13800138002"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["total"] == 1
        assert payload["data"]["items"][0]["creator_bid"] == "creator-2"

    def test_admin_bill_subscriptions_creator_keyword_requires_exact_match(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/subscriptions?page_index=1&page_size=10&creator_keyword=1380013800"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["total"] == 0
        assert payload["data"]["items"] == []

    def test_admin_billing_ledger_adjust_positive_creates_manual_subscription_bucket(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]
        app = admin_billing_client["app"]

        response = client.post(
            "/api/admin/billing/ledger/adjust",
            json={
                "creator_bid": "creator-1",
                "amount": "12.50",
                "note": "manual bonus",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["status"] == "adjusted"
        assert payload["data"]["amount"] == 12.5
        assert payload["data"]["wallet"]["available_credits"] == 122.5

        with app.app_context():
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            bucket = (
                CreditWalletBucket.query.filter_by(
                    creator_bid="creator-1",
                    source_type=CREDIT_SOURCE_TYPE_MANUAL,
                )
                .order_by(CreditWalletBucket.id.desc())
                .one()
            )
            ledger_entry = (
                CreditLedgerEntry.query.filter_by(
                    creator_bid="creator-1",
                    source_type=CREDIT_SOURCE_TYPE_MANUAL,
                )
                .order_by(CreditLedgerEntry.id.desc())
                .one()
            )

            assert wallet.available_credits == Decimal("122.5000000000")
            assert bucket.bucket_category == CREDIT_BUCKET_CATEGORY_SUBSCRIPTION
            assert bucket.available_credits == Decimal("12.50")
            assert ledger_entry.entry_type == CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT
            assert ledger_entry.amount == Decimal("12.50")
            assert ledger_entry.metadata_json["note"] == "manual bonus"

    def test_admin_billing_ledger_adjust_negative_uses_bucket_consumption_order(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]
        app = admin_billing_client["app"]

        response = client.post(
            "/api/admin/billing/ledger/adjust",
            json={
                "creator_bid": "creator-1",
                "amount": "-12.50",
                "note": "manual debit",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["status"] == "adjusted"
        assert payload["data"]["amount"] == -12.5
        assert payload["data"]["wallet"]["available_credits"] == 97.5

        with app.app_context():
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            free_bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-free"
            ).one()
            subscription_bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-subscription"
            ).one()
            entries = (
                CreditLedgerEntry.query.filter_by(
                    creator_bid="creator-1",
                    source_type=CREDIT_SOURCE_TYPE_MANUAL,
                )
                .order_by(CreditLedgerEntry.id.asc())
                .all()
            )

            assert wallet.available_credits == Decimal("97.5000000000")
            assert free_bucket.status == CREDIT_BUCKET_STATUS_ACTIVE
            assert free_bucket.available_credits == Decimal("10.0000000000")
            assert subscription_bucket.available_credits == Decimal("87.5000000000")
            assert [entry.wallet_bucket_bid for entry in entries] == [
                "bucket-subscription",
            ]
            assert [entry.amount for entry in entries] == [
                Decimal("-12.50"),
            ]

    def test_admin_billing_ledger_adjust_supports_creator_mobile(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]
        app = admin_billing_client["app"]

        response = client.post(
            "/api/admin/billing/ledger/adjust",
            json={
                "creator_mobile": "13800138001",
                "amount": "6.00",
                "note": "mobile adjustment",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["status"] == "adjusted"
        assert payload["data"]["creator_bid"] == "creator-1"
        assert payload["data"]["wallet"]["available_credits"] == 116

        with app.app_context():
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            assert wallet.available_credits == Decimal("116.00")

    def test_admin_billing_ledger_adjust_rejects_more_than_two_decimals(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]

        response = client.post(
            "/api/admin/billing/ledger/adjust",
            json={
                "creator_bid": "creator-1",
                "amount": "12.345",
                "note": "invalid precision",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 2001
        assert payload["message"]

    @pytest.mark.parametrize(
        ("precision", "amount"), [(0, "0.25"), (1, "1.25"), (3, "0.001")]
    )
    def test_adjustment_respects_both_billing_precision_and_two_place_limit(
        self,
        admin_billing_client: object,
        monkeypatch: pytest.MonkeyPatch,
        precision: int,
        amount: str,
    ) -> None:
        monkeypatch.setattr(
            "flaskr.service.billing.primitives.get_billing_credit_precision",
            lambda: precision,
        )
        client = admin_billing_client["client"]
        app = admin_billing_client["app"]
        with app.app_context():
            count = CreditLedgerEntry.query.count()
        response = client.post(
            "/api/admin/billing/ledger/adjust",
            json={"creator_bid": "creator-1", "amount": amount},
        )
        assert response.get_json()["code"] == 2001
        with app.app_context():
            assert CreditWallet.query.filter_by(
                creator_bid="creator-1"
            ).one().available_credits == Decimal(110)
            assert CreditLedgerEntry.query.count() == count

    @pytest.mark.parametrize(
        "amount",
        [
            "Infinity",
            "-Infinity",
            "inf",
            "NaN",
            "1E+1000000",
            "10000000000",
            "-10000000000",
        ],
    )
    def test_admin_billing_ledger_adjust_rejects_non_finite_or_oversized_amount(
        self, admin_billing_client: object, amount: str
    ) -> None:
        client = admin_billing_client["client"]
        app = admin_billing_client["app"]

        response = client.post(
            "/api/admin/billing/ledger/adjust",
            json={
                "creator_bid": "creator-1",
                "amount": amount,
                "note": "non-finite amount",
            },
        )
        payload = response.get_json(force=True)

        assert response.status_code == 200
        assert payload["code"] == 2001
        assert payload["message"]
        with app.app_context():
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            assert wallet.available_credits == Decimal("110.0000000000")

    @pytest.mark.parametrize("amount", ["10.555", "0.001", "10000000000", "Infinity"])
    def test_admin_billing_campaign_rejects_bonus_with_invalid_amount(
        self, admin_billing_client: object, amount: str
    ) -> None:
        client = admin_billing_client["client"]

        response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Invalid bonus",
                "product_type": "plan",
                "benefit_type": "bonus",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "bonus_credit_amount": amount,
                    }
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-20 23:59:00",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 2001
        list_payload = client.get(
            "/api/admin/billing/campaigns?page_index=1&page_size=10"
        ).get_json(force=True)
        assert list_payload["data"]["total"] == 0

    def test_admin_billing_campaign_keeps_a_two_decimal_bonus_as_entered(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]

        response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Fractional bonus",
                "product_type": "plan",
                "benefit_type": "bonus",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "bonus_credit_amount": 88.5,
                    }
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-20 23:59:00",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["campaign"]["bonus_credit_amount"] == 88.5

    def test_campaign_edit_amount_preserves_digits_lost_in_numeric_response(
        self, admin_billing_client: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "flaskr.service.billing.primitives.get_billing_credit_precision", lambda: 10
        )
        # Exercise a DECIMAL value directly. SQLite would round it on insert.
        exact = "1234567890.1234567891"
        binding = BillingCampaignProduct(bonus_credit_amount=Decimal(exact))
        with admin_billing_client["app"].app_context():
            product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly"
            ).one()
            payload = (
                billing_serializers_module.serialize_admin_campaign_product_option(
                    product, binding=binding
                ).__json__()
            )
        assert payload["campaign_bonus_credit_amount"] == float(exact)
        assert payload["campaign_bonus_credit_amount_text"] == exact

    def test_admin_billing_campaign_routes_support_options_crud_and_status(
        self,
        admin_billing_client: object,
    ) -> None:
        client = admin_billing_client["client"]

        options_response = client.get("/api/admin/billing/products/options")
        options_payload = options_response.get_json(force=True)

        assert options_payload["code"] == 0
        assert options_payload["data"]["plans"]
        assert options_payload["data"]["topups"]

        create_response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Monthly bonus",
                "note": "ops test",
                "product_type": "plan",
                "benefit_type": "bonus",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "bonus_credit_amount": "18",
                    }
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-20 23:59:00",
            },
        )
        create_payload = create_response.get_json(force=True)

        assert create_payload["code"] == 0
        created_campaign_bid = create_payload["data"]["campaign"]["campaign_bid"]
        assert created_campaign_bid
        assert create_payload["data"]["campaign"]["benefit_type"] == "bonus"
        assert create_payload["data"]["campaign"]["bonus_credit_amount"] == 18
        assert create_payload["data"]["products"][0]["product_bid"] == (
            "bill-product-plan-monthly"
        )
        assert (
            create_payload["data"]["products"][0]["campaign_bonus_credit_amount"] == 18
        )

        list_response = client.get(
            "/api/admin/billing/campaigns?page_index=1&page_size=10"
            "&keyword=Monthly&product_type=plan&benefit_type=bonus&status=upcoming"
        )
        list_payload = list_response.get_json(force=True)

        assert list_payload["code"] == 0
        assert list_payload["data"]["total"] == 1
        assert list_payload["data"]["items"][0]["campaign_bid"] == created_campaign_bid

        detail_response = client.get(
            f"/api/admin/billing/campaigns/{created_campaign_bid}"
        )
        detail_payload = detail_response.get_json(force=True)

        assert detail_payload["code"] == 0
        assert detail_payload["data"]["campaign"]["name"] == "Monthly bonus"
        assert detail_payload["data"]["products"][0]["product_type"] == "plan"
        assert (
            detail_payload["data"]["products"][0]["campaign_bonus_credit_amount_text"]
            == "18"
        )

        update_response = client.post(
            f"/api/admin/billing/campaigns/{created_campaign_bid}",
            json={
                "name": "Monthly bonus updated",
                "note": "ops test updated",
                "product_type": "plan",
                "benefit_type": "discount",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "discount_type": "percent",
                        "discount_percent": "15",
                    }
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-22 23:59:00",
            },
        )
        update_payload = update_response.get_json(force=True)

        assert update_payload["code"] == 0
        assert update_payload["data"]["campaign"]["name"] == "Monthly bonus updated"
        assert update_payload["data"]["campaign"]["benefit_type"] == "discount"
        assert update_payload["data"]["campaign"]["discount_type"] == "percent"
        assert update_payload["data"]["campaign"]["discount_percent"] == 15
        assert (
            update_payload["data"]["products"][0]["campaign_discount_type"] == "percent"
        )

        status_response = client.post(
            f"/api/admin/billing/campaigns/{created_campaign_bid}/status",
            json={"enabled": False},
        )
        status_payload = status_response.get_json(force=True)

        assert status_payload["code"] == 0
        assert status_payload["data"]["campaign"]["enabled"] is False
        assert status_payload["data"]["campaign"]["computed_status"] == "inactive"

    def test_admin_billing_campaign_create_returns_overlap_product_names(
        self,
        admin_billing_client: object,
    ) -> None:
        client = admin_billing_client["client"]

        first_response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Monthly overlap 1",
                "note": "ops test",
                "product_type": "plan",
                "benefit_type": "bonus",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "bonus_credit_amount": "18",
                    }
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-20 23:59:00",
            },
        )
        first_payload = first_response.get_json(force=True)
        assert first_payload["code"] == 0

        overlap_response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Monthly overlap 2",
                "note": "ops test",
                "product_type": "plan",
                "benefit_type": "discount",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "discount_type": "percent",
                        "discount_percent": "15",
                    }
                ],
                "start_at": "2026-04-15 00:00:00",
                "end_at": "2026-04-25 23:59:00",
            },
        )
        overlap_payload = overlap_response.get_json(force=True)

        assert (
            overlap_payload["code"]
            == ERROR_CODE["server.billing.campaignOverlapActive"]
        )
        assert "Lite" in overlap_payload["message"]

    def test_admin_billing_campaign_create_ignores_ended_overlap(
        self,
        admin_billing_client: object,
    ) -> None:
        client = admin_billing_client["client"]

        ended_response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Monthly ended overlap",
                "note": "ops test",
                "product_type": "plan",
                "benefit_type": "bonus",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "bonus_credit_amount": "18",
                    }
                ],
                "start_at": "2026-04-01 00:00:00",
                "end_at": "2026-04-05 23:59:00",
            },
        )
        ended_payload = ended_response.get_json(force=True)
        assert ended_payload["code"] == 0
        assert ended_payload["data"]["campaign"]["computed_status"] == "ended"

        active_response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Monthly active after ended",
                "note": "ops test",
                "product_type": "plan",
                "benefit_type": "discount",
                "products": [
                    {
                        "product_bid": "bill-product-plan-monthly",
                        "discount_type": "fixed",
                        "campaign_price_amount": "500",
                    }
                ],
                "start_at": "2026-04-04 00:00:00",
                "end_at": "2026-04-10 23:59:00",
            },
        )
        active_payload = active_response.get_json(force=True)

        assert active_payload["code"] == 0
        assert active_payload["data"]["campaign"]["computed_status"] == "active"

    def test_admin_billing_campaign_routes_require_operator(
        self,
        admin_billing_client: object,
    ) -> None:
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/campaigns",
            headers={"X-Operator": "0"},
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 401
        assert payload["message"] == _translations["en-US"]["server.shifu.noPermission"]

    def test_admin_billing_campaign_rejects_zero_campaign_price(
        self,
        admin_billing_client: object,
    ) -> None:
        client = admin_billing_client["client"]

        response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Zero price discount",
                "note": "ops test",
                "product_type": "topup",
                "benefit_type": "discount",
                "products": [
                    {
                        "product_bid": "bill-product-topup-small",
                        "discount_type": "fixed",
                        "campaign_price_amount": 0,
                    }
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-20 23:59:00",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == ERROR_CODE["server.common.paramsError"]
        assert "campaign_price_amount" in payload["message"]

    def test_admin_billing_campaign_update_locks_product_rules_after_hit(
        self,
        admin_billing_client: object,
    ) -> None:
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]
        assert isinstance(app, Flask)

        create_response = client.post(
            "/api/admin/billing/campaigns",
            json={
                "name": "Hit locked discount",
                "note": "ops test",
                "product_type": "topup",
                "benefit_type": "discount",
                "products": [
                    {
                        "product_bid": "bill-product-topup-small",
                        "discount_type": "fixed",
                        "campaign_price_amount": "4000",
                    },
                    {
                        "product_bid": "bill-product-topup-medium",
                        "discount_type": "fixed",
                        "campaign_price_amount": "8000",
                    },
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-20 23:59:00",
            },
        )
        create_payload = create_response.get_json(force=True)
        assert create_payload["code"] == 0
        created_campaign_bid = create_payload["data"]["campaign"]["campaign_bid"]

        with app.app_context():
            dao.db.session.add(
                make_billing_order(
                    bill_order_bid="order-campaign-hit",
                    creator_bid="creator-1",
                    order_type=BILLING_ORDER_TYPE_TOPUP,
                    product_bid="bill-product-topup-small",
                    payable_amount=4000,
                    paid_amount=4000,
                    payment_provider="pingxx",
                    channel="alipay_qr",
                    provider_reference_id="charge_campaign_hit",
                    status=BILLING_ORDER_STATUS_PAID,
                    campaign_bid=created_campaign_bid,
                    campaign_benefit_type=BILLING_CAMPAIGN_BENEFIT_TYPE_DISCOUNT,
                    created_at=datetime(2026, 4, 11, 8, 0, 0),
                )
            )
            dao.db.session.commit()

        update_response = client.post(
            f"/api/admin/billing/campaigns/{created_campaign_bid}",
            json={
                "name": "Hit locked discount",
                "note": "rule drift attempt",
                "product_type": "topup",
                "benefit_type": "discount",
                "products": [
                    {
                        "product_bid": "bill-product-topup-small",
                        "discount_type": "fixed",
                        "campaign_price_amount": "4000",
                    },
                    {
                        "product_bid": "bill-product-topup-medium",
                        "discount_type": "fixed",
                        "campaign_price_amount": "7000",
                    },
                ],
                "start_at": "2026-04-10 00:00:00",
                "end_at": "2026-04-20 23:59:00",
            },
        )
        update_payload = update_response.get_json(force=True)

        assert update_payload["code"] == 7117
        assert (
            update_payload["message"]
            == _translations["en-US"]["server.billing.campaignLockedAfterHit"]
        )

    def test_admin_billing_routes_require_operator(
        self, admin_billing_client: object
    ) -> None:
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/subscriptions",
            headers={"X-Operator": "0"},
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 401
        assert payload["message"] == _translations["en-US"]["server.shifu.noPermission"]

    def test_admin_billing_entitlement_grant_accepts_creator_mobile(
        self,
        admin_billing_client: object,
    ) -> None:
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]

        response = client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "13800138000",
                "branding_enabled": True,
                "custom_domain_enabled": True,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": True,
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["branding_enabled"] is True
        assert payload["data"]["custom_domain_enabled"] is True
        assert payload["data"]["custom_payment_enabled"] is True

        with app.app_context():
            entity = (
                UserInfo.query.filter(UserInfo.user_identify == "13800138000")
                .order_by(UserInfo.id.asc())
                .first()
            )
            assert entity is not None
            assert entity.is_creator == 1
            assert entity.state == 1102
            # The console chains branding/domain calls right after the first
            # grant, so the response must expose the resolved creator_bid.
            assert payload["data"]["creator_bid"] == entity.user_bid

    def test_admin_billing_entitlement_grant_accepts_creator_email_on_email_login(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        """Overseas deployments identify a course owner by email, not by phone."""
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]
        _set_login_methods(monkeypatch, "google")

        response = client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "  Teacher@Example.COM ",
                "branding_enabled": True,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": True,
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["branding_enabled"] is True
        assert payload["data"]["custom_payment_enabled"] is True

        with app.app_context():
            entity = (
                UserInfo.query.filter(UserInfo.user_identify == "teacher@example.com")
                .order_by(UserInfo.id.asc())
                .first()
            )
            assert entity is not None
            assert entity.is_creator == 1
            assert entity.state == 1102
            assert payload["data"]["creator_bid"] == entity.user_bid

            credential = AuthCredential.query.filter(
                AuthCredential.user_bid == entity.user_bid,
                AuthCredential.deleted == 0,
            ).one()
            assert credential.provider_name == "email"
            assert credential.subject_format == "email"
            assert credential.identifier == "teacher@example.com"

    def test_admin_billing_entitlement_grant_reuses_existing_email_account(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]
        _set_login_methods(monkeypatch, "google")

        first = client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "teacher@example.com",
                "branding_enabled": True,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
            },
        ).get_json(force=True)
        # A different casing must resolve to the same account, not a new one.
        second = client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "TEACHER@example.com",
                "branding_enabled": True,
                "custom_domain_enabled": True,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
            },
        ).get_json(force=True)

        assert first["code"] == 0
        assert second["code"] == 0
        assert second["data"]["creator_bid"] == first["data"]["creator_bid"]
        assert second["data"]["custom_domain_enabled"] is True

    def test_admin_billing_entitlement_grant_rejects_email_on_phone_login(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        """China stays phone-only: an email must not silently create an account."""
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]
        _set_login_methods(monkeypatch, "phone")

        response = client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "teacher@example.com",
                "branding_enabled": True,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] != 0
        with app.app_context():
            assert (
                UserInfo.query.filter(
                    UserInfo.user_identify == "teacher@example.com"
                ).count()
                == 0
            )

    def test_admin_billing_entitlement_grant_rejects_invalid_email(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]
        _set_login_methods(monkeypatch, "google")

        response = client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "not-an-email",
                "branding_enabled": True,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
            },
        )

        assert response.get_json(force=True)["code"] != 0

    def test_admin_billing_entitlements_can_filter_independent_configs(
        self,
        admin_billing_client: object,
    ) -> None:
        client = admin_billing_client["client"]

        client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "13800138000",
                "branding_enabled": True,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
            },
        )
        client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "13800138001",
                "branding_enabled": False,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
            },
        )

        response = client.get(
            "/api/admin/billing/entitlements?page_index=1&page_size=10&independent_only=true"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["total"] == 1
        assert payload["data"]["items"][0]["creator_mobile"] == "13800138000"
        assert payload["data"]["items"][0]["branding_enabled"] is True

    def test_admin_billing_customization_draft_routes_round_trip(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]
        monkeypatch.setattr(
            billing_routes_module,
            "is_creator_customization_enabled",
            lambda: True,
        )

        def build_draft(
            app: object,
            creator_bid: str = "",
            creator_mobile: str = "",
        ) -> dict[str, object]:
            del app, creator_bid
            return {
                "creator_mobile": creator_mobile,
                "branding_enabled": False,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
                "config_status": "pending",
                "note": "",
                "branding": {"logo_wide_url": "", "logo_square_url": ""},
                "domain": {"host": ""},
                "integrations": {
                    provider: {"public_config": {}, "secret_config": {}}
                    for provider in (
                        "wechat_oauth",
                        "pingxx",
                        "stripe",
                        "alipay",
                        "wechatpay",
                    )
                },
            }

        monkeypatch.setattr(
            billing_routes_module,
            "build_admin_creator_customization_draft",
            build_draft,
        )
        monkeypatch.setattr(
            billing_routes_module,
            "save_admin_creator_customization_draft",
            lambda _app, creator_bid="", creator_mobile="", payload=None: {
                **(payload or {}),
                "creator_bid": creator_bid,
                "creator_mobile": creator_mobile,
            },
        )

        get_response = client.get(
            "/api/admin/billing/customization-draft",
            query_string={"creator_mobile": "13800138000"},
        )
        get_payload = get_response.get_json(force=True)
        assert get_payload["code"] == 0
        assert get_payload["data"]["creator_mobile"] == "13800138000"

        put_response = client.put(
            "/api/admin/billing/customization-draft",
            json={
                "creator_mobile": "13800138000",
                "branding_enabled": True,
                "custom_domain_enabled": False,
                "custom_wechat_enabled": False,
                "custom_payment_enabled": False,
                "config_status": "in_progress",
                "note": "ops draft",
                "branding": {"logo_wide_url": "https://cdn.test/logo.png"},
                "domain": {"host": "brand.example.com"},
                "integrations": {},
            },
        )
        put_payload = put_response.get_json(force=True)
        assert put_payload["code"] == 0
        assert put_payload["data"]["creator_mobile"] == "13800138000"
        assert put_payload["data"]["config_status"] == "in_progress"

    def test_admin_billing_customization_draft_delete_without_target_is_idempotent(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]
        monkeypatch.setattr(
            billing_routes_module,
            "is_creator_customization_enabled",
            lambda: True,
        )

        response = client.delete("/api/admin/billing/customization-draft")
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"] == {"status": "deleted"}

    def test_admin_billing_customization_api_works_when_creator_customization_disabled(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]

        monkeypatch.setattr(
            billing_routes_module,
            "is_creator_customization_enabled",
            lambda: False,
        )
        monkeypatch.setattr(
            billing_routes_module,
            "_resolve_existing_admin_billing_target_user_bid",
            _resolve_existing_target,
        )
        monkeypatch.setattr(
            billing_routes_module,
            "build_creator_customization",
            lambda _app, creator_bid, force_enabled=False: {
                "creator_bid": creator_bid,
                "enabled": force_enabled,
                "capabilities": {"branding": force_enabled},
            },
        )

        response = client.get("/api/admin/billing/customization/creator-1")
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["creator_bid"] == "creator-1"
        assert payload["data"]["enabled"] is True
        assert payload["data"]["capabilities"]["branding"] is True

    def test_admin_billing_customization_branding_save_works_when_disabled(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]
        captured: dict[str, object] = {}

        monkeypatch.setattr(
            billing_routes_module,
            "is_creator_customization_enabled",
            lambda: False,
        )
        monkeypatch.setattr(
            billing_routes_module,
            "_resolve_existing_admin_billing_target_user_bid",
            _resolve_existing_target,
        )

        def _save_branding(
            _app: object, creator_bid: object, payload: object, **kwargs: object
        ) -> object:
            captured["creator_bid"] = creator_bid
            captured["payload"] = payload
            captured["kwargs"] = kwargs
            return {"logo_wide_url": payload.get("logo_wide_url", "")}

        monkeypatch.setattr(
            billing_routes_module,
            "save_creator_branding",
            _save_branding,
        )

        response = client.put(
            "/api/admin/billing/customization/creator-1/branding",
            json={"logo_wide_url": "https://cdn.example.com/logo.png"},
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert captured["creator_bid"] == "creator-1"
        assert captured["payload"] == {
            "logo_wide_url": "https://cdn.example.com/logo.png"
        }
        assert captured["kwargs"] == {"allow_when_customization_disabled": True}

    def test_admin_billing_customization_branding_save_falls_back_without_saas(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]

        monkeypatch.setattr(
            billing_customization_module,
            "_saas_funcs",
            _no_saas,
        )
        monkeypatch.setattr(
            billing_routes_module,
            "is_creator_customization_enabled",
            lambda: False,
        )
        monkeypatch.setattr(
            billing_routes_module,
            "_resolve_existing_admin_billing_target_user_bid",
            _resolve_existing_target,
        )

        with app.app_context():
            dao.db.session.add(
                BillingEntitlement(
                    entitlement_bid="ent-branding-fallback",
                    creator_bid="creator-1",
                    source_type=CREDIT_SOURCE_TYPE_MANUAL,
                    source_bid="",
                    effective_from=datetime(2026, 4, 1, 0, 0, 0),
                    effective_to=None,
                    branding_enabled=1,
                    custom_domain_enabled=0,
                    feature_payload={},
                )
            )
            dao.db.session.commit()

        response = client.put(
            "/api/admin/billing/customization/creator-1/branding",
            json={
                "logo_wide_url": "/api/storage/courses/creator-branding/creator-1/wide.png",
                "logo_square_url": "/api/storage/courses/creator-branding/creator-1/square.png",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"] == {
            "logo_wide_url": "/api/storage/courses/creator-branding/creator-1/wide.png",
            "logo_square_url": "/api/storage/courses/creator-branding/creator-1/square.png",
            "favicon_url": "",
            "home_url": "",
        }

        get_response = client.get("/api/admin/billing/customization/creator-1")
        get_payload = get_response.get_json(force=True)

        assert get_payload["code"] == 0
        assert get_payload["data"]["branding"] == payload["data"]
        assert get_payload["data"]["capabilities"]["branding"] is True

    def test_admin_billing_customization_draft_save_gracefully_skips_when_saas_missing(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]

        monkeypatch.setattr(
            billing_routes_module,
            "is_creator_customization_enabled",
            lambda: True,
        )
        monkeypatch.setattr(
            billing_routes_module,
            "save_admin_creator_customization_draft",
            lambda _app, creator_bid="", creator_mobile="", payload=None: {
                "creator_bid": creator_bid,
                "creator_mobile": creator_mobile,
                **(payload or {}),
            },
        )

        response = client.put(
            "/api/admin/billing/customization-draft",
            json={
                "creator_bid": "creator-1",
                "branding_enabled": True,
                "config_status": "pending",
                "branding": {"logo_wide_url": "", "logo_square_url": ""},
                "domain": {"host": ""},
                "integrations": {},
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["creator_bid"] == "creator-1"
        assert payload["data"]["branding_enabled"] is True

    def test_admin_billing_customization_draft_logo_upload_route(
        self,
        admin_billing_client: object,
        monkeypatch: object,
    ) -> None:
        client = admin_billing_client["client"]
        monkeypatch.setattr(
            billing_routes_module,
            "is_creator_customization_enabled",
            lambda: True,
        )

        monkeypatch.setattr(
            billing_routes_module,
            "upload_admin_creator_draft_logo",
            lambda _app, creator_bid="", creator_mobile="", file=None, target="wide": (
                f"https://courses-oss.example.com/drafts/{creator_mobile or creator_bid}/{target}-{file.filename}"
            ),
        )

        response = client.post(
            "/api/admin/billing/customization-draft/branding/logo",
            data={
                "creator_mobile": "13800138000",
                "file": (BytesIO(b"png"), "wide.png"),
                "target": "square",
            },
            content_type="multipart/form-data",
        )
        payload = response.get_json(force=True)
        assert payload["code"] == 0
        assert payload["data"] == (
            "https://courses-oss.example.com/drafts/13800138000/square-wide.png"
        )

    def test_admin_billing_entitlement_grant_upgrades_existing_phone_user(
        self,
        admin_billing_client: object,
    ) -> None:
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]
        assert isinstance(app, Flask)

        with app.app_context():
            create_user_entity(
                user_bid="user-phone-existing",
                identify="13800139000",
                nickname="Phone Existing",
                state=1101,
            )
            upsert_credential(
                app,
                user_bid="user-phone-existing",
                provider_name="phone",
                subject_id="13800139000",
                subject_format="phone",
                identifier="13800139000",
                metadata={},
                verified=True,
            )
            dao.db.session.commit()

        response = client.post(
            "/api/admin/billing/entitlements/grants",
            json={
                "creator_mobile": "13800139000",
                "branding_enabled": True,
                "custom_domain_enabled": False,
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0

        with app.app_context():
            entity = (
                UserInfo.query.filter(UserInfo.user_bid == "user-phone-existing")
                .order_by(UserInfo.id.asc())
                .first()
            )
            assert entity is not None
            assert entity.is_creator == 1
            assert entity.state == 1102

    def test_admin_billing_public_builders_return_dto_instances(
        self,
        admin_billing_client: object,
    ) -> None:
        app = admin_billing_client["app"]

        results = {
            "subscriptions": build_admin_bill_subscriptions_page(app),
            "entitlements": build_admin_bill_entitlements_page(app),
            "campaign_product_options": build_admin_billing_campaign_product_options(
                app
            ),
            "campaigns": build_admin_billing_campaigns_page(app),
            "focus_teachers": build_admin_billing_focus_teachers_page(app),
            "usage_daily": build_admin_bill_daily_usage_metrics_page(app),
            "ledger_daily": build_admin_bill_daily_ledger_summary_page(app),
            "adjust": adjust_admin_billing_ledger(
                app,
                operator_user_bid="admin-creator",
                payload={
                    "creator_bid": "creator-1",
                    "amount": "1.50",
                    "note": "contract-check",
                },
            ),
        }

        assert isinstance(results["subscriptions"], BillingSubscriptionsPageDTO)
        assert isinstance(results["entitlements"], BillingEntitlementsPageDTO)
        assert isinstance(
            results["campaign_product_options"],
            AdminBillingCampaignProductOptionsDTO,
        )
        assert isinstance(results["campaigns"], AdminBillingCampaignsPageDTO)
        assert isinstance(
            results["focus_teachers"],
            AdminBillingFocusTeachersPageDTO,
        )
        assert isinstance(
            results["usage_daily"],
            AdminBillingDailyUsageMetricsPageDTO,
        )
        assert isinstance(
            results["ledger_daily"],
            AdminBillingDailyLedgerSummaryPageDTO,
        )
        assert isinstance(results["adjust"], BillingLedgerAdjustResultDTO)

        for value in results.values():
            assert not isinstance(value, dict)
            assert not isinstance(value, list)
            assert isinstance(value.__json__(), dict)

    def test_admin_billing_campaign_detail_builder_returns_dto_instance(
        self,
        admin_billing_client: object,
    ) -> None:
        app = admin_billing_client["app"]

        with app.app_context():
            dao.db.session.add(
                BillingCampaign(
                    campaign_bid="campaign-builder-1",
                    name="Builder Campaign",
                    note="",
                    benefit_type=BILLING_CAMPAIGN_BENEFIT_TYPE_BONUS,
                    discount_type=0,
                    discount_amount=0,
                    discount_percent=Decimal(0),
                    bonus_credit_amount=Decimal(12),
                    enabled=1,
                    start_at=datetime(2026, 4, 10, 0, 0, 0),
                    end_at=datetime(2026, 4, 20, 23, 59, 0),
                    created_user_bid="admin-creator",
                    updated_user_bid="admin-creator",
                )
            )
            dao.db.session.add(
                BillingCampaignProduct(
                    campaign_bid="campaign-builder-1",
                    product_bid="bill-product-plan-monthly",
                    product_type=BILLING_PRODUCT_TYPE_PLAN,
                )
            )
            dao.db.session.commit()

        detail = build_admin_billing_campaign_detail(app, "campaign-builder-1")

        assert isinstance(detail, AdminBillingCampaignDetailDTO)
        assert detail.campaign.campaign_bid == "campaign-builder-1"

    def test_admin_billing_provider_prices_lists_products_and_mappings(
        self,
        admin_billing_client: dict[str, object],
    ) -> None:
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]
        assert isinstance(app, Flask)

        with app.app_context():
            dao.db.session.add(
                BillingProductProviderPrice(
                    provider_price_bid="provider-price-admin-active",
                    product_bid="bill-product-plan-monthly",
                    provider="stripe",
                    provider_account_id="acct_test",
                    provider_product_id="prod_plan",
                    provider_price_id="price_plan_month",
                    livemode=0,
                    currency="CNY",
                    unit_amount=9900,
                    billing_mode=7121,
                    billing_interval=7132,
                    billing_interval_count=1,
                    status=BILLING_PROVIDER_PRICE_STATUS_ACTIVE,
                    metadata_json={"source": "route-test"},
                    deleted=0,
                )
            )
            dao.db.session.commit()

        response = client.get("/api/admin/billing/provider-prices?livemode=false")
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        product_bids = {item["product_bid"] for item in payload["data"]["products"]}
        assert "bill-product-plan-monthly" in product_bids
        assert (
            payload["data"]["active_by_scope"][
                "bill-product-plan-monthly:stripe:acct_test:test"
            ]["provider_price_id"]
            == "price_plan_month"
        )
        assert (
            payload["data"]["history_by_product"]["bill-product-plan-monthly"][0][
                "status_label"
            ]
            == "active"
        )

    def test_admin_billing_provider_prices_create_draft_mapping(
        self,
        admin_billing_client: dict[str, object],
    ) -> None:
        client = admin_billing_client["client"]

        response = client.post(
            "/api/admin/billing/provider-prices",
            json={
                "product_bid": "bill-product-plan-monthly",
                "provider_account_id": "acct_test",
                "provider_product_id": "prod_plan",
                "provider_price_id": "price_plan_month_new",
                "livemode": False,
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["created"] is True
        assert payload["data"]["mapping"]["status_label"] == "draft"
        assert payload["data"]["mapping"]["provider_price_id"] == "price_plan_month_new"

        list_response = client.get("/api/admin/billing/provider-prices?livemode=false")
        list_payload = list_response.get_json(force=True)

        assert list_payload["code"] == 0
        assert (
            list_payload["data"]["history_by_product"]["bill-product-plan-monthly"][0][
                "provider_price_id"
            ]
            == "price_plan_month_new"
        )

    def test_admin_billing_provider_prices_validate_mapping_route(
        self,
        admin_billing_client: dict[str, object],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client = admin_billing_client["client"]
        captured: dict[str, str] = {}

        def _validate(_app: Flask, *, provider_price_bid: str) -> dict[str, object]:
            captured["provider_price_bid"] = provider_price_bid
            return {
                "valid": True,
                "mapping": {"provider_price_bid": provider_price_bid},
            }

        monkeypatch.setattr(
            billing_routes_module,
            "validate_admin_billing_provider_price_mapping",
            _validate,
        )

        response = client.post(
            "/api/admin/billing/provider-prices/provider-price-admin/validate"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["valid"] is True
        assert (
            payload["data"]["mapping"]["provider_price_bid"] == "provider-price-admin"
        )
        assert captured == {"provider_price_bid": "provider-price-admin"}

    def test_admin_billing_provider_prices_activate_mapping_route(
        self,
        admin_billing_client: dict[str, object],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client = admin_billing_client["client"]
        captured: dict[str, str] = {}

        def _activate(_app: Flask, *, provider_price_bid: str) -> dict[str, object]:
            captured["provider_price_bid"] = provider_price_bid
            return {
                "valid": True,
                "mapping": {"provider_price_bid": provider_price_bid},
            }

        monkeypatch.setattr(
            billing_routes_module,
            "activate_admin_billing_provider_price_mapping",
            _activate,
        )

        response = client.post(
            "/api/admin/billing/provider-prices/provider-price-admin/activate"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["valid"] is True
        assert (
            payload["data"]["mapping"]["provider_price_bid"] == "provider-price-admin"
        )
        assert captured == {"provider_price_bid": "provider-price-admin"}

    @pytest.mark.parametrize(
        ("action", "helper_name"),
        [
            ("validate", "validate_admin_billing_provider_price_mapping"),
            ("activate", "activate_admin_billing_provider_price_mapping"),
            ("restore", "restore_admin_billing_provider_price_mapping"),
        ],
    )
    def test_admin_billing_provider_price_validation_routes_return_error_envelope(
        self,
        admin_billing_client: dict[str, object],
        monkeypatch: pytest.MonkeyPatch,
        action: str,
        helper_name: str,
    ) -> None:
        client = admin_billing_client["client"]

        def _raise_error(_app: Flask, *, provider_price_bid: str) -> Never:
            code = "provider_price_invalid"
            message = "Provider price is invalid"
            raise ProviderPriceMappingError(
                code,
                message,
                {"provider_price_bid": provider_price_bid},
            )

        monkeypatch.setattr(billing_routes_module, helper_name, _raise_error)

        response = client.post(
            f"/api/admin/billing/provider-prices/provider-price-admin/{action}"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 9999
        assert payload["message"] == "Provider price is invalid"
        assert payload["provider_price_mapping_error"] == {
            "code": "provider_price_invalid",
            "message": "Provider price is invalid",
            "details": {"provider_price_bid": "provider-price-admin"},
        }

    def test_admin_billing_provider_prices_restore_mapping_route(
        self,
        admin_billing_client: dict[str, object],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client = admin_billing_client["client"]
        captured: dict[str, str] = {}

        def _restore(_app: Flask, *, provider_price_bid: str) -> dict[str, object]:
            captured["provider_price_bid"] = provider_price_bid
            return {
                "mapping": {
                    "provider_price_bid": provider_price_bid,
                    "status_label": "draft",
                },
            }

        monkeypatch.setattr(
            billing_routes_module,
            "restore_admin_billing_provider_price_mapping",
            _restore,
        )

        response = client.post(
            "/api/admin/billing/provider-prices/provider-price-admin/restore"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["mapping"] == {
            "provider_price_bid": "provider-price-admin",
            "status_label": "draft",
        }
        assert captured == {"provider_price_bid": "provider-price-admin"}

    def test_admin_billing_provider_prices_restore_mapping_to_draft(
        self,
        admin_billing_client: dict[str, object],
    ) -> None:
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]
        assert isinstance(app, Flask)

        with app.app_context():
            mapping = BillingProductProviderPrice(
                provider_price_bid="provider-price-admin-restore",
                product_bid="bill-product-plan-monthly",
                provider="stripe",
                provider_account_id="acct_test",
                provider_product_id="prod_plan",
                provider_price_id="price_plan_restore",
                livemode=0,
                currency="CNY",
                unit_amount=9900,
                billing_mode=7121,
                billing_interval=7132,
                billing_interval_count=1,
                status=BILLING_PROVIDER_PRICE_STATUS_RETIRED,
                validated_at=datetime(2026, 1, 1),
                activated_at=datetime(2026, 1, 2),
                retired_at=datetime(2026, 1, 3),
                validation_error="stale",
                deleted=0,
            )
            dao.db.session.add(mapping)
            dao.db.session.commit()

        response = client.post(
            "/api/admin/billing/provider-prices/provider-price-admin-restore/restore"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["mapping"]["status_label"] == "draft"
        assert payload["data"]["mapping"]["validated_at"] is None
        assert payload["data"]["mapping"]["activated_at"] is None
        assert payload["data"]["mapping"]["retired_at"] is None
        assert payload["data"]["mapping"]["validation_error"] == ""

    def test_admin_billing_provider_prices_retire_mapping(
        self,
        admin_billing_client: dict[str, object],
    ) -> None:
        app = admin_billing_client["app"]
        client = admin_billing_client["client"]
        assert isinstance(app, Flask)

        with app.app_context():
            dao.db.session.add(
                BillingProductProviderPrice(
                    provider_price_bid="provider-price-admin-retire",
                    product_bid="bill-product-plan-monthly",
                    provider="stripe",
                    provider_account_id="acct_test",
                    provider_product_id="prod_plan",
                    provider_price_id="price_plan_retire",
                    livemode=0,
                    currency="CNY",
                    unit_amount=9900,
                    billing_mode=7121,
                    billing_interval=7132,
                    billing_interval_count=1,
                    status=BILLING_PROVIDER_PRICE_STATUS_DRAFT,
                    deleted=0,
                )
            )
            dao.db.session.commit()

        response = client.post(
            "/api/admin/billing/provider-prices/provider-price-admin-retire/retire"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["mapping"]["status_label"] == "retired"

    def test_admin_billing_provider_catalog_route_lists_inbox(
        self, admin_billing_client: object, monkeypatch: object
    ) -> None:
        captured: dict[str, object] = {}

        def _build_page(**kwargs: object) -> dict[str, object]:
            captured.update(kwargs)
            return {"snapshots": [], "events": []}

        monkeypatch.setattr(
            billing_routes_module,
            "build_admin_provider_catalog_inbox_page",
            _build_page,
        )
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/provider-catalog?object_type=price&livemode=false&limit=5"
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"] == {"snapshots": [], "events": []}
        assert captured["object_type"] == "price"
        assert captured["livemode"] is False
        assert captured["limit"] == 5

    def test_admin_billing_provider_catalog_reconcile_route(
        self, admin_billing_client: object, monkeypatch: object
    ) -> None:
        called = {"count": 0}

        def _reconcile(_app: Flask) -> dict[str, object]:
            called["count"] += 1
            return {"processed": 2}

        monkeypatch.setattr(
            billing_routes_module,
            "run_admin_provider_catalog_reconcile",
            _reconcile,
        )
        client = admin_billing_client["client"]

        response = client.post("/api/admin/billing/provider-catalog/reconcile")
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"] == {"processed": 2}
        assert called == {"count": 1}

    def test_admin_billing_provider_prices_reject_non_operator(
        self,
        admin_billing_client: dict[str, object],
    ) -> None:
        client = admin_billing_client["client"]

        response = client.get(
            "/api/admin/billing/provider-prices",
            headers={"X-Operator": "0"},
        )
        payload = response.get_json(force=True)

        assert payload["code"] == ERROR_CODE["server.shifu.noPermission"]

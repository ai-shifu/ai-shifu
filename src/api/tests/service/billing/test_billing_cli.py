"""Verify billing backfill commands require explicit scope."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from flask import Flask
from flaskr import dao
from flaskr.dao.uow import unit_of_work
from flaskr.service.billing import cli as billing_cli_module
from flaskr.service.billing import notifications as billing_notifications
from flaskr.service.billing.cli import register_billing_commands
from flaskr.service.billing.consts import (
    BILL_SYS_CONFIG_SEEDS,
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
    BILLING_METRIC_LLM_CACHE_TOKENS,
    BILLING_METRIC_LLM_INPUT_TOKENS,
    BILLING_METRIC_LLM_OUTPUT_TOKENS,
    BILLING_METRIC_TTS_OUTPUT_CHARS,
    BILLING_METRIC_TTS_REQUEST_COUNT,
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    BILLING_TRIAL_PRODUCT_BID,
    CREDIT_USAGE_RATE_SEEDS,
    CREDIT_USAGE_RATE_STATUS_ACTIVE,
    CREDIT_USAGE_RATE_STATUS_INACTIVE,
)
from flaskr.service.billing.cycles import (
    calculate_self_managed_billing_cycle_end,
)
from flaskr.service.billing.models import (
    BillingDailyUsageMetric,
    BillingOrder,
    BillingProduct,
    BillingProductProviderPrice,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditUsageRate,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.common.models import ERROR_CODE, AppError
from flaskr.service.config.models import Config
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.shifu.models import AiCourseAuth
from flaskr.service.user.consts import USER_STATE_REGISTERED
from flaskr.service.user.models import UserInfo as UserEntity
from flaskr.service.user.repository import (
    create_user_entity,
    load_user_aggregate_by_identifier,
    upsert_credential,
)
from flaskr.util.datetime import now_utc

from tests.common.fixtures.bill_products import build_bill_products
from tests.common.fixtures.llm_routes import install_llm_routes

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def billing_cli_runner() -> object:
    app = Flask(__name__)
    app.testing = True

    @app.cli.group()
    def console() -> None:
        """Test console root."""

    register_billing_commands(console)
    return app.test_cli_runner()


@pytest.fixture
def billing_cli_db_app() -> Iterator[Flask]:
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
        SECRET_KEY="billing-cli-test-secret",
        REDIS_KEY_PREFIX="billing-cli-test:",
    )
    dao.db.init_app(app)

    @app.cli.group()
    def console() -> None:
        """Test console root."""

    register_billing_commands(console)

    with app.app_context():
        dao.db.create_all()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def _seed_billing_cli_user(
    app: Flask,
    *,
    user_bid: str,
    identify: str,
    phone: str = "",
    email: str = "",
    is_creator: bool = False,
) -> None:
    entity = create_user_entity(
        user_bid=user_bid,
        identify=identify,
        nickname="CLI User",
        language="en-US",
        avatar="",
        state=USER_STATE_REGISTERED,
    )
    entity.is_creator = 1 if is_creator else 0

    if phone:
        upsert_credential(
            app,
            user_bid=user_bid,
            provider_name="phone",
            subject_id=phone,
            subject_format="phone",
            identifier=phone,
            metadata={},
            verified=True,
        )
    if email:
        normalized_email = email.lower()
        upsert_credential(
            app,
            user_bid=user_bid,
            provider_name="email",
            subject_id=normalized_email,
            subject_format="email",
            identifier=normalized_email,
            metadata={},
            verified=True,
        )


def _seed_billing_cli_course_auth(
    *,
    auth_bid: str,
    user_bid: str,
    course_bid: str,
    auth_types: list[str],
) -> None:
    dao.db.session.add(
        AiCourseAuth(
            course_auth_id=auth_bid,
            course_id=course_bid,
            user_id=user_bid,
            auth_type=json.dumps(auth_types),
            status=1,
        )
    )


def test_billing_backfill_settlement_cli_requires_explicit_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "backfill-settlement"]
    )

    assert result.exit_code != 0
    assert "Pass --usage-bid, a usage id range, or --all" in result.output


def test_billing_backfill_settlement_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.backfill_bill_usage_settlement",
        lambda _app, **kwargs: {
            "status": "completed",
            "processed_count": 2,
            "backfill": True,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "backfill-settlement",
            "--usage-id-start",
            "10",
            "--usage-id-end",
            "12",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "completed"
    assert payload["processed_count"] == 2
    assert payload["kwargs"]["usage_id_start"] == 10
    assert payload["kwargs"]["usage_id_end"] == 12


def test_billing_backfill_trial_plans_cli_requires_explicit_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "backfill-trial-plans"]
    )

    assert result.exit_code != 0
    assert "Pass --creator-bid or --all for trial plan backfill." in result.output


def test_billing_backfill_trial_plans_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.backfill_missing_creator_trial_credits",
        lambda _app, **kwargs: {
            "status": "completed",
            "granted_count": 2,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "backfill-trial-plans",
            "--all",
            "--limit",
            "3",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "completed"
    assert payload["granted_count"] == 2
    assert payload["kwargs"]["limit"] == 3


def test_billing_backfill_authoring_permission_creators_cli_requires_explicit_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "backfill-authoring-permission-creators"]
    )

    assert result.exit_code != 0
    assert "Pass --user-bid, --course-bid, or --all" in result.output


def test_billing_backfill_authoring_permission_creators_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.backfill_authoring_permission_creators",
        lambda _app, **kwargs: {
            "status": "completed",
            "role_granted_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "backfill-authoring-permission-creators",
            "--all",
            "--limit",
            "4",
            "--dry-run",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "completed"
    assert payload["role_granted_count"] == 1
    assert payload["kwargs"]["limit"] == 4
    assert payload["kwargs"]["dry_run"] is True


def test_billing_rebuild_wallets_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.rebuild_credit_wallet_snapshots",
        lambda _app, **kwargs: {
            "status": "rebuilt",
            "wallet_count": 1,
            "wallets": [{"wallet_bid": "wallet-1"}],
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "rebuild-wallets",
            "--creator-bid",
            "creator-cli-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "rebuilt"
    assert payload["kwargs"]["creator_bid"] == "creator-cli-1"
    assert payload["kwargs"]["dry_run"] is True


def test_billing_rebuild_wallets_cli_apply_persists_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.rebuild_credit_wallet_snapshots",
        lambda _app, **kwargs: {
            "status": "rebuilt",
            "wallet_count": 1,
            "wallets": [{"wallet_bid": "wallet-1"}],
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "rebuild-wallets",
            "--creator-bid",
            "creator-cli-1",
            "--apply",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "rebuilt"
    assert payload["kwargs"]["dry_run"] is False


def test_billing_repair_topup_expiry_cli_requires_creator_bid(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "repair-topup-expiry"]
    )

    assert result.exit_code != 0
    assert "Pass --creator-bid for topup expiry repair." in result.output


def test_billing_repair_topup_expiry_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.repair_topup_grant_expiries",
        lambda _app, **kwargs: {
            "status": "repaired",
            "repaired_bucket_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "repair-topup-expiry",
            "--creator-bid",
            "creator-cli-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "repaired"
    assert payload["kwargs"]["creator_bid"] == "creator-cli-1"


def test_billing_restore_expired_topup_buckets_cli_requires_order_bid(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "restore-expired-topup-buckets"]
    )

    assert result.exit_code != 0
    assert (
        "Pass at least one --bill-order-bid for expired topup bucket restore."
        in result.output
    )


def test_billing_restore_expired_topup_buckets_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.restore_wrongly_expired_credit_pack_buckets",
        lambda _app, **kwargs: {
            "status": "dry_run",
            "repaired_bucket_count": 2,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "restore-expired-topup-buckets",
            "--bill-order-bid",
            "order-cli-1",
            "--bill-order-bid",
            "order-cli-2",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "dry_run"
    assert payload["kwargs"]["bill_order_bids"] == ["order-cli-1", "order-cli-2"]
    assert payload["kwargs"]["dry_run"] is True


def test_billing_restore_expired_topup_buckets_cli_apply_persists_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.restore_wrongly_expired_credit_pack_buckets",
        lambda _app, **kwargs: {
            "status": "repaired",
            "repaired_bucket_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "restore-expired-topup-buckets",
            "--bill-order-bid",
            "order-cli-1",
            "--apply",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "repaired"
    assert payload["kwargs"]["bill_order_bids"] == ["order-cli-1"]
    assert payload["kwargs"]["dry_run"] is False


def test_billing_repair_bucket_status_cli_requires_explicit_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "repair-bucket-status"]
    )

    assert result.exit_code != 0
    assert (
        "Pass --creator-bid or --wallet-bucket-bid for bucket status repair."
        in result.output
    )


def test_billing_repair_bucket_status_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.repair_credit_bucket_runtime_statuses",
        lambda _app, **kwargs: {
            "status": "repaired",
            "repaired_bucket_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "repair-bucket-status",
            "--wallet-bucket-bid",
            "bucket-cli-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "repaired"
    assert payload["kwargs"]["wallet_bucket_bid"] == "bucket-cli-1"


def test_billing_repair_expire_ledger_bucket_drift_cli_requires_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "repair-expire-ledger-bucket-drift"]
    )

    assert result.exit_code != 0
    assert (
        "Pass --creator-bid, --wallet-bucket-bid, or --all for "
        "expire-ledger bucket drift repair."
    ) in result.output


def test_billing_repair_expire_ledger_bucket_drift_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.repair_expire_ledger_bucket_drift",
        lambda _app, **kwargs: {
            "status": "dry_run",
            "bucket_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "repair-expire-ledger-bucket-drift",
            "--wallet-bucket-bid",
            "bucket-cli-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "dry_run"
    assert payload["kwargs"]["wallet_bucket_bid"] == "bucket-cli-1"
    assert payload["kwargs"]["limit"] is None
    assert payload["kwargs"]["dry_run"] is True


def test_billing_repair_expire_ledger_bucket_drift_cli_apply_persists_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.repair_expire_ledger_bucket_drift",
        lambda _app, **kwargs: {
            "status": "repaired",
            "bucket_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "repair-expire-ledger-bucket-drift",
            "--all",
            "--limit",
            "10",
            "--apply",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "repaired"
    assert payload["kwargs"]["limit"] == 10
    assert payload["kwargs"]["dry_run"] is False


def test_billing_repair_renewal_state_drift_cli_requires_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "repair-renewal-state-drift"]
    )

    assert result.exit_code != 0
    assert (
        "Pass --creator-bid or --all for renewal state drift repair." in result.output
    )


def test_billing_repair_renewal_state_drift_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.repair_renewal_state_drift",
        lambda _app, **kwargs: {
            "status": "dry_run",
            "creator_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "repair-renewal-state-drift",
            "--creator-bid",
            "creator-cli-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "dry_run"
    assert payload["kwargs"]["creator_bid"] == "creator-cli-1"
    assert payload["kwargs"]["limit"] is None
    assert payload["kwargs"]["dry_run"] is True


def test_billing_repair_renewal_state_drift_cli_apply_persists_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.repair_renewal_state_drift",
        lambda _app, **kwargs: {
            "status": "repaired",
            "creator_count": 10,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "repair-renewal-state-drift",
            "--all",
            "--limit",
            "10",
            "--apply",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "repaired"
    assert payload["kwargs"]["limit"] == 10
    assert payload["kwargs"]["dry_run"] is False


def test_billing_repair_subscription_cycle_cli_requires_explicit_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "repair-subscription-cycle"]
    )

    assert result.exit_code != 0
    assert (
        "Pass --creator-bid or --subscription-bid for subscription cycle repair."
        in result.output
    )


def test_billing_repair_subscription_cycle_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.repair_subscription_cycle_mismatches",
        lambda _app, **kwargs: {
            "status": "repaired",
            "repaired_subscription_count": 1,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "repair-subscription-cycle",
            "--creator-bid",
            "creator-cli-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "repaired"
    assert payload["kwargs"]["creator_bid"] == "creator-cli-1"


def test_billing_reconcile_order_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.reconcile_billing_provider_reference",
        lambda _app, **kwargs: {
            "status": "paid",
            "bill_order_bid": "bill-order-cli-1",
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "reconcile-order",
            "--bill-order-bid",
            "bill-order-cli-1",
            "--payment-provider",
            "stripe",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "paid"
    assert payload["kwargs"]["payment_provider"] == "stripe"


def test_billing_retry_renewal_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.retry_billing_renewal_event",
        lambda _app, **kwargs: {
            "status": "applied",
            "renewal_event_bid": kwargs.get("renewal_event_bid"),
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "retry-renewal",
            "--renewal-event-bid",
            "renewal-event-cli-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "applied"
    assert payload["renewal_event_bid"] == "renewal-event-cli-1"


def test_billing_requeue_subscription_purchase_sms_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.requeue_subscription_purchase_sms",
        lambda _app, **kwargs: {
            "status": "enqueued",
            "bill_order_bid": kwargs.get("bill_order_bid"),
            "enqueued": True,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "requeue-subscription-purchase-sms",
            "--bill-order-bid",
            "bill-order-cli-sms-1",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "enqueued"
    assert payload["bill_order_bid"] == "bill-order-cli-sms-1"
    assert payload["enqueued"] is True


def test_billing_rebuild_daily_aggregates_cli_requires_explicit_scope(
    billing_cli_runner: object,
) -> None:
    result = billing_cli_runner.invoke(
        args=["console", "billing", "rebuild-daily-aggregates"]
    )

    assert result.exit_code != 0
    assert "Pass --date-from/--date-to or --all" in result.output


def test_billing_rebuild_daily_aggregates_cli_prints_helper_payload(
    billing_cli_runner: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.cli.rebuild_daily_aggregates",
        lambda _app, **kwargs: {
            "status": "rebuilt",
            "day_count": 3,
            "kwargs": kwargs,
        },
    )

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "rebuild-daily-aggregates",
            "--creator-bid",
            "creator-cli-1",
            "--shifu-bid",
            "shifu-cli-1",
            "--date-from",
            "2026-04-08",
            "--date-to",
            "2026-04-10",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "rebuilt"
    assert payload["day_count"] == 3
    assert payload["kwargs"]["creator_bid"] == "creator-cli-1"
    assert payload["kwargs"]["shifu_bid"] == "shifu-cli-1"
    assert payload["kwargs"]["date_from"] == "2026-04-08"
    assert payload["kwargs"]["date_to"] == "2026-04-10"


def test_billing_grant_plan_cli_grants_manual_plan_by_phone_identify(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    enqueue_calls: list[str] = []

    def _fake_enqueue(app: Flask, *, bill_order_bid: str) -> dict[str, object]:
        with app.app_context():
            order = BillingOrder.query.filter_by(bill_order_bid=bill_order_bid).one()
            notification_payload = order.metadata_json["notifications"][
                "subscription_purchase_sms"
            ]
            assert notification_payload["status"] == "pending"
        enqueue_calls.append(bill_order_bid)
        return {
            "status": "enqueued",
            "bill_order_bid": bill_order_bid,
            "enqueued": True,
        }

    monkeypatch.setattr(
        "flaskr.service.billing.cli.enqueue_subscription_purchase_sms",
        _fake_enqueue,
    )

    with billing_cli_db_app.app_context():
        # Every catalog fixture is priced in CNY; a different currency shows
        # that the order takes it from the plan and not from a default.
        dao.db.session.add_all(
            build_bill_products(
                product_bids=["bill-product-plan-monthly"],
                overrides_by_bid={"bill-product-plan-monthly": {"currency": "USD"}},
            )
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-phone",
            identify="creator-cli-phone",
            phone="13800138000",
            is_creator=False,
        )
        dao.db.session.commit()

    granted_from = now_utc() - timedelta(seconds=1)
    result = runner.invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "13800138000",
            "--product-code",
            "creator-plan-monthly",
            "--note",
            "ops grant",
        ]
    )
    granted_until = now_utc() + timedelta(seconds=1)

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "granted"
    assert payload["creator_bid"] == "creator-cli-phone"
    assert payload["creator_role_granted"] is True
    assert payload["product_code"] == "creator-plan-monthly"
    assert payload["mobile"] == "13800138000"
    assert payload["sms_enqueue_status"] == "enqueued"
    assert payload["sms_enqueued"] is True
    assert enqueue_calls == [payload["bill_order_bid"]]

    with billing_cli_db_app.app_context():
        aggregate = load_user_aggregate_by_identifier("13800138000")
        wallet = CreditWallet.query.filter_by(creator_bid="creator-cli-phone").one()
        order = BillingOrder.query.filter_by(creator_bid="creator-cli-phone").one()
        subscription = BillingSubscription.query.filter_by(
            creator_bid="creator-cli-phone"
        ).one()
        pending_events = BillingRenewalEvent.query.filter_by(
            subscription_bid=subscription.subscription_bid,
            status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
        ).all()

        assert aggregate is not None
        assert aggregate.is_creator is True
        assert wallet.available_credits == Decimal("5.0000000000")
        assert order.status == BILLING_ORDER_STATUS_PAID
        assert order.payment_provider == "manual"
        assert order.payable_amount == 0
        assert order.paid_amount == 0
        assert order.metadata_json["checkout_type"] == "manual_grant"
        assert order.metadata_json["note"] == "ops grant"
        assert (
            order.metadata_json["notifications"]["subscription_purchase_sms"]["status"]
            == "pending"
        )
        assert subscription.billing_provider == "manual"
        assert subscription.current_period_start_at is not None
        assert subscription.current_period_end_at is not None
        product = BillingProduct.query.filter_by(
            product_code="creator-plan-monthly"
        ).one()
        assert granted_from <= order.paid_at <= granted_until
        assert order.currency == product.currency == "USD"
        assert subscription.billing_anchor_at == order.paid_at
        assert subscription.metadata_json["manual_grant"] is True
        assert subscription.metadata_json["manual_grant_source"] == "cli"
        assert subscription.metadata_json["manual_grant_note"] == "ops grant"
        expected_period_end_at = calculate_self_managed_billing_cycle_end(
            product,
            cycle_start_at=order.paid_at,
        )
        assert subscription.current_period_end_at == expected_period_end_at
        assert len(pending_events) == 1
        assert pending_events[0].event_type == BILLING_RENEWAL_EVENT_TYPE_EXPIRE
        assert pending_events[0].scheduled_at == expected_period_end_at


@pytest.fixture
def manual_credit_cli_clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    clock = [datetime(2026, 1, 31, 12, 34, 56)]
    for target in ("cli", "manual_credit_grants", "wallets"):
        monkeypatch.setattr(
            f"flaskr.service.billing.{target}.now_utc", lambda: clock[0]
        )
    monkeypatch.setattr(
        "flaskr.service.billing.manual_credit_grants.stage_credit_granted_notification",
        lambda *_args, **_kwargs: {},
    )
    return clock


@pytest.mark.parametrize(
    ("value", "unit", "start", "expiry"),
    [
        (2, "day", datetime(2026, 1, 31, 12, 34, 56), datetime(2026, 2, 2, 12, 34, 56)),
        (
            1,
            "month",
            datetime(2026, 1, 31, 12, 34, 56),
            datetime(2026, 2, 28, 12, 34, 56),
        ),
        (
            1,
            "year",
            datetime(2024, 2, 29, 12, 34, 56),
            datetime(2025, 2, 28, 12, 34, 56),
        ),
    ],
)
def test_billing_grant_credits_cli_grants_visible_manual_credits(
    billing_cli_db_app: Flask,
    manual_credit_cli_clock: list[datetime],
    value: int,
    unit: str,
    start: datetime,
    expiry: datetime,
) -> None:
    manual_credit_cli_clock[0] = start
    runner = billing_cli_db_app.test_cli_runner()

    with billing_cli_db_app.app_context():
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-credit",
            identify="creator-cli-credit",
            phone="13800138001",
            is_creator=True,
        )
        dao.db.session.commit()
        assert BillingSubscription.query.count() == 0

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "grant-credits",
            "--identify",
            "13800138001",
            "--amount",
            "12.5",
            "--grant-source",
            "compensation",
            "--validity-value",
            str(value),
            "--validity-unit",
            unit,
            "--name",
            "模型扣费补偿",
            "--note",
            "DeepSeek 费率补偿",
            "--operator-user-bid",
            "operator-cli-1",
        ]
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "granted"
    assert payload["creator_bid"] == "creator-cli-credit"
    assert payload["mobile"] == "13800138001"
    assert payload["amount"] == 12.5
    assert payload["grant_source"] == "compensation"
    assert "validity_preset" not in payload
    assert payload["validity_value"] == value
    assert payload["validity_unit"] == unit
    assert datetime.fromisoformat(payload["expires_at"]) == expiry
    assert payload["display_name"] == "模型扣费补偿"
    assert payload["note"] == "DeepSeek 费率补偿"
    assert payload["operator_user_bid"] == "operator-cli-1"
    assert payload["request_id"].startswith("cli:")

    with billing_cli_db_app.app_context():
        wallet = CreditWallet.query.filter_by(creator_bid="creator-cli-credit").one()
        bucket = CreditWalletBucket.query.filter_by(
            creator_bid="creator-cli-credit"
        ).one()
        ledger = CreditLedgerEntry.query.filter_by(
            creator_bid="creator-cli-credit"
        ).one()

        assert wallet.available_credits == Decimal("12.5000000000")
        assert bucket.available_credits == Decimal("12.5000000000")
        assert bucket.metadata_json["grant_source"] == "compensation"
        assert "validity_preset" not in bucket.metadata_json
        assert bucket.metadata_json["validity_value"] == value
        assert bucket.metadata_json["validity_unit"] == unit
        assert bucket.effective_from == start
        assert bucket.effective_to == expiry
        assert "display_name" not in bucket.metadata_json
        assert "note" not in bucket.metadata_json
        assert ledger.wallet_bucket_bid == bucket.wallet_bucket_bid
        assert ledger.amount == Decimal("12.5000000000")
        assert ledger.metadata_json["grant_source"] == "compensation"
        assert ledger.metadata_json["display_name"] == "模型扣费补偿"
        assert ledger.metadata_json["name"] == "模型扣费补偿"
        assert ledger.metadata_json["note"] == "DeepSeek 费率补偿"
        assert ledger.metadata_json["operator_user_bid"] == "operator-cli-1"
        assert ledger.metadata_json["grant_channel"] == "operator_cli"
        assert ledger.metadata_json["validity_value"] == value
        assert ledger.metadata_json["validity_unit"] == unit
        assert ledger.expires_at == expiry
        assert (
            ledger.idempotency_key == f"operator_manual_grant:{payload['request_id']}"
        )


def test_billing_grant_credits_cli_reuses_request_id(
    billing_cli_db_app: Flask,
    manual_credit_cli_clock: list[datetime],
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    with billing_cli_db_app.app_context():
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-credit-idempotent",
            identify="creator-cli-credit-idempotent@example.com",
            email="creator-cli-credit-idempotent@example.com",
            is_creator=True,
        )
        dao.db.session.commit()

    args = [
        "console",
        "billing",
        "grant-credits",
        "--user-bid",
        "creator-cli-credit-idempotent",
        "--amount",
        "3",
        "--grant-source",
        "reward",
        "--validity-value",
        "2",
        "--validity-unit",
        "day",
        "--name",
        "运营奖励",
        "--note",
        "活动奖励",
    ]
    first = runner.invoke(args=args)
    manual_credit_cli_clock[0] += timedelta(hours=1)
    second = runner.invoke(args=args)

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    first_payload = json.loads(first.output)
    second_payload = json.loads(second.output)
    assert first_payload["status"] == "granted"
    assert second_payload["status"] == "noop_existing"
    # Removing the API preset must not change already-issued CLI request IDs.
    assert first_payload["request_id"] == "cli:20260131:24099f4f90bb63f0"
    assert second_payload["request_id"] == first_payload["request_id"]
    assert second_payload["ledger_bid"] == first_payload["ledger_bid"]
    assert second_payload["expires_at"] == first_payload["expires_at"]
    assert second_payload["validity_value"] == first_payload["validity_value"] == 2
    assert second_payload["validity_unit"] == first_payload["validity_unit"] == "day"

    with billing_cli_db_app.app_context():
        wallet = CreditWallet.query.filter_by(
            creator_bid="creator-cli-credit-idempotent"
        ).one()
        assert wallet.available_credits == Decimal("3.0000000000")
        assert (
            CreditLedgerEntry.query.filter_by(
                creator_bid="creator-cli-credit-idempotent"
            ).count()
            == 1
        )


@pytest.mark.parametrize(
    ("validity_args", "error"),
    [
        ([], "Missing option '--validity-value'"),
        (["--validity-value", "1"], "Missing option '--validity-unit'"),
        (["--validity-unit", "day"], "Missing option '--validity-value'"),
        (
            ["--validity-value", "0", "--validity-unit", "day"],
            "Invalid value for '--validity-value'",
        ),
        (
            ["--validity-value", "-1", "--validity-unit", "day"],
            "Invalid value for '--validity-value'",
        ),
        (
            ["--validity-value", "1.5", "--validity-unit", "day"],
            "Invalid value for '--validity-value'",
        ),
        (
            ["--validity-value", "true", "--validity-unit", "day"],
            "Invalid value for '--validity-value'",
        ),
        (
            ["--validity-value", "1", "--validity-unit", "week"],
            "Invalid value for '--validity-unit'",
        ),
        (
            [
                "--validity-value",
                "1",
                "--validity-unit",
                "day",
                "--validity-preset",
                "1d",
            ],
            "No such option: --validity-preset",
        ),
    ],
)
def test_billing_grant_credits_cli_rejects_invalid_duration_before_writes(
    billing_cli_db_app: Flask,
    validity_args: list[str],
    error: str,
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "grant-credits",
            "--user-bid",
            "target",
            "--amount",
            "3",
            *validity_args,
        ]
    )
    assert result.exit_code == 2
    assert error in result.output
    assert CreditWallet.query.count() == 0
    assert CreditWalletBucket.query.count() == 0
    assert CreditLedgerEntry.query.count() == 0


@pytest.mark.usefixtures("manual_credit_cli_clock")
def test_billing_grant_credits_cli_rejects_expiry_overflow_before_writes(
    billing_cli_db_app: Flask,
) -> None:
    _seed_billing_cli_user(
        billing_cli_db_app,
        user_bid="overflow-target",
        identify="overflow-target",
        is_creator=True,
    )
    dao.db.session.commit()
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "grant-credits",
            "--user-bid",
            "overflow-target",
            "--amount",
            "3",
            "--validity-value",
            "100000000000",
            "--validity-unit",
            "day",
        ]
    )
    assert result.exit_code == 1
    assert isinstance(result.exception, AppError)
    assert result.exception.code == ERROR_CODE["server.common.paramsError"]
    assert CreditWallet.query.count() == 0
    assert CreditWalletBucket.query.count() == 0
    assert CreditLedgerEntry.query.count() == 0


@pytest.mark.usefixtures("manual_credit_cli_clock")
def test_billing_grant_credits_cli_distinguishes_duration_in_generated_request_ids(
    billing_cli_db_app: Flask,
) -> None:
    _seed_billing_cli_user(
        billing_cli_db_app,
        user_bid="duration-target",
        identify="duration-target",
        is_creator=True,
    )
    dao.db.session.commit()
    runner = billing_cli_db_app.test_cli_runner()
    request_ids = set()
    for value, unit in ((2, "day"), (3, "day"), (2, "month")):
        result = runner.invoke(
            args=[
                "console",
                "billing",
                "grant-credits",
                "--user-bid",
                "duration-target",
                "--amount",
                "3",
                "--validity-value",
                str(value),
                "--validity-unit",
                unit,
            ]
        )
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["status"] == "granted"
        request_ids.add(payload["request_id"])
    assert len(request_ids) == 3
    assert CreditWallet.query.one().available_credits == Decimal(9)
    assert CreditWalletBucket.query.count() == 3
    assert CreditLedgerEntry.query.count() == 3


def test_billing_grant_credits_cli_explicit_request_id_keeps_original_duration(
    billing_cli_db_app: Flask,
    manual_credit_cli_clock: list[datetime],
) -> None:
    _seed_billing_cli_user(
        billing_cli_db_app,
        user_bid="explicit-request-target",
        identify="explicit-request-target",
        is_creator=True,
    )
    dao.db.session.commit()
    runner = billing_cli_db_app.test_cli_runner()
    base_args = [
        "console",
        "billing",
        "grant-credits",
        "--user-bid",
        "explicit-request-target",
        "--amount",
        "3",
        "--request-id",
        "explicit-grant-request",
    ]
    first = runner.invoke(
        args=[*base_args, "--validity-value", "2", "--validity-unit", "month"]
    )
    manual_credit_cli_clock[0] += timedelta(days=3)
    second = runner.invoke(
        args=[*base_args, "--validity-value", "8", "--validity-unit", "year"]
    )
    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    first_payload = json.loads(first.output)
    second_payload = json.loads(second.output)
    assert first_payload["status"] == "granted"
    assert second_payload["status"] == "noop_existing"
    for field in ("request_id", "ledger_bid", "wallet_bucket_bid", "expires_at"):
        assert second_payload[field] == first_payload[field]
    assert second_payload["request_id"] == "explicit-grant-request"
    assert second_payload["validity_value"] == 2
    assert second_payload["validity_unit"] == "month"
    assert CreditWallet.query.one().available_credits == Decimal(3)
    bucket = CreditWalletBucket.query.one()
    ledger = CreditLedgerEntry.query.one()
    assert bucket.effective_to == ledger.expires_at == datetime(2026, 3, 31, 12, 34, 56)
    assert ledger.metadata_json["validity_value"] == 2
    assert ledger.metadata_json["validity_unit"] == "month"


def test_billing_backfill_trial_plans_cli_grants_missing_trials_for_creators(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    monkeypatch.setattr(
        "flaskr.service.billing.trials._is_billing_enabled",
        lambda: True,
    )

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(
                product_bids=[
                    "bill-product-plan-trial",
                    "bill-product-plan-monthly",
                ]
            )
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-trial-missing",
            identify="creator-cli-trial-missing@example.com",
            email="creator-cli-trial-missing@example.com",
            is_creator=True,
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-trial-existing",
            identify="creator-cli-trial-existing@example.com",
            email="creator-cli-trial-existing@example.com",
            is_creator=True,
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-trial-paid",
            identify="creator-cli-trial-paid@example.com",
            email="creator-cli-trial-paid@example.com",
            is_creator=True,
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-non-creator",
            identify="creator-cli-non-creator@example.com",
            email="creator-cli-non-creator@example.com",
            is_creator=False,
        )
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-cli-trial-existing",
                creator_bid="creator-cli-trial-existing",
                product_bid=BILLING_TRIAL_PRODUCT_BID,
                status=BILLING_SUBSCRIPTION_STATUS_DRAFT,
                billing_provider="manual",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=now_utc() - timedelta(days=1),
                current_period_end_at=now_utc() + timedelta(days=14),
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={"trial_bootstrap": True},
            )
        )
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-cli-trial-paid",
                creator_bid="creator-cli-trial-paid",
                product_bid="bill-product-plan-monthly",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="stripe",
                provider_subscription_id="sub_provider_cli_trial_paid",
                provider_customer_id="cus_provider_cli_trial_paid",
                current_period_start_at=now_utc() - timedelta(days=1),
                current_period_end_at=now_utc() + timedelta(days=30),
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
            )
        )
        dao.db.session.commit()

    result = runner.invoke(args=["console", "billing", "backfill-trial-plans", "--all"])

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "completed"
    assert payload["creator_count"] == 3
    assert payload["granted_count"] == 1
    assert payload["skipped_count"] == 2

    records_by_bid = {item["creator_bid"]: item for item in payload["records"]}
    assert records_by_bid["creator-cli-trial-missing"]["status"] == "granted"
    assert records_by_bid["creator-cli-trial-existing"]["reason"] == (
        "trial_subscription_exists"
    )
    assert records_by_bid["creator-cli-trial-paid"]["reason"] == (
        "active_subscription_exists"
    )

    with billing_cli_db_app.app_context():
        granted_subscription = BillingSubscription.query.filter_by(
            creator_bid="creator-cli-trial-missing"
        ).one()
        granted_order = BillingOrder.query.filter_by(
            creator_bid="creator-cli-trial-missing"
        ).one()
        granted_wallet = CreditWallet.query.filter_by(
            creator_bid="creator-cli-trial-missing"
        ).one()

        assert granted_subscription.product_bid == BILLING_TRIAL_PRODUCT_BID
        assert granted_subscription.billing_provider == "manual"
        assert granted_order.product_bid == BILLING_TRIAL_PRODUCT_BID
        assert granted_order.payment_provider == "manual"
        assert granted_wallet.available_credits == Decimal("100.0000000000")
        assert (
            BillingSubscription.query.filter_by(
                creator_bid="creator-cli-non-creator"
            ).count()
            == 0
        )


def test_billing_backfill_authoring_permission_creators_dry_run_does_not_mutate(
    billing_cli_db_app: Flask,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(product_bids=[BILLING_TRIAL_PRODUCT_BID])
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="authoring-cli-dry-run",
            identify="authoring-cli-dry-run@example.com",
            email="authoring-cli-dry-run@example.com",
            is_creator=False,
        )
        _seed_billing_cli_course_auth(
            auth_bid="auth-authoring-cli-dry-run",
            user_bid="authoring-cli-dry-run",
            course_bid="course-authoring-cli-dry-run",
            auth_types=["edit"],
        )
        dao.db.session.commit()

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "backfill-authoring-permission-creators",
            "--all",
            "--dry-run",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "completed"
    assert payload["role_would_grant_count"] == 1
    assert payload["role_granted_count"] == 0
    assert payload["trial_granted_count"] == 0

    with billing_cli_db_app.app_context():
        user = UserEntity.query.filter_by(user_bid="authoring-cli-dry-run").one()
        assert user.is_creator == 0
        assert (
            BillingOrder.query.filter_by(creator_bid="authoring-cli-dry-run").count()
            == 0
        )


def test_billing_backfill_authoring_permission_creators_grants_roles_and_trials(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    monkeypatch.setattr(
        "flaskr.service.billing.trials._is_billing_enabled",
        lambda: True,
    )

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(product_bids=[BILLING_TRIAL_PRODUCT_BID])
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="authoring-cli-edit",
            identify="authoring-cli-edit@example.com",
            email="authoring-cli-edit@example.com",
            is_creator=False,
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="authoring-cli-publish",
            identify="authoring-cli-publish@example.com",
            email="authoring-cli-publish@example.com",
            is_creator=False,
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="authoring-cli-view",
            identify="authoring-cli-view@example.com",
            email="authoring-cli-view@example.com",
            is_creator=False,
        )
        _seed_billing_cli_course_auth(
            auth_bid="auth-authoring-cli-edit",
            user_bid="authoring-cli-edit",
            course_bid="course-authoring-cli",
            auth_types=["edit"],
        )
        _seed_billing_cli_course_auth(
            auth_bid="auth-authoring-cli-publish",
            user_bid="authoring-cli-publish",
            course_bid="course-authoring-cli",
            auth_types=["edit", "publish"],
        )
        _seed_billing_cli_course_auth(
            auth_bid="auth-authoring-cli-view",
            user_bid="authoring-cli-view",
            course_bid="course-authoring-cli",
            auth_types=["view"],
        )
        dao.db.session.commit()

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "backfill-authoring-permission-creators",
            "--all",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "completed"
    assert payload["role_granted_count"] == 2
    assert payload["role_skipped_count"] == 1
    assert payload["trial_granted_count"] == 2
    assert payload["trial_skipped_count"] == 1

    records_by_bid = {item["creator_bid"]: item for item in payload["records"]}
    assert records_by_bid["authoring-cli-view"]["role_reason"] == (
        "non_authoring_permission"
    )

    with billing_cli_db_app.app_context():
        edit_user = UserEntity.query.filter_by(user_bid="authoring-cli-edit").one()
        publish_user = UserEntity.query.filter_by(
            user_bid="authoring-cli-publish"
        ).one()
        view_user = UserEntity.query.filter_by(user_bid="authoring-cli-view").one()
        assert edit_user.is_creator == 1
        assert publish_user.is_creator == 1
        assert view_user.is_creator == 0
        assert (
            BillingOrder.query.filter_by(creator_bid="authoring-cli-edit").count() == 1
        )
        assert (
            BillingOrder.query.filter_by(creator_bid="authoring-cli-publish").count()
            == 1
        )
        assert (
            BillingOrder.query.filter_by(creator_bid="authoring-cli-view").count() == 0
        )


def test_billing_grant_plan_cli_waits_for_due_operator_grant(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from flaskr.service.billing import manual_plan_grants

    app = billing_cli_db_app
    identify = "scheduled-grant@example.com"
    dao.db.session.add_all(
        build_bill_products(product_bids=["bill-product-plan-monthly"])
    )
    _seed_billing_cli_user(
        app,
        user_bid="scheduled-grant",
        identify=identify,
        email=identify,
        is_creator=True,
    )
    dao.db.session.commit()
    monkeypatch.setattr(
        manual_plan_grants,
        "stage_credit_granted_notification_for_order",
        lambda *_args, **_kwargs: {},
    )
    monkeypatch.setattr(
        billing_cli_module,
        "stage_subscription_purchase_sms_for_paid_order",
        lambda *_args, **_kwargs: False,
    )
    for request_id in ("original", "queued"):
        grant = manual_plan_grants.grant_manual_plan_to_user(
            app,
            user_bid="scheduled-grant",
            product_bid="bill-product-plan-monthly",
            operator_user_bid="operator",
            request_id=request_id,
        )
    monkeypatch.setattr(
        billing_cli_module, "now_utc", lambda: grant.current_period_start_at
    )
    result = app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            identify,
            "--product-code",
            "creator-plan-monthly",
        ]
    )
    assert result.exit_code != 0
    assert "scheduled plan" in result.output
    assert BillingSubscription.query.count() == 1
    assert BillingOrder.query.count() == 2


def test_billing_grant_plan_cli_accepts_explicit_effective_to(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    expected_effective_to = "2030-05-01T12:30:00"

    monkeypatch.setattr(
        "flaskr.service.billing.cli.enqueue_subscription_purchase_sms",
        lambda _app, *, bill_order_bid: {
            "status": "enqueued",
            "bill_order_bid": bill_order_bid,
            "enqueued": True,
        },
    )

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(product_bids=["bill-product-plan-monthly"])
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-explicit-end",
            identify="creator-cli-explicit-end@example.com",
            email="creator-cli-explicit-end@example.com",
            is_creator=True,
        )
        dao.db.session.commit()

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "creator-cli-explicit-end@example.com",
            "--product-code",
            "creator-plan-monthly",
            "--effective-to",
            expected_effective_to,
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "granted"
    assert payload["current_period_end_at"] == expected_effective_to

    with billing_cli_db_app.app_context():
        order = BillingOrder.query.filter_by(
            creator_bid="creator-cli-explicit-end"
        ).one()
        subscription = BillingSubscription.query.filter_by(
            creator_bid="creator-cli-explicit-end"
        ).one()
        expire_event = BillingRenewalEvent.query.filter_by(
            subscription_bid=subscription.subscription_bid,
            event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
        ).one()

        assert subscription.current_period_end_at == datetime.fromisoformat(
            expected_effective_to
        )
        assert order.metadata_json["effective_to"] == expected_effective_to
        assert billing_notifications._resolve_notification_date_text(
            billing_cli_db_app,
            order,
        ).startswith("2030-05-01 12:30")
        assert expire_event.scheduled_at == datetime.fromisoformat(
            expected_effective_to
        )


def test_billing_grant_plan_cli_upgrades_active_manual_subscription(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    expected_effective_to = "2030-05-01T12:30:00"

    monkeypatch.setattr(
        "flaskr.service.billing.cli.enqueue_subscription_purchase_sms",
        lambda _app, *, bill_order_bid: {
            "status": "enqueued",
            "bill_order_bid": bill_order_bid,
            "enqueued": True,
        },
    )

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(
                product_bids=[
                    "bill-product-plan-trial",
                    "bill-product-plan-yearly-premium",
                ]
            )
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-trial-upgrade",
            identify="creator-cli-trial-upgrade@example.com",
            email="creator-cli-trial-upgrade@example.com",
            is_creator=True,
        )
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-cli-trial-upgrade",
                creator_bid="creator-cli-trial-upgrade",
                product_bid="bill-product-plan-trial",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="manual",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=now_utc() - timedelta(days=1),
                current_period_end_at=now_utc() + timedelta(days=14),
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={"trial_bootstrap": True},
            )
        )
        dao.db.session.commit()

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "creator-cli-trial-upgrade@example.com",
            "--product-code",
            "creator-plan-yearly-premium",
            "--effective-to",
            expected_effective_to,
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "granted"
    assert payload["current_period_end_at"] == expected_effective_to

    with billing_cli_db_app.app_context():
        order = BillingOrder.query.filter_by(
            creator_bid="creator-cli-trial-upgrade"
        ).one()
        subscription = BillingSubscription.query.filter_by(
            creator_bid="creator-cli-trial-upgrade"
        ).one()
        wallet = CreditWallet.query.filter_by(
            creator_bid="creator-cli-trial-upgrade"
        ).one()
        expire_event = BillingRenewalEvent.query.filter_by(
            subscription_bid=subscription.subscription_bid,
            event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
        ).one()

        assert (
            BillingSubscription.query.filter_by(
                creator_bid="creator-cli-trial-upgrade"
            ).count()
            == 1
        )
        assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
        assert order.subscription_bid == "sub-cli-trial-upgrade"
        assert order.metadata_json["effective_to"] == expected_effective_to
        assert order.metadata_json["applied_cycle_end_at"] == expected_effective_to
        assert subscription.subscription_bid == "sub-cli-trial-upgrade"
        assert subscription.product_bid == "bill-product-plan-yearly-premium"
        assert subscription.billing_provider == "manual"
        assert subscription.current_period_end_at == datetime.fromisoformat(
            expected_effective_to
        )
        assert wallet.available_credits == Decimal("22000.0000000000")
        assert billing_notifications._resolve_notification_date_text(
            billing_cli_db_app,
            order,
        ).startswith("2030-05-01 12:30")
        assert expire_event.scheduled_at == datetime.fromisoformat(
            expected_effective_to
        )


def test_billing_grant_plan_cli_returns_noop_for_same_active_plan_without_sms(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    def _unexpected_enqueue(app: Flask, *, bill_order_bid: str) -> dict[str, object]:
        _ = app
        message = f"unexpected enqueue for {bill_order_bid}"
        raise AssertionError(message)

    monkeypatch.setattr(
        "flaskr.service.billing.cli.enqueue_subscription_purchase_sms",
        _unexpected_enqueue,
    )

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(product_bids=["bill-product-plan-monthly"])
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-noop",
            identify="creator-cli-noop@example.com",
            email="creator-cli-noop@example.com",
            is_creator=True,
        )
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-cli-noop-1",
                creator_bid="creator-cli-noop",
                product_bid="bill-product-plan-monthly",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="stripe",
                provider_subscription_id="sub_provider_noop_1",
                provider_customer_id="cus_provider_noop_1",
                current_period_start_at=now_utc() - timedelta(days=1),
                current_period_end_at=now_utc() + timedelta(days=30),
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
            )
        )
        dao.db.session.commit()

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "creator-cli-noop@example.com",
            "--product-code",
            "creator-plan-monthly",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "noop_active"
    assert payload["bill_order_bid"] is None

    with billing_cli_db_app.app_context():
        assert BillingOrder.query.filter_by(creator_bid="creator-cli-noop").count() == 0


def test_billing_grant_plan_cli_rejects_when_provider_managed_subscription_exists(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    def _unexpected_enqueue(app: Flask, *, bill_order_bid: str) -> dict[str, object]:
        _ = app
        message = f"unexpected enqueue for {bill_order_bid}"
        raise AssertionError(message)

    monkeypatch.setattr(
        "flaskr.service.billing.cli.enqueue_subscription_purchase_sms",
        _unexpected_enqueue,
    )

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(
                product_bids=[
                    "bill-product-plan-monthly",
                    "bill-product-plan-yearly",
                ]
            )
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-email",
            identify="creator-cli-email@example.com",
            email="creator-cli-email@example.com",
            is_creator=True,
        )
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-cli-active-1",
                creator_bid="creator-cli-email",
                product_bid="bill-product-plan-monthly",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="stripe",
                provider_subscription_id="sub_provider_active_1",
                provider_customer_id="cus_provider_active_1",
                current_period_start_at=now_utc() - timedelta(days=1),
                current_period_end_at=now_utc() + timedelta(days=30),
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
            )
        )
        dao.db.session.commit()

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "CREATOR-CLI-EMAIL@example.com",
            "--product-bid",
            "bill-product-plan-yearly",
        ]
    )

    assert result.exit_code != 0
    assert "active provider-managed subscription" in result.output

    with billing_cli_db_app.app_context():
        assert (
            BillingOrder.query.filter_by(creator_bid="creator-cli-email").count() == 0
        )


def test_billing_grant_plan_cli_upgrades_active_pingxx_subscription(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    monkeypatch.setattr(
        "flaskr.service.billing.cli.enqueue_subscription_purchase_sms",
        lambda _app, *, bill_order_bid: {
            "status": "enqueued",
            "bill_order_bid": bill_order_bid,
            "enqueued": True,
        },
    )

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(
            build_bill_products(
                product_bids=[
                    "bill-product-plan-monthly",
                    "bill-product-plan-yearly",
                ]
            )
        )
        _seed_billing_cli_user(
            billing_cli_db_app,
            user_bid="creator-cli-pingxx-upgrade",
            identify="creator-cli-pingxx-upgrade@example.com",
            email="creator-cli-pingxx-upgrade@example.com",
            is_creator=True,
        )
        dao.db.session.add(
            BillingSubscription(
                subscription_bid="sub-cli-pingxx-upgrade",
                creator_bid="creator-cli-pingxx-upgrade",
                product_bid="bill-product-plan-monthly",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="Pingxx",
                provider_subscription_id="",
                provider_customer_id="pingxx-customer-cli-upgrade",
                current_period_start_at=now_utc() - timedelta(days=1),
                current_period_end_at=now_utc() + timedelta(days=30),
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
            )
        )
        dao.db.session.commit()

    result = runner.invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "creator-cli-pingxx-upgrade@example.com",
            "--product-bid",
            "bill-product-plan-yearly",
        ]
    )

    payload = json.loads(result.output)
    assert result.exit_code == 0
    assert payload["status"] == "granted"
    assert payload["product_bid"] == "bill-product-plan-yearly"

    with billing_cli_db_app.app_context():
        order = BillingOrder.query.filter_by(
            creator_bid="creator-cli-pingxx-upgrade"
        ).one()
        subscription = BillingSubscription.query.filter_by(
            creator_bid="creator-cli-pingxx-upgrade"
        ).one()

        assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
        assert order.payment_provider == "manual"
        assert subscription.product_bid == "bill-product-plan-yearly"
        assert subscription.billing_provider == "Pingxx"


def test_billing_seed_bootstrap_data_cli_is_idempotent(
    billing_cli_db_app: Flask,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    first_result = runner.invoke(args=["console", "billing", "seed-bootstrap-data"])
    with billing_cli_db_app.app_context():
        request = (
            CreditUsageRate.shared_query()
            .filter_by(billing_metric=BILLING_METRIC_TTS_REQUEST_COUNT)
            .one()
        )
        assert request.status == CREDIT_USAGE_RATE_STATUS_INACTIVE
        # Simulate an older site with an active, deliberately free request.
        request.status = CREDIT_USAGE_RATE_STATUS_ACTIVE
        request.effective_to = datetime(2027, 1, 1)
        # A custom ID can already occupy a seed's versioned key.
        custom = (
            CreditUsageRate.shared_query()
            .filter_by(billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS)
            .one()
        )
        custom.rate_bid = "custom-input"
        custom.credits_per_unit = Decimal(4)
        dao.db.session.commit()
    second_result = runner.invoke(args=["console", "billing", "seed-bootstrap-data"])

    first_payload = json.loads(first_result.output)
    second_payload = json.loads(second_result.output)

    assert first_result.exit_code == 0
    assert second_result.exit_code == 0
    assert first_payload["rates"]["inserted"] == len(CREDIT_USAGE_RATE_SEEDS)
    assert first_payload["configs"]["inserted"] == len(BILL_SYS_CONFIG_SEEDS)
    assert second_payload["rates"]["updated"] == 0
    assert second_payload["rates"]["inserted"] == 0
    assert second_payload["configs"]["updated"] == len(BILL_SYS_CONFIG_SEEDS)
    assert second_payload["products"]["count"] == 0

    with billing_cli_db_app.app_context():
        assert CreditUsageRate.query.count() == len(CREDIT_USAGE_RATE_SEEDS)
        request = (
            CreditUsageRate.shared_query()
            .filter_by(billing_metric=BILLING_METRIC_TTS_REQUEST_COUNT)
            .one()
        )
        assert request.status == CREDIT_USAGE_RATE_STATUS_ACTIVE
        assert request.effective_to == datetime(2027, 1, 1)
        assert (
            CreditUsageRate.shared_query()
            .filter_by(rate_bid="custom-input")
            .one()
            .credits_per_unit
            == 4
        )
        assert Config.query.count() == len(BILL_SYS_CONFIG_SEEDS)


@pytest.fixture
def rate_coverage_app(
    billing_cli_db_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> Flask:
    # Isolate coverage checks from slots configured by the local environment.
    monkeypatch.setattr("flaskr.api.llm.model_selection._slot_config", lambda _key: "")
    return billing_cli_db_app


@pytest.mark.parametrize(
    ("preview_price", "configured", "shared_free", "reason"),
    [
        (1, False, False, "missing"),
        (0, False, False, "missing"),
        (0, False, True, None),
        (None, True, False, "missing"),
        (None, True, True, None),
        (1, True, True, "zero"),
    ],
)
def test_check_rate_coverage_checks_all_three_model_prices(
    rate_coverage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    preview_price: int | None,
    configured: bool,
    shared_free: bool,
    reason: str | None,
) -> None:
    metrics = [
        BILLING_METRIC_LLM_INPUT_TOKENS,
        BILLING_METRIC_LLM_CACHE_TOKENS,
        BILLING_METRIC_LLM_OUTPUT_TOKENS,
    ]
    model = "openai/audit"
    install_llm_routes(monkeypatch, {model: ("openai", "audit")}, exclusive=True)
    if configured:
        monkeypatch.setattr(
            "flaskr.api.llm.model_selection._slot_config",
            lambda key: model if key == "LLM_MODEL_1_ID" else "",
        )
    with unit_of_work():
        if preview_price is not None:
            for metric in metrics:
                dao.db.session.add(
                    CreditUsageRate(
                        rate_bid=f"preview-{metric}",
                        usage_type=BILL_USAGE_TYPE_LLM,
                        provider="openai",
                        model=model,
                        usage_scene=BILL_USAGE_SCENE_PREVIEW,
                        billing_metric=metric,
                        credits_per_unit=Decimal(preview_price),
                        effective_from=now_utc() - timedelta(days=1),
                    )
                )
        if shared_free:
            dao.db.session.add_all(
                CreditUsageRate(**asdict(seed)) for seed in CREDIT_USAGE_RATE_SEEDS
            )

    result = rate_coverage_app.test_cli_runner().invoke(
        args=["console", "billing", "check-rate-coverage"]
    )
    assert result.exit_code == int(reason is not None), result.output
    assert json.loads(result.output)["gaps"] == [
        {
            "usage_type": BILL_USAGE_TYPE_LLM,
            "provider": "openai",
            "model": model,
            "billing_metric": metric,
            "reason": reason,
        }
        for metric in metrics
        if reason
    ]


@pytest.mark.parametrize("gap", ["missing", "zero", None])
def test_check_rate_coverage_checks_effective_prices_without_writing(
    rate_coverage_app: Flask, gap: str | None
) -> None:
    runner = rate_coverage_app.test_cli_runner()
    now = now_utc()
    llm = {
        "usage_scene": BILL_USAGE_SCENE_PREVIEW,
        "usage_type": BILL_USAGE_TYPE_LLM,
        "provider": "openai",
        "model": "gpt-audit",
        "billing_metric": BILLING_METRIC_LLM_INPUT_TOKENS,
    }
    tts = {
        "usage_scene": BILL_USAGE_SCENE_DEBUG,
        "usage_type": BILL_USAGE_TYPE_TTS,
        "provider": "voice",
        "model": "speech",
        "billing_metric": BILLING_METRIC_TTS_REQUEST_COUNT,
    }
    with unit_of_work():
        for key in (llm, tts):
            dao.db.session.add(
                CreditUsageRate(
                    **key,
                    rate_bid=f"old-{key['model']}",
                    credits_per_unit=Decimal(1),
                    effective_from=now - timedelta(days=1),
                )
            )
        dao.db.session.add(
            CreditUsageRate(
                **{**llm, "model": "expired"},
                rate_bid="expired",
                credits_per_unit=Decimal(1),
                effective_from=now - timedelta(days=2),
                effective_to=now - timedelta(days=1),
            )
        )
        if gap != "missing":
            for seed in CREDIT_USAGE_RATE_SEEDS:
                rate = CreditUsageRate(**asdict(seed))
                if (
                    seed.billing_metric == BILLING_METRIC_TTS_REQUEST_COUNT
                    and gap == "zero"
                ):
                    # An active free request can also mask a paid character price.
                    rate.status = CREDIT_USAGE_RATE_STATUS_ACTIVE
                if gap is None and seed.billing_metric == llm["billing_metric"]:
                    # A positive wildcard price can round to zero for one probe.
                    rate.credits_per_unit = Decimal("0.0000000001")
                dao.db.session.add(rate)
        if gap is None:
            dao.db.session.add(
                CreditUsageRate(
                    rate_bid="prod-voice-chars",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    usage_scene=BILL_USAGE_SCENE_PROD,
                    provider=tts["provider"],
                    model=tts["model"],
                    billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                    credits_per_unit=Decimal("0.1"),
                    effective_from=now - timedelta(hours=1),
                )
            )

    def snapshot() -> list[object]:
        return (
            dao.db.session.query(CreditUsageRate.__table__)
            .order_by(CreditUsageRate.id)
            .all()
        )

    before = snapshot()
    result = runner.invoke(args=["console", "billing", "check-rate-coverage"])
    assert result.exit_code == int(gap is not None), result.output
    gaps = json.loads(result.output)["gaps"]
    for key in (llm, tts):
        key.pop("usage_scene")
    expected = [{**key, "reason": gap} for key in (llm, tts)] if gap else []
    assert sorted(gaps, key=lambda item: item["usage_type"]) == expected
    assert snapshot() == before
    assert CreditLedgerEntry.query.count() == 0
    assert BillUsageRecord.query.count() == 0


@pytest.mark.parametrize(
    ("usage_type", "metric"),
    [
        (BILL_USAGE_TYPE_TTS, BILLING_METRIC_TTS_OUTPUT_CHARS),
        (BILL_USAGE_TYPE_LLM, BILLING_METRIC_LLM_INPUT_TOKENS),
    ],
)
def test_check_rate_coverage_checks_intersecting_wildcards(
    rate_coverage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    usage_type: int,
    metric: int,
) -> None:
    if usage_type == BILL_USAGE_TYPE_LLM:
        install_llm_routes(
            monkeypatch,
            {
                "special": ("direct", "special"),
                "voice/special": ("voice", "special"),
                "covered/special": ("covered", "special"),
            },
            exclusive=True,
        )
    preview, prod = BILL_USAGE_SCENE_PREVIEW, BILL_USAGE_SCENE_PROD
    with unit_of_work():
        for i, (scene, provider, model, price) in enumerate(
            [
                (preview, "*", "special", 1),
                (prod, "*", "special", 1),
                (prod, "voice", "*", 0),
                # A more specific positive rate still wins at this intersection.
                (prod, "covered", "*", 0),
                (prod, "covered", "special", 1),
            ]
        ):
            dao.db.session.add(
                CreditUsageRate(
                    rate_bid=f"price-{i}",
                    usage_type=usage_type,
                    billing_metric=metric,
                    provider=provider,
                    model=model,
                    usage_scene=scene,
                    credits_per_unit=Decimal(price),
                    effective_from=now_utc() - timedelta(hours=1),
                )
            )

    result = rate_coverage_app.test_cli_runner().invoke(
        args=["console", "billing", "check-rate-coverage"]
    )
    assert result.exit_code == 1, result.output
    assert json.loads(result.output)["gaps"] == [
        {
            "usage_type": usage_type,
            "provider": "voice",
            "model": "special",
            "billing_metric": metric,
            "reason": "zero",
        }
    ]


@pytest.mark.parametrize(
    ("provider_default", "exact_alias"),
    [(False, False), (True, False), (False, True)],
)
def test_check_rate_coverage_quotes_the_configured_model_alias(
    rate_coverage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    provider_default: bool,
    exact_alias: bool,
) -> None:
    install_llm_routes(
        monkeypatch,
        {
            "qwen/qwen-max": ("dashscope", "qwen-max"),
            "dashscope/qwen-max": ("dashscope", "qwen-max"),
            "dashscope/qwen/qwen-max": ("dashscope", "qwen/qwen-max"),
        },
        exclusive=True,
    )
    monkeypatch.setattr(
        "flaskr.api.llm.model_selection._slot_config",
        lambda key: "qwen/qwen-max" if key == "LLM_MODEL_1_ID" else "",
    )
    prices = [
        (BILL_USAGE_SCENE_PREVIEW, "*", "qwen/qwen-max", 1),
        (BILL_USAGE_SCENE_PROD, "*", "qwen/qwen-max", 0),
        (BILL_USAGE_SCENE_PROD, "dashscope", "qwen-max", 1),
    ]
    if exact_alias:
        # A second provider prefix would pick the full alias instead of the
        # free short name selected by the configured route.
        prices = [
            (BILL_USAGE_SCENE_PREVIEW, "dashscope", "qwen/qwen-max", 1),
            (BILL_USAGE_SCENE_PROD, "dashscope", "qwen/qwen-max", 1),
            (BILL_USAGE_SCENE_PROD, "dashscope", "qwen-max", 0),
        ]
    if provider_default:
        # The same alias can also appear via a wildcard intersection.
        prices.append((BILL_USAGE_SCENE_PROD, "dashscope", "*", 0))
    with unit_of_work():
        for seed in CREDIT_USAGE_RATE_SEEDS:
            if seed.billing_metric in (
                BILLING_METRIC_LLM_CACHE_TOKENS,
                BILLING_METRIC_LLM_OUTPUT_TOKENS,
            ):
                dao.db.session.add(CreditUsageRate(**asdict(seed)))
        for i, (scene, provider, model, price) in enumerate(prices):
            dao.db.session.add(
                CreditUsageRate(
                    rate_bid=f"price-{i}",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    provider=provider,
                    model=model,
                    usage_scene=scene,
                    credits_per_unit=Decimal(price),
                    effective_from=now_utc() - timedelta(hours=1),
                )
            )

    result = rate_coverage_app.test_cli_runner().invoke(
        args=["console", "billing", "check-rate-coverage"]
    )
    assert result.exit_code == int(exact_alias), result.output
    gaps = json.loads(result.output)["gaps"]
    if exact_alias:
        assert [(gap["provider"], gap["model"], gap["reason"]) for gap in gaps] == [
            ("dashscope", "qwen/qwen-max", "zero")
        ]
    else:
        assert not gaps


def test_check_rate_coverage_detects_free_request_masking_paid_characters(
    rate_coverage_app: Flask,
) -> None:
    speech = next(
        row
        for row in CREDIT_USAGE_RATE_SEEDS
        if row.billing_metric == BILLING_METRIC_TTS_REQUEST_COUNT
    )
    change = datetime(2026, 5, 1)
    with unit_of_work():
        request = CreditUsageRate(**asdict(speech))
        request.status = CREDIT_USAGE_RATE_STATUS_ACTIVE
        request.effective_to = change
        dao.db.session.add_all(
            [
                request,
                CreditUsageRate(
                    rate_bid="paid-speech",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    provider="voice",
                    model="speech",
                    usage_scene=BILL_USAGE_SCENE_PROD,
                    billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                    credits_per_unit=Decimal(2),
                    effective_from=change - timedelta(days=2),
                ),
            ]
        )
    runner = rate_coverage_app.test_cli_runner()
    args = ["console", "billing", "check-rate-coverage", "--at"]
    before = runner.invoke(args=[*args, "2026-04-30T23:59:59Z"])
    after = runner.invoke(args=[*args, "2026-05-01T00:00:00Z"])
    assert before.exit_code == 1, before.output
    assert json.loads(before.output)["gaps"] == [
        {
            "usage_type": BILL_USAGE_TYPE_TTS,
            "provider": "voice",
            "model": "speech",
            "billing_metric": BILLING_METRIC_TTS_OUTPUT_CHARS,
            "reason": "zero",
        }
    ]
    assert after.exit_code == 0, after.output
    assert json.loads(after.output)["gaps"] == []


def test_billing_seed_sample_exception_orders_cli_is_idempotent(
    billing_cli_db_app: Flask,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    with billing_cli_db_app.app_context():
        dao.db.session.add_all(build_bill_products())
        dao.db.session.commit()

    first_result = runner.invoke(
        args=["console", "billing", "seed-sample-exception-orders"]
    )
    second_result = runner.invoke(
        args=["console", "billing", "seed-sample-exception-orders"]
    )

    first_payload = json.loads(first_result.output)
    second_payload = json.loads(second_result.output)

    assert first_result.exit_code == 0
    assert second_result.exit_code == 0
    assert first_payload["creators"]["inserted"] == 3
    assert first_payload["subscriptions"]["inserted"] == 3
    assert first_payload["renewal_events"]["inserted"] == 2
    assert first_payload["orders"]["inserted"] == 3
    assert second_payload["creators"]["updated"] == 3
    assert second_payload["subscriptions"]["updated"] == 3
    assert second_payload["renewal_events"]["updated"] == 2
    assert second_payload["orders"]["updated"] == 3

    with billing_cli_db_app.app_context():
        orders = (
            BillingOrder.query.filter(
                BillingOrder.bill_order_bid.in_(
                    [
                        "billing-debug-order-failed",
                        "billing-debug-order-pending",
                        "billing-debug-order-timeout",
                    ]
                )
            )
            .order_by(BillingOrder.bill_order_bid.asc())
            .all()
        )
        assert [order.status for order in orders] == [
            BILLING_ORDER_STATUS_FAILED,
            BILLING_ORDER_STATUS_PENDING,
            BILLING_ORDER_STATUS_TIMEOUT,
        ]
        timeout_creator = UserEntity.query.filter_by(
            user_bid="billing-debug-creator-timeout"
        ).one()
        assert timeout_creator.nickname == ""
        assert (
            BillingSubscription.query.filter(
                BillingSubscription.subscription_bid.in_(
                    [
                        "billing-debug-subscription-failed",
                        "billing-debug-subscription-pending",
                        "billing-debug-subscription-paused",
                    ]
                )
            ).count()
            == 3
        )


def test_billing_seed_sample_focus_teachers_cli_is_idempotent(
    billing_cli_db_app: Flask,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()

    first_result = runner.invoke(
        args=["console", "billing", "seed-sample-focus-teachers"]
    )
    second_result = runner.invoke(
        args=["console", "billing", "seed-sample-focus-teachers"]
    )

    first_payload = json.loads(first_result.output)
    second_payload = json.loads(second_result.output)

    assert first_result.exit_code == 0
    assert second_result.exit_code == 0
    assert first_payload["creators"]["inserted"] == 4
    assert first_payload["usage_metrics"]["inserted"] == 14
    assert second_payload["creators"]["updated"] == 4
    assert second_payload["usage_metrics"]["updated"] == 14

    with billing_cli_db_app.app_context():
        metrics = (
            BillingDailyUsageMetric.query.filter(
                BillingDailyUsageMetric.daily_usage_metric_bid.like("billing-focus-%")
            )
            .order_by(BillingDailyUsageMetric.daily_usage_metric_bid.asc())
            .all()
        )
        assert len(metrics) == 14
        assert {row.usage_scene for row in metrics} == {
            BILL_USAGE_SCENE_PROD,
            BILL_USAGE_SCENE_DEBUG,
            BILL_USAGE_SCENE_PREVIEW,
        }
        assert (
            UserEntity.query.filter(
                UserEntity.user_bid.in_(
                    [
                        "billing-focus-creator-growth",
                        "billing-focus-creator-debug",
                        "billing-focus-creator-steady",
                        "billing-focus-creator-recent",
                    ]
                )
            ).count()
            == 4
        )


def test_billing_upsert_product_cli_allows_manual_custom_product_values(
    billing_cli_db_app: Flask,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    base_args = [
        "console",
        "billing",
        "upsert-product",
        "--product-bid",
        "bill-product-custom-cli",
        "--product-code",
        "creator-custom-cli",
        "--product-type",
        "custom",
        "--billing-mode",
        "manual",
        "--billing-interval",
        "none",
        "--billing-interval-count",
        "0",
        "--display-name-i18n-key",
        "module.billing.catalog.custom.cli.title",
        "--description-i18n-key",
        "module.billing.catalog.custom.cli.description",
        "--currency",
        "usd",
        "--price-amount",
        "2599",
        "--credit-amount",
        "42.5000000000",
        "--allocation-interval",
        "manual",
        "--auto-renew-enabled",
        "0",
        "--status",
        "active",
        "--sort-order",
        "120",
        "--entitlement-json",
        '{"support_tier":"priority"}',
        "--metadata-json",
        '{"badge":"launch"}',
    ]

    first_result = runner.invoke(args=base_args)
    second_result = runner.invoke(
        args=[
            *base_args[:-2],
            "--metadata-json",
            '{"badge":"updated","segment":"enterprise"}',
        ]
    )

    first_payload = json.loads(first_result.output)
    second_payload = json.loads(second_result.output)

    assert first_result.exit_code == 0
    assert second_result.exit_code == 0
    assert first_payload["created"] is True
    assert second_payload["created"] is False
    assert second_payload["product_bid"] == "bill-product-custom-cli"

    with billing_cli_db_app.app_context():
        product = BillingProduct.query.filter_by(
            product_bid="bill-product-custom-cli"
        ).one()
        assert product.product_code == "creator-custom-cli"
        assert product.currency == "USD"
        assert product.price_amount == 2599
        assert str(product.credit_amount) == "42.5000000000"
        assert product.metadata_json == {
            "badge": "updated",
            "segment": "enterprise",
        }
        assert product.entitlement_payload == {"support_tier": "priority"}


def test_billing_provider_price_cli_binds_lists_and_retires_mapping(
    billing_cli_db_app: Flask,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    product_args = [
        "console",
        "billing",
        "upsert-product",
        "--product-bid",
        "bill-product-provider-price-cli",
        "--product-code",
        "creator-global-growth-monthly",
        "--product-type",
        "plan",
        "--billing-mode",
        "recurring",
        "--billing-interval",
        "month",
        "--billing-interval-count",
        "1",
        "--display-name-i18n-key",
        "module.billing.catalog.growth.title",
        "--description-i18n-key",
        "module.billing.catalog.growth.description",
        "--currency",
        "usd",
        "--price-amount",
        "5900",
        "--credit-amount",
        "1000",
        "--allocation-interval",
        "per_cycle",
        "--auto-renew-enabled",
        "1",
        "--status",
        "active",
        "--sort-order",
        "20",
        "--entitlement-json",
        "{}",
        "--metadata-json",
        '{"plan_tier":"growth"}',
    ]
    bind_args = [
        "console",
        "billing",
        "provider-price",
        "bind",
        "--product-bid",
        "bill-product-provider-price-cli",
        "--provider-account-id",
        "acct_test",
        "--provider-product-id",
        "prod_growth",
        "--provider-price-id",
        "price_growth_month_cli",
        "--testmode",
        "--metadata-json",
        '{"operator":"qa"}',
    ]

    seed_result = runner.invoke(args=product_args)
    first_bind = runner.invoke(args=bind_args)
    second_bind = runner.invoke(args=bind_args)
    list_result = runner.invoke(
        args=[
            "console",
            "billing",
            "provider-price",
            "list",
            "--product-bid",
            "bill-product-provider-price-cli",
        ]
    )
    live_list_result = runner.invoke(
        args=[
            "console",
            "billing",
            "provider-price",
            "list",
            "--product-bid",
            "bill-product-provider-price-cli",
            "--mode",
            "live",
        ]
    )

    assert seed_result.exit_code == 0
    assert first_bind.exit_code == 0
    assert second_bind.exit_code == 0
    assert list_result.exit_code == 0
    assert live_list_result.exit_code == 0

    first_payload = json.loads(first_bind.output)
    second_payload = json.loads(second_bind.output)
    list_payload = json.loads(list_result.output)
    provider_price_bid = first_payload["mapping"]["provider_price_bid"]

    assert first_payload["created"] is True
    assert first_payload["mapping"]["metadata"] == {"operator": "qa"}
    assert second_payload["created"] is False
    assert second_payload["mapping"]["provider_price_bid"] == provider_price_bid
    assert second_payload["mapping"]["metadata"] == {"operator": "qa"}
    assert list_payload["count"] == 1
    assert list_payload["items"][0]["metadata"] == {"operator": "qa"}
    assert json.loads(live_list_result.output)["count"] == 0
    assert "sk_test" not in list_result.output

    inspect_result = runner.invoke(
        args=[
            "console",
            "billing",
            "provider-price",
            "inspect",
            "--provider-price-bid",
            provider_price_bid,
        ]
    )
    retire_result = runner.invoke(
        args=[
            "console",
            "billing",
            "provider-price",
            "retire",
            "--provider-price-bid",
            provider_price_bid,
        ]
    )

    assert inspect_result.exit_code == 0
    assert retire_result.exit_code == 0
    assert json.loads(inspect_result.output)["mapping"]["metadata"] == {
        "operator": "qa"
    }
    assert json.loads(retire_result.output)["mapping"]["status_label"] == "retired"
    assert json.loads(retire_result.output)["mapping"]["metadata"] == {"operator": "qa"}

    with billing_cli_db_app.app_context():
        mapping = BillingProductProviderPrice.query.filter_by(
            provider_price_bid=provider_price_bid
        ).one()
        assert mapping.provider_price_id == "price_growth_month_cli"
        assert mapping.retired_at is not None


@pytest.mark.parametrize("command", ["validate", "activate"])
def test_billing_provider_price_cli_invalid_validation_exits_nonzero(
    billing_cli_runner: object,
    monkeypatch: object,
    command: str,
) -> None:
    def _invalid_payload(provider_price_bid: str) -> dict[str, object]:
        assert provider_price_bid == "provider-price-invalid"
        return {"status": "invalid", "validation": {"valid": False}}

    target_name = (
        "validate_cli_provider_price_mapping"
        if command == "validate"
        else "activate_cli_provider_price_mapping"
    )
    monkeypatch.setattr(billing_cli_module, target_name, _invalid_payload)

    result = billing_cli_runner.invoke(
        args=[
            "console",
            "billing",
            "provider-price",
            command,
            "--provider-price-bid",
            "provider-price-invalid",
        ]
    )

    assert result.exit_code == 1
    assert json.loads(result.output)["status"] == "invalid"


def test_billing_grant_credits_cli_documents_custom_duration_options(
    billing_cli_db_app: Flask,
) -> None:
    runner = billing_cli_db_app.test_cli_runner()
    result = runner.invoke(args=["console", "billing", "grant-credits", "--help"])
    assert result.exit_code == 0
    assert "--validity-value" in result.output
    assert "--validity-unit [day|month|year]" in result.output
    assert "--validity-preset" not in result.output
    assert "align_subscription" not in result.output

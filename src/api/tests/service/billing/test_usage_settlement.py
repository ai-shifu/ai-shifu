"""Verify usage settlement behavior."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from flask import Flask
from flaskr import dao
from flaskr.dao.uow import unit_of_work
from flaskr.service.billing.charges import (
    build_usage_metric_charges,
    resolve_credit_multiplier_label,
)
from flaskr.service.billing.consts import (
    BILLING_METRIC_LLM_CACHE_TOKENS,
    BILLING_METRIC_LLM_INPUT_TOKENS,
    BILLING_METRIC_LLM_OUTPUT_TOKENS,
    BILLING_METRIC_TTS_INPUT_CHARS,
    BILLING_METRIC_TTS_OUTPUT_CHARS,
    BILLING_METRIC_TTS_REQUEST_COUNT,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    CREDIT_BUCKET_CATEGORY_FREE,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
    CREDIT_BUCKET_CATEGORY_TOPUP,
    CREDIT_BUCKET_STATUS_ACTIVE,
    CREDIT_BUCKET_STATUS_EXHAUSTED,
    CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
    CREDIT_ROUNDING_MODE_CEIL,
    CREDIT_SOURCE_TYPE_MANUAL,
    CREDIT_SOURCE_TYPE_USAGE,
    CREDIT_USAGE_RATE_SEEDS,
    CREDIT_USAGE_RATE_STATUS_ACTIVE,
    CREDIT_USAGE_RATE_STATUS_INACTIVE,
)
from flaskr.service.billing.daily_aggregates import aggregate_daily_usage_metrics
from flaskr.service.billing.models import (
    BillingDailyUsageMetric,
    BillingSubscription,
    CreditLedgerEntry,
    CreditUsageRate,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.billing.settlement import (
    backfill_bill_usage_settlement,
    replay_bill_usage_settlement,
    settle_bill_usage,
)
from flaskr.service.billing.wallets import persist_credit_wallet_snapshot
from flaskr.service.metering import UsageContext, record_llm_usage, record_tts_usage
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_LEGACY_DEBUG,
    BILL_USAGE_SCENE_PREVIEW,
    BILL_USAGE_SCENE_PROD,
    BILL_USAGE_SCENE_TRYOUT,
    BILL_USAGE_TYPE_LLM,
    BILL_USAGE_TYPE_TTS,
    USAGE_SCENE_NAMES,
)
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.shifu.models import DraftShifu

from tests.common.fixtures.llm_routes import install_llm_routes

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def billing_settlement_app() -> Iterator[Flask]:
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
    with app.app_context():
        dao.db.create_all()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def _create_wallet(creator_bid: str, available_credits: str) -> CreditWallet:
    return CreditWallet(
        wallet_bid=f"wallet-{creator_bid}",
        creator_bid=creator_bid,
        available_credits=Decimal(available_credits),
        reserved_credits=Decimal(0),
        lifetime_granted_credits=Decimal("100.0000000000"),
        lifetime_consumed_credits=Decimal(0),
        last_settled_usage_id=0,
        version=0,
    )


def _create_bucket(
    *,
    creator_bid: str,
    wallet_bid: str,
    bucket_bid: str,
    category: int,
    priority: int,
    available_credits: str,
    effective_to: datetime | None = None,
    created_at: datetime | None = None,
) -> CreditWalletBucket:
    bucket_created_at = created_at or datetime(2026, 1, 1, 0, 0, 0)
    return CreditWalletBucket(
        wallet_bucket_bid=bucket_bid,
        wallet_bid=wallet_bid,
        creator_bid=creator_bid,
        bucket_category=category,
        source_type=0,
        source_bid=f"source-{bucket_bid}",
        priority=priority,
        original_credits=Decimal(available_credits),
        available_credits=Decimal(available_credits),
        reserved_credits=Decimal(0),
        consumed_credits=Decimal(0),
        expired_credits=Decimal(0),
        effective_from=datetime(2026, 1, 1, 0, 0, 0),
        effective_to=effective_to,
        status=CREDIT_BUCKET_STATUS_ACTIVE,
        metadata_json={},
        created_at=bucket_created_at,
        updated_at=bucket_created_at,
    )


def _create_active_subscription(creator_bid: str) -> BillingSubscription:
    return BillingSubscription(
        subscription_bid=f"subscription-{creator_bid}",
        creator_bid=creator_bid,
        product_bid="bill-product-plan-monthly",
        status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
        billing_provider="manual",
        provider_subscription_id="",
        provider_customer_id="",
        current_period_start_at=datetime(2026, 4, 1, 0, 0, 0),
        current_period_end_at=datetime(2026, 5, 1, 0, 0, 0),
        cancel_at_period_end=0,
        next_product_bid="",
        metadata_json={},
    )


def _create_rate(
    *,
    rate_bid: str,
    usage_type: int,
    billing_metric: int,
    credits_per_unit: str,
    provider: str = "*",
    model: str = "*",
    usage_scene: int = BILL_USAGE_SCENE_PROD,
    unit_size: int = 1000,
) -> CreditUsageRate:
    return CreditUsageRate(
        rate_bid=rate_bid,
        usage_type=usage_type,
        provider=provider,
        model=model,
        usage_scene=usage_scene,
        billing_metric=billing_metric,
        unit_size=unit_size,
        credits_per_unit=Decimal(credits_per_unit),
        rounding_mode=CREDIT_ROUNDING_MODE_CEIL,
        effective_from=datetime(2026, 1, 1, 0, 0, 0),
        effective_to=None,
        status=CREDIT_USAGE_RATE_STATUS_ACTIVE,
    )


def _create_usage(
    *,
    usage_bid: str,
    usage_type: int,
    provider: str,
    model: str,
    input_value: int,
    input_cache: int,
    output: int,
    total: int,
    usage_scene: int = BILL_USAGE_SCENE_PROD,
    record_level: int = 0,
    billable: int = 1,
    user_bid: str = "learner-1",
    shifu_bid: str = "shifu-1",
) -> BillUsageRecord:
    return BillUsageRecord(
        usage_bid=usage_bid,
        parent_usage_bid="",
        user_bid=user_bid,
        shifu_bid=shifu_bid,
        outline_item_bid="",
        progress_record_bid="",
        generated_block_bid="",
        audio_bid="",
        request_id=f"req-{usage_bid}",
        trace_id=f"trace-{usage_bid}",
        usage_type=usage_type,
        record_level=record_level,
        usage_scene=usage_scene,
        provider=provider,
        model=model,
        is_stream=0,
        input=input_value,
        input_cache=input_cache,
        output=output,
        total=total,
        word_count=output,
        duration_ms=1000,
        latency_ms=100,
        segment_index=0,
        segment_count=0,
        billable=billable,
        status=0,
        error_message="",
        extra={},
        created_at=datetime(2026, 4, 8, 12, 0, 0),
        updated_at=datetime(2026, 4, 8, 12, 0, 0),
    )


@pytest.mark.parametrize("scene", USAGE_SCENE_NAMES)
def test_settle_usage_charges_course_owner_in_every_scene(
    billing_settlement_app: Flask,
    scene: int,
) -> None:
    owner_bid = "owner-preview-settlement"
    collaborator_bid = "collaborator-preview-settlement"
    shifu_bid = "shifu-preview-settlement"

    with billing_settlement_app.app_context():
        owner_wallet = _create_wallet(owner_bid, "5.0000000000")
        collaborator_wallet = _create_wallet(collaborator_bid, "5.0000000000")
        dao.db.session.add_all(
            [
                DraftShifu(
                    shifu_bid=shifu_bid,
                    created_user_bid=owner_bid,
                ),
                owner_wallet,
                collaborator_wallet,
                _create_bucket(
                    creator_bid=owner_bid,
                    wallet_bid=owner_wallet.wallet_bid,
                    bucket_bid="bucket-preview-owner",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="5.0000000000",
                ),
                _create_bucket(
                    creator_bid=collaborator_bid,
                    wallet_bid=collaborator_wallet.wallet_bid,
                    bucket_bid="bucket-preview-collaborator",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="5.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-preview-owner-settlement",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_usage(
                    usage_bid="usage-preview-owner-settlement",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-preview",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                    usage_scene=scene,
                    user_bid=collaborator_bid,
                    shifu_bid=shifu_bid,
                ),
            ]
        )
        dao.db.session.commit()

        payload = settle_bill_usage(
            billing_settlement_app,
            usage_bid="usage-preview-owner-settlement",
        )

        owner_wallet = CreditWallet.query.filter_by(creator_bid=owner_bid).one()
        collaborator_wallet = CreditWallet.query.filter_by(
            creator_bid=collaborator_bid
        ).one()
        entry = CreditLedgerEntry.query.filter_by(
            source_bid="usage-preview-owner-settlement"
        ).one()
        usage = BillUsageRecord.query.filter_by(
            usage_bid="usage-preview-owner-settlement"
        ).one()

        assert payload["status"] == "settled"
        assert payload["creator_bid"] == owner_bid
        assert payload["consumed_credits"] == 1
        assert entry.creator_bid == owner_bid
        assert owner_wallet.available_credits == Decimal("4.0000000000")
        assert collaborator_wallet.available_credits == Decimal("5.0000000000")
        assert usage.user_bid == collaborator_bid


def test_settle_llm_usage_consumes_multi_metric_in_bucket_priority_order(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-1",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-1", "3.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(_create_active_subscription("creator-1"))
        dao.db.session.add_all(
            [
                _create_bucket(
                    creator_bid="creator-1",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-free",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="1.0000000000",
                ),
                _create_bucket(
                    creator_bid="creator-1",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-sub",
                    category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                    priority=20,
                    available_credits="1.0000000000",
                ),
                _create_bucket(
                    creator_bid="creator-1",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-topup",
                    category=CREDIT_BUCKET_CATEGORY_TOPUP,
                    priority=30,
                    available_credits="1.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-llm-input",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-llm-cache",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_CACHE_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-llm-output",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_usage(
                    usage_bid="usage-llm-1",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=1200,
                    input_cache=1000,
                    output=1000,
                    total=3200,
                ),
            ]
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid="usage-llm-1")

        wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
        entries = (
            CreditLedgerEntry.query.filter_by(
                creator_bid="creator-1",
                source_type=CREDIT_SOURCE_TYPE_USAGE,
                source_bid="usage-llm-1",
            )
            .order_by(CreditLedgerEntry.id.asc())
            .all()
        )
        buckets = {
            row.wallet_bucket_bid: row
            for row in CreditWalletBucket.query.filter_by(creator_bid="creator-1").all()
        }

        assert payload["status"] == "settled"
        assert payload["entry_count"] == 1
        assert payload["consumed_credits"] == 3
        assert wallet.available_credits == Decimal("0E-10")
        assert wallet.lifetime_consumed_credits == Decimal("3.0000000000")
        assert len(entries) == 1
        assert entries[0].wallet_bucket_bid == ""
        assert entries[0].amount == Decimal("-3.0000000000")
        assert entries[0].balance_after == Decimal("0E-10")
        assert [
            row["billing_metric"]
            for row in entries[0].metadata_json["metric_breakdown"]
        ] == [
            "llm_input_tokens",
            "llm_cache_tokens",
            "llm_output_tokens",
        ]
        assert [
            row["raw_amount"] for row in entries[0].metadata_json["metric_breakdown"]
        ] == [200, 1000, 1000]
        assert [
            row["wallet_bucket_bid"]
            for row in entries[0].metadata_json["bucket_breakdown"]
        ] == [
            "bucket-free",
            "bucket-sub",
            "bucket-topup",
        ]
        assert buckets["bucket-free"].status == CREDIT_BUCKET_STATUS_EXHAUSTED
        assert buckets["bucket-sub"].status == CREDIT_BUCKET_STATUS_EXHAUSTED
        assert buckets["bucket-topup"].status == CREDIT_BUCKET_STATUS_EXHAUSTED


def test_settle_usage_rounds_consumption_before_persisting(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-rounding",
    )
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_config",
        lambda key, default=None: 2 if key == "BILL_CREDIT_PRECISION" else default,
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-rounding", "1.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(_create_active_subscription("creator-rounding"))
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-rounding",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-rounding",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                priority=30,
                available_credits="1.0000000000",
            )
        )
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-rounding",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit="0.1250000000",
                unit_size=1,
            )
        )
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-rounding",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=1,
                input_cache=0,
                output=0,
                total=1,
            )
        )
        dao.db.session.commit()

        payload = settle_bill_usage(
            billing_settlement_app,
            usage_bid="usage-rounding",
        )

        wallet = CreditWallet.query.filter_by(creator_bid="creator-rounding").one()
        entry = CreditLedgerEntry.query.filter_by(source_bid="usage-rounding").one()

        assert payload["status"] == "settled"
        assert payload["consumed_credits"] == 0.13
        assert wallet.available_credits == Decimal("0.8700000000")
        assert entry.amount == Decimal("-0.1300000000")
        assert entry.metadata_json["metric_breakdown"][0]["consumed_credits"] == 0.13
        assert entry.metadata_json["bucket_breakdown"][0]["consumed_credits"] == 0.13


def test_settle_usage_writes_zero_amount_bill_when_consumption_quantizes_to_zero(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-zero-bill",
    )
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_config",
        lambda key, default=None: 2 if key == "BILL_CREDIT_PRECISION" else default,
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-zero-bill", "1.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(_create_active_subscription("creator-zero-bill"))
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-zero-bill",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-zero-bill",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                priority=30,
                available_credits="1.0000000000",
            )
        )
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-zero-bill",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit="0.0000001000",
                unit_size=1,
            )
        )
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-zero-bill",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=1,
                input_cache=0,
                output=0,
                total=1,
            )
        )
        dao.db.session.commit()

        usage = BillUsageRecord.query.filter_by(usage_bid="usage-zero-bill").one()

        first = settle_bill_usage(billing_settlement_app, usage_bid="usage-zero-bill")
        second = settle_bill_usage(billing_settlement_app, usage_bid="usage-zero-bill")

        wallet = CreditWallet.query.filter_by(creator_bid="creator-zero-bill").one()
        entries = CreditLedgerEntry.query.filter_by(source_bid="usage-zero-bill").all()

        assert first["status"] == "settled"
        assert first["entry_count"] == 1
        assert first["consumed_credits"] == 0
        assert second["status"] == "already_settled"
        assert len(entries) == 1
        assert entries[0].amount == Decimal(0)
        assert entries[0].balance_after == Decimal("1.0000000000")
        assert entries[0].metadata_json["metric_breakdown"][0]["consumed_credits"] == 0
        assert entries[0].metadata_json["bucket_breakdown"] == []
        assert wallet.available_credits == Decimal("1.0000000000")
        assert wallet.lifetime_consumed_credits == Decimal(0)
        assert wallet.last_settled_usage_id == int(usage.id or 0)


@pytest.mark.parametrize("has_wallet", [True, False])
def test_settle_usage_without_any_charge_only_advances_the_wallet_cursor(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch, has_wallet: bool
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-no-charge",
    )

    with billing_settlement_app.app_context():
        if has_wallet:
            dao.db.session.add(_create_wallet("creator-no-charge", "1.0000000000"))
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-no-charge",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=0,
                input_cache=0,
                output=0,
                total=0,
            )
        )
        dao.db.session.commit()

        usage = BillUsageRecord.query.filter_by(usage_bid="usage-no-charge").one()

        result = settle_bill_usage(billing_settlement_app, usage_bid="usage-no-charge")

        wallets = CreditWallet.query.filter_by(creator_bid="creator-no-charge").all()

        assert result["status"] == "noop"
        assert result["entry_count"] == 0
        assert result["consumed_credits"] == 0
        assert (
            CreditLedgerEntry.query.filter_by(source_bid="usage-no-charge").all() == []
        )
        if has_wallet:
            assert len(wallets) == 1
            assert wallets[0].available_credits == Decimal("1.0000000000")
            assert wallets[0].lifetime_consumed_credits == Decimal(0)
            assert wallets[0].last_settled_usage_id == int(usage.id or 0)
        else:
            assert wallets == []


def test_settle_tts_usage_is_idempotent(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-2",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-2", "5.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(_create_active_subscription("creator-2"))
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-2",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-tts-topup",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                priority=30,
                available_credits="5.0000000000",
            )
        )
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-tts-request",
                usage_type=BILL_USAGE_TYPE_TTS,
                billing_metric=BILLING_METRIC_TTS_REQUEST_COUNT,
                credits_per_unit="2.0000000000",
                unit_size=1,
            )
        )
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-tts-1",
                usage_type=BILL_USAGE_TYPE_TTS,
                provider="minimax",
                model="speech-01",
                input_value=20,
                input_cache=0,
                output=20,
                total=20,
            )
        )
        dao.db.session.commit()

        first = settle_bill_usage(billing_settlement_app, usage_bid="usage-tts-1")
        second = settle_bill_usage(billing_settlement_app, usage_bid="usage-tts-1")

        wallet = CreditWallet.query.filter_by(creator_bid="creator-2").one()
        entries = CreditLedgerEntry.query.filter_by(
            creator_bid="creator-2",
            source_bid="usage-tts-1",
        ).all()

        assert first["status"] == "settled"
        assert first["entry_count"] == 1
        assert first["consumed_credits"] == 2
        assert second["status"] == "already_settled"
        assert len(entries) == 1
        assert wallet.available_credits == Decimal("3.0000000000")


def test_settle_tts_usage_supports_char_mode_when_request_rate_missing(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-tts-char",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-tts-char", "5.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(_create_active_subscription("creator-tts-char"))
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-tts-char",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-tts-char",
                category=CREDIT_BUCKET_CATEGORY_TOPUP,
                priority=30,
                available_credits="5.0000000000",
            )
        )
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-tts-output-char",
                usage_type=BILL_USAGE_TYPE_TTS,
                billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                credits_per_unit="0.5000000000",
                unit_size=100,
            )
        )
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-tts-char",
                usage_type=BILL_USAGE_TYPE_TTS,
                provider="minimax",
                model="speech-01",
                input_value=250,
                input_cache=0,
                output=250,
                total=250,
            )
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid="usage-tts-char")

        wallet = CreditWallet.query.filter_by(creator_bid="creator-tts-char").one()
        entry = CreditLedgerEntry.query.filter_by(source_bid="usage-tts-char").one()

        assert payload["status"] == "settled"
        assert payload["entry_count"] == 1
        assert payload["consumed_credits"] == 1.5
        assert entry.amount == Decimal("-1.5000000000")
        assert entry.metadata_json["metric_breakdown"][0]["billing_metric"] == (
            "tts_output_chars"
        )
        assert wallet.available_credits == Decimal("3.5000000000")


def test_settle_usage_consumes_manual_grant_without_subscription_and_skips_topup(
    billing_settlement_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-manual-settlement",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-manual-settlement", "5.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add_all(
            [
                _create_bucket(
                    creator_bid="creator-manual-settlement",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-manual-settlement",
                    category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                    priority=20,
                    available_credits="2.0000000000",
                ),
                _create_bucket(
                    creator_bid="creator-manual-settlement",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-topup-settlement",
                    category=CREDIT_BUCKET_CATEGORY_TOPUP,
                    priority=30,
                    available_credits="3.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-manual-settlement",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="2.0000000000",
                ),
                _create_usage(
                    usage_bid="usage-manual-settlement",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                ),
            ]
        )
        manual_bucket = CreditWalletBucket.query.filter_by(
            wallet_bucket_bid="bucket-manual-settlement"
        ).one()
        manual_bucket.source_type = CREDIT_SOURCE_TYPE_MANUAL
        manual_bucket.metadata_json = {"grant_type": "manual_grant"}
        dao.db.session.add(manual_bucket)
        dao.db.session.commit()

        payload = settle_bill_usage(
            billing_settlement_app,
            usage_bid="usage-manual-settlement",
        )

        manual_bucket = CreditWalletBucket.query.filter_by(
            wallet_bucket_bid="bucket-manual-settlement"
        ).one()
        topup_bucket = CreditWalletBucket.query.filter_by(
            wallet_bucket_bid="bucket-topup-settlement"
        ).one()

        assert payload["status"] == "settled"
        assert manual_bucket.available_credits == Decimal("0E-10")
        assert topup_bucket.available_credits == Decimal("3.0000000000")


def test_settle_usage_prefers_exact_rate_over_wildcard(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-3",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-3", "3.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-3",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-exact",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="3.0000000000",
            )
        )
        dao.db.session.add_all(
            [
                _create_rate(
                    rate_bid="rate-llm-input-wildcard",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-llm-input-exact",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="2.0000000000",
                    provider="openai",
                    model="gpt-exact",
                ),
                _create_usage(
                    usage_bid="usage-llm-exact",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-exact",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                ),
            ]
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid="usage-llm-exact")

        entry = CreditLedgerEntry.query.filter_by(source_bid="usage-llm-exact").one()
        assert payload["status"] == "settled"
        assert payload["consumed_credits"] == 2
        assert entry.amount == Decimal("-2.0000000000")


@pytest.mark.parametrize(
    ("stored_provider", "expected_credits"),
    [
        # Written before the rename to LiteLLM provider names.
        ("qwen", 2),
        # Written after it.
        ("dashscope", 2),
    ],
)
def test_settle_usage_matches_renamed_provider_rate_through_model_route(
    billing_settlement_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    stored_provider: str,
    expected_credits: int,
) -> None:
    """A record that predates the provider rename still finds the renamed rate."""
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-rename",
    )
    install_llm_routes(monkeypatch, {"qwen/qwen-max": ("dashscope", "qwen-max")})
    usage_bid = f"usage-llm-{stored_provider}"

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-rename", "3.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-rename",
                wallet_bid=wallet.wallet_bid,
                bucket_bid=f"bucket-{stored_provider}",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="3.0000000000",
            )
        )
        dao.db.session.add_all(
            [
                _create_rate(
                    rate_bid=f"rate-llm-input-wildcard-{stored_provider}",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_rate(
                    rate_bid=f"rate-llm-input-renamed-{stored_provider}",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="2.0000000000",
                    provider="dashscope",
                    model="qwen-max",
                ),
                _create_usage(
                    usage_bid=usage_bid,
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider=stored_provider,
                    model="qwen/qwen-max",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                ),
            ]
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid=usage_bid)

    assert payload["status"] == "settled"
    assert payload["consumed_credits"] == expected_credits


def _scene_input_rates() -> list[CreditUsageRate]:
    """Keep conflicting rows for the same model and both price windows."""
    rates = []
    for scene, before, after in (
        (BILL_USAGE_SCENE_PROD, "2", "1"),
        (BILL_USAGE_SCENE_LEGACY_DEBUG, "3", "4"),
        (BILL_USAGE_SCENE_PREVIEW, "5", "6"),
    ):
        for index, price in enumerate((before, after)):
            rate = _create_rate(
                rate_bid=f"input-{scene}-{index}",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit=price,
                provider="openai",
                model="gpt-test",
                usage_scene=scene,
            )
            if index == 0:
                rate.effective_to = datetime(2026, 4, 8, 12)
            else:
                rate.effective_from = datetime(2026, 4, 8, 12)
            rates.append(rate)
    return rates


@pytest.mark.parametrize(
    "scene",
    [BILL_USAGE_SCENE_LEGACY_DEBUG, *USAGE_SCENE_NAMES, 0],
)
def test_delayed_settlement_uses_the_rate_at_usage_time_in_every_scene(
    billing_settlement_app: Flask, scene: int
) -> None:
    with billing_settlement_app.app_context():
        wallet = _create_wallet("owner", "10")
        with unit_of_work():
            dao.db.session.add_all(
                [
                    DraftShifu(shifu_bid="shifu-1", created_user_bid="owner"),
                    wallet,
                    _create_bucket(
                        creator_bid="owner",
                        wallet_bid=wallet.wallet_bid,
                        bucket_bid="bucket-scene",
                        category=CREDIT_BUCKET_CATEGORY_FREE,
                        priority=10,
                        available_credits="10",
                    ),
                    *_scene_input_rates(),
                ]
            )
            for bid, when in (
                ("before", datetime(2026, 4, 8, 11, 59, 59)),
                ("at-change", datetime(2026, 4, 8, 12)),
            ):
                usage = _create_usage(
                    usage_bid=bid,
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                    usage_scene=scene,
                )
                usage.created_at = when
                usage.extra = None
                dao.db.session.add(usage)

        for bid, expected in (("before", 2), ("at-change", 1)):
            result = settle_bill_usage(billing_settlement_app, usage_bid=bid)
            assert result["status"] == "settled"
            assert result["consumed_credits"] == expected
            entry = CreditLedgerEntry.query.filter_by(source_bid=bid).one()
            assert entry.amount == -expected
            assert entry.metadata_json["usage_scene"] == scene
            assert entry.metadata_json["metric_breakdown"][0]["billing_metric"] == (
                "llm_input_tokens"
            )
            assert BillUsageRecord.query.filter_by(usage_bid=bid).one().extra is None
        assert wallet.available_credits == 7


@pytest.mark.parametrize("scene", USAGE_SCENE_NAMES)
def test_non_production_rates_never_fill_a_missing_production_price(
    billing_settlement_app: Flask, scene: int
) -> None:
    with billing_settlement_app.app_context():
        usage = _create_usage(
            usage_bid="missing-prod",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="openai",
            model="gpt-test",
            input_value=1000,
            input_cache=0,
            output=0,
            total=1000,
            usage_scene=scene,
        )
        with unit_of_work():
            dao.db.session.add(
                DraftShifu(shifu_bid="shifu-1", created_user_bid="owner")
            )
            dao.db.session.add_all(
                rate
                for rate in _scene_input_rates()
                if rate.usage_scene != BILL_USAGE_SCENE_PROD
            )
            assert (
                build_usage_metric_charges(usage, settlement_at=usage.created_at) == []
            )
            dao.db.session.add(usage)
        result = settle_bill_usage(billing_settlement_app, usage_bid=usage.usage_bid)
        assert result["status"] == "noop"
        assert CreditLedgerEntry.query.count() == 0


@pytest.mark.parametrize("scene", USAGE_SCENE_NAMES)
@pytest.mark.parametrize("billable", [0, 1])
def test_new_usage_shares_rates_without_changing_eligibility(
    billing_settlement_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    scene: int,
    billable: int,
) -> None:
    app = billing_settlement_app
    monkeypatch.setattr(
        "flaskr.service.metering.recorder._enqueue_usage_settlement",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "shared-rate-owner",
    )
    with app.app_context():
        wallet = _create_wallet("shared-rate-owner", "10")
        dao.db.session.add_all(
            [
                wallet,
                _create_bucket(
                    creator_bid=wallet.creator_bid,
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="shared-rate-bucket",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="10",
                ),
                *_scene_input_rates(),
                _tts_request_seed(),
                _create_rate(
                    rate_bid="prod-chars",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                    credits_per_unit="2",
                    provider="voice",
                    model="speech",
                ),
                _create_rate(
                    rate_bid="debug-request",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    billing_metric=BILLING_METRIC_TTS_REQUEST_COUNT,
                    credits_per_unit="3",
                    provider="voice",
                    model="speech",
                    usage_scene=BILL_USAGE_SCENE_LEGACY_DEBUG,
                    unit_size=1,
                ),
                _create_rate(
                    rate_bid="preview-chars",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                    credits_per_unit="4",
                    provider="voice",
                    model="speech",
                    usage_scene=BILL_USAGE_SCENE_PREVIEW,
                ),
            ]
        )
        dao.db.session.commit()

        context = UsageContext(usage_scene=scene, billable=billable)
        llm_bid = record_llm_usage(
            app,
            context,
            usage_bid="shared-input",
            provider="openai",
            model="gpt-test",
            is_stream=False,
            input=1000,
            output=0,
            total=1000,
        )
        tts_bid = record_tts_usage(
            app,
            context,
            usage_bid="shared-speech",
            provider="voice",
            model="speech",
            is_stream=False,
            input=1000,
            output=1000,
            total=1000,
            word_count=1000,
            duration_ms=1000,
        )

        for bid, expected in [(llm_bid, 1), (tts_bid, 2)]:
            usage = BillUsageRecord.query.filter_by(usage_bid=bid).one()
            assert (usage.usage_scene, usage.billable) == (scene, billable)
            result = settle_bill_usage(app, usage_bid=bid)
            entries = CreditLedgerEntry.query.filter_by(source_bid=bid).all()
            if billable:
                assert result["status"] == "settled"
                assert result["consumed_credits"] == expected
                assert len(entries) == 1
                assert entries[0].metadata_json["usage_scene"] == scene
            else:
                assert result["reason"] == "non_billable"
                assert not entries


def _tts_request_seed() -> CreditUsageRate:
    seed = next(
        row
        for row in CREDIT_USAGE_RATE_SEEDS
        if row.billing_metric == BILLING_METRIC_TTS_REQUEST_COUNT
        and row.usage_scene == BILL_USAGE_SCENE_PROD
    )
    return CreditUsageRate(**asdict(seed))


@pytest.mark.parametrize(
    ("request_price", "active", "custom", "expected_metric", "expected_credits"),
    [
        ("0", False, False, BILLING_METRIC_TTS_OUTPUT_CHARS, 2),
        ("0", True, False, BILLING_METRIC_TTS_REQUEST_COUNT, 0),
        ("1", True, False, BILLING_METRIC_TTS_REQUEST_COUNT, 1),
        ("0", True, True, BILLING_METRIC_TTS_REQUEST_COUNT, 0),
    ],
)
def test_tts_request_priority_uses_activation_not_the_identifier(
    billing_settlement_app: Flask,
    request_price: str,
    active: bool,
    custom: bool,
    expected_metric: int,
    expected_credits: int,
) -> None:
    with billing_settlement_app.app_context():
        request = _tts_request_seed()
        request.status = (
            CREDIT_USAGE_RATE_STATUS_ACTIVE
            if active
            else CREDIT_USAGE_RATE_STATUS_INACTIVE
        )
        request.credits_per_unit = Decimal(request_price)
        if custom:
            request.rate_bid = "custom-free-request"
        dao.db.session.add_all(
            [
                request,
                _create_rate(
                    rate_bid="voice-characters",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                    credits_per_unit="2",
                    provider="voice",
                    model="speech",
                ),
            ]
        )
        usage = _create_usage(
            usage_bid="old-voice",
            usage_type=BILL_USAGE_TYPE_TTS,
            provider="voice",
            model="speech",
            input_value=1000,
            input_cache=0,
            output=1000,
            total=1000,
            usage_scene=BILL_USAGE_SCENE_PREVIEW,
        )
        (quote,) = build_usage_metric_charges(usage, settlement_at=usage.created_at)
        dao.db.session.add(usage)
        dao.db.session.flush()
        (charge,) = build_usage_metric_charges(usage, settlement_at=usage.created_at)
        assert charge == quote
        assert charge.billing_metric == expected_metric
        assert charge.consumed_credits == expected_credits


def test_historical_tts_distinguishes_free_requests_from_zero_characters(
    billing_settlement_app: Flask,
) -> None:
    with billing_settlement_app.app_context():
        dao.db.session.add_all(
            [
                DraftShifu(shifu_bid="shifu-1", created_user_bid="owner"),
                _create_wallet("owner", "0"),
                _create_rate(
                    rate_bid="custom-free-request",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    billing_metric=BILLING_METRIC_TTS_REQUEST_COUNT,
                    credits_per_unit="0",
                    provider="voice",
                    model="free",
                    unit_size=1,
                ),
                _create_rate(
                    rate_bid="paid-characters",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                    credits_per_unit="1",
                ),
            ]
        )
        for model, chars in (("free", 1000), ("characters", 0)):
            dao.db.session.add(
                _create_usage(
                    usage_bid=model,
                    usage_type=BILL_USAGE_TYPE_TTS,
                    provider="voice",
                    model=model,
                    input_value=chars,
                    input_cache=0,
                    output=chars,
                    total=chars,
                )
            )
        dao.db.session.commit()

        # An explicit free request still takes priority over a paid character rate.
        free = settle_bill_usage(billing_settlement_app, usage_bid="free")
        empty = settle_bill_usage(billing_settlement_app, usage_bid="characters")
        assert free["status"] == "settled"
        assert empty["status"] == "noop"
        entry = CreditLedgerEntry.query.one()
        assert entry.source_bid == "free"
        assert entry.amount == 0
        assert entry.metadata_json["metric_breakdown"][0]["billing_metric"] == (
            "tts_request_count"
        )

        # Zero usage produces no character metric, even with a configured price.
        daily = aggregate_daily_usage_metrics(
            billing_settlement_app, stat_date="2026-04-08", now=datetime(2026, 4, 9, 12)
        )
        assert daily.skipped_usage_count == 1
        row = BillingDailyUsageMetric.query.one()
        assert row.model == "free"
        assert row.billing_metric == BILLING_METRIC_TTS_REQUEST_COUNT
        assert row.raw_amount == 1
        assert row.consumed_credits == 0


@pytest.mark.parametrize(
    ("output", "output_price", "expected_metric", "expected_credits"),
    [
        (0, "1", BILLING_METRIC_TTS_INPUT_CHARS, 1),
        (1000, "0", BILLING_METRIC_TTS_OUTPUT_CHARS, 0),
        (1000, "0.0000000001", BILLING_METRIC_TTS_OUTPUT_CHARS, 0),
    ],
)
def test_tts_skips_empty_output_but_respects_free_output(
    billing_settlement_app: Flask,
    output: int,
    output_price: str,
    expected_metric: int,
    expected_credits: int,
) -> None:
    with billing_settlement_app.app_context():
        for metric in (BILLING_METRIC_TTS_OUTPUT_CHARS, BILLING_METRIC_TTS_INPUT_CHARS):
            dao.db.session.add(
                _create_rate(
                    rate_bid=f"voice-{metric}",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    billing_metric=metric,
                    credits_per_unit=output_price
                    if metric == BILLING_METRIC_TTS_OUTPUT_CHARS
                    else "1",
                )
            )
        usage = _create_usage(
            usage_bid="speech-output",
            usage_type=BILL_USAGE_TYPE_TTS,
            provider="voice",
            model="speech",
            input_value=1000,
            input_cache=0,
            output=output,
            total=1000,
        )
        dao.db.session.add(usage)
        dao.db.session.flush()
        (charge,) = build_usage_metric_charges(usage, settlement_at=usage.created_at)
        assert charge.billing_metric == expected_metric
        assert charge.consumed_credits == expected_credits


def test_tts_keeps_free_requests_until_their_window_ends(
    billing_settlement_app: Flask,
) -> None:
    with billing_settlement_app.app_context():
        rate = _create_rate(
            rate_bid="voice-characters",
            usage_type=BILL_USAGE_TYPE_TTS,
            billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
            credits_per_unit="2",
        )
        rate.effective_from = datetime(2026, 4, 8, 12, 0, 1)
        usage = _create_usage(
            usage_bid="before-voice-price",
            usage_type=BILL_USAGE_TYPE_TTS,
            provider="voice",
            model="speech",
            input_value=100,
            input_cache=0,
            output=100,
            total=100,
            usage_scene=BILL_USAGE_SCENE_LEGACY_DEBUG,
        )
        request = _tts_request_seed()
        request.status = CREDIT_USAGE_RATE_STATUS_ACTIVE
        request.effective_to = rate.effective_from
        dao.db.session.add_all([request, rate, usage])
        dao.db.session.flush()
        (charge,) = build_usage_metric_charges(usage, settlement_at=usage.created_at)
        assert charge.billing_metric == BILLING_METRIC_TTS_REQUEST_COUNT
        assert charge.consumed_credits == 0
        (next_charge,) = build_usage_metric_charges(
            usage, settlement_at=rate.effective_from
        )
        assert next_charge.billing_metric == BILLING_METRIC_TTS_OUTPUT_CHARS
        assert next_charge.consumed_credits == 2


def test_rebuild_keeps_settled_tts_requests_and_prices_pending_usage_by_character(
    billing_settlement_app: Flask,
) -> None:
    app = billing_settlement_app
    scene = BILL_USAGE_SCENE_LEGACY_DEBUG
    with app.app_context():
        wallet = _create_wallet("owner", "7")
        with unit_of_work():
            dao.db.session.add_all(
                [
                    DraftShifu(shifu_bid="shifu-1", created_user_bid="owner"),
                    wallet,
                    _create_bucket(
                        creator_bid="owner",
                        wallet_bid=wallet.wallet_bid,
                        bucket_bid="voice-bucket",
                        category=CREDIT_BUCKET_CATEGORY_FREE,
                        priority=10,
                        available_credits="7",
                    ),
                    _tts_request_seed(),
                    _create_rate(
                        rate_bid="voice-characters",
                        usage_type=BILL_USAGE_TYPE_TTS,
                        billing_metric=BILLING_METRIC_TTS_OUTPUT_CHARS,
                        credits_per_unit="2",
                    ),
                ]
            )
            for bid, chars in (("paid", 1500), ("pending", 500)):
                dao.db.session.add(
                    _create_usage(
                        usage_bid=bid,
                        usage_type=BILL_USAGE_TYPE_TTS,
                        provider="voice",
                        model="speech",
                        input_value=chars,
                        input_cache=0,
                        output=chars,
                        total=chars,
                        usage_scene=scene,
                    )
                )
            # The retired request price is no longer in the catalog.
            dao.db.session.add(
                CreditLedgerEntry(
                    ledger_bid="paid-request",
                    creator_bid="owner",
                    wallet_bid=wallet.wallet_bid,
                    entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                    source_type=CREDIT_SOURCE_TYPE_USAGE,
                    source_bid="paid",
                    idempotency_key="usage:paid:consume",
                    amount=Decimal(-3),
                    balance_after=Decimal(7),
                    # A delayed debit still belongs to the original usage day.
                    created_at=datetime(2026, 4, 9, 0, 30),
                    metadata_json={
                        "usage_scene": scene,
                        "metric_breakdown": [
                            {
                                "billing_metric": "tts_request_count",
                                "billing_metric_code": BILLING_METRIC_TTS_REQUEST_COUNT,
                                "raw_amount": 1,
                                "consumed_credits": 3,
                            }
                        ],
                    },
                )
            )

        aggregate_daily_usage_metrics(app, stat_date="2026-04-08", finalize=True)
        assert {
            (row.usage_scene, row.billing_metric): (
                row.raw_amount,
                row.consumed_credits,
            )
            for row in BillingDailyUsageMetric.query.all()
        } == {
            (BILL_USAGE_SCENE_TRYOUT, BILLING_METRIC_TTS_REQUEST_COUNT): (1, 3),
            (BILL_USAGE_SCENE_TRYOUT, BILLING_METRIC_TTS_OUTPUT_CHARS): (500, 0),
        }

        replay = replay_bill_usage_settlement(
            app, creator_bid="owner", usage_bid="paid"
        )
        assert replay["status"] == "already_settled"
        assert CreditLedgerEntry.query.one().amount == -3
        pending = settle_bill_usage(app, usage_bid="pending")
        assert pending["status"] == "settled"
        assert pending["consumed_credits"] == 2
        assert wallet.available_credits == 5


def test_settle_usage_rebuilds_wallet_snapshot_from_bucket_balances(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-5",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-5", "999.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(_create_active_subscription("creator-5"))
        dao.db.session.add_all(
            [
                _create_bucket(
                    creator_bid="creator-5",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-free-5",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="1.0000000000",
                ),
                _create_bucket(
                    creator_bid="creator-5",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-topup-5",
                    category=CREDIT_BUCKET_CATEGORY_TOPUP,
                    priority=30,
                    available_credits="2.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-creator-5-input",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_usage(
                    usage_bid="usage-creator-5",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                ),
            ]
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid="usage-creator-5")

        wallet = CreditWallet.query.filter_by(creator_bid="creator-5").one()
        entry = CreditLedgerEntry.query.filter_by(source_bid="usage-creator-5").one()
        free_bucket = CreditWalletBucket.query.filter_by(
            wallet_bucket_bid="bucket-free-5"
        ).one()
        topup_bucket = CreditWalletBucket.query.filter_by(
            wallet_bucket_bid="bucket-topup-5"
        ).one()

        assert payload["status"] == "settled"
        assert wallet.available_credits == Decimal("2.0000000000")
        assert entry.balance_after == Decimal("2.0000000000")
        assert free_bucket.status == CREDIT_BUCKET_STATUS_EXHAUSTED
        assert topup_bucket.status == CREDIT_BUCKET_STATUS_ACTIVE


def test_settle_usage_prefers_earliest_expiry_then_oldest_created_in_same_priority(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-6",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-6", "4.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add_all(
            [
                _create_bucket(
                    creator_bid="creator-6",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-free-early",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="1.0000000000",
                    effective_to=datetime(2026, 4, 9, 0, 0, 0),
                    created_at=datetime(2026, 1, 3, 0, 0, 0),
                ),
                _create_bucket(
                    creator_bid="creator-6",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-free-same-old",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="1.0000000000",
                    effective_to=datetime(2026, 4, 10, 0, 0, 0),
                    created_at=datetime(2026, 1, 1, 0, 0, 0),
                ),
                _create_bucket(
                    creator_bid="creator-6",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-free-same-new",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="1.0000000000",
                    effective_to=datetime(2026, 4, 10, 0, 0, 0),
                    created_at=datetime(2026, 1, 2, 0, 0, 0),
                ),
                _create_bucket(
                    creator_bid="creator-6",
                    wallet_bid=wallet.wallet_bid,
                    bucket_bid="bucket-free-never",
                    category=CREDIT_BUCKET_CATEGORY_FREE,
                    priority=10,
                    available_credits="1.0000000000",
                    effective_to=None,
                    created_at=datetime(2026, 1, 4, 0, 0, 0),
                ),
                _create_rate(
                    rate_bid="rate-creator-6-input",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_usage(
                    usage_bid="usage-creator-6",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=4000,
                    input_cache=0,
                    output=0,
                    total=4000,
                ),
            ]
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid="usage-creator-6")

        entry = CreditLedgerEntry.query.filter_by(source_bid="usage-creator-6").one()

        assert payload["status"] == "settled"
        assert payload["entry_count"] == 1
        assert entry.wallet_bucket_bid == ""
        assert [
            row["wallet_bucket_bid"] for row in entry.metadata_json["bucket_breakdown"]
        ] == [
            "bucket-free-early",
            "bucket-free-same-old",
            "bucket-free-same-new",
            "bucket-free-never",
        ]


def test_settle_usage_skips_segment_and_non_billable_records(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-4",
    )

    with billing_settlement_app.app_context():
        dao.db.session.add_all(
            [
                _create_usage(
                    usage_bid="usage-segment",
                    usage_type=BILL_USAGE_TYPE_TTS,
                    provider="minimax",
                    model="speech-01",
                    input_value=10,
                    input_cache=0,
                    output=10,
                    total=10,
                    record_level=1,
                ),
                _create_usage(
                    usage_bid="usage-non-billable",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=1000,
                    input_cache=0,
                    output=1000,
                    total=2000,
                    billable=0,
                ),
            ]
        )
        dao.db.session.commit()

        segment_payload = settle_bill_usage(
            billing_settlement_app,
            usage_bid="usage-segment",
        )
        non_billable_payload = settle_bill_usage(
            billing_settlement_app,
            usage_bid="usage-non-billable",
        )

        assert segment_payload["status"] == "skipped"
        assert segment_payload["reason"] == "segment_record"
        assert non_billable_payload["status"] == "skipped"
        assert non_billable_payload["reason"] == "non_billable"
        assert CreditLedgerEntry.query.count() == 0


def test_settle_usage_acquires_creator_scoped_lock(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _DummyLock:
        def __init__(self) -> None:
            self.acquire_calls: list[bool] = []
            self.release_calls = 0

        def acquire(
            self, blocking: bool = True, blocking_timeout: object = None
        ) -> object:
            _ = blocking_timeout
            self.acquire_calls.append(bool(blocking))
            return True

        def release(self) -> None:
            self.release_calls += 1

    class _DummyCacheProvider:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []
            self.lock_instance = _DummyLock()

        def lock(
            self,
            key: str,
            timeout: object = None,
            blocking_timeout: object = None,
        ) -> object:
            self.calls.append(
                {
                    "key": key,
                    "timeout": timeout,
                    "blocking_timeout": blocking_timeout,
                }
            )
            return self.lock_instance

    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-lock-1",
    )
    dummy_cache = _DummyCacheProvider()
    monkeypatch.setattr("flaskr.service.billing.settlement.cache_provider", dummy_cache)
    billing_settlement_app.config["REDIS_KEY_PREFIX"] = "billing-test"

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-lock-1", "2.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-lock-1",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-lock-1",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="2.0000000000",
            )
        )
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-lock-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit="1.0000000000",
            )
        )
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-lock-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=1000,
                input_cache=0,
                output=0,
                total=1000,
            )
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid="usage-lock-1")

        assert payload["status"] == "settled"
        assert dummy_cache.calls == [
            {
                "key": "billing-test:billing:settle_usage:creator-lock-1",
                "timeout": 60,
                "blocking_timeout": 60,
            }
        ]
        assert dummy_cache.lock_instance.acquire_calls == [True]
        assert dummy_cache.lock_instance.release_calls == 1


def test_settle_usage_releases_creator_lock_on_error(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _DummyLock:
        def __init__(self) -> None:
            self.release_calls = 0

        def acquire(
            self, blocking: bool = True, blocking_timeout: object = None
        ) -> object:
            _ = (blocking, blocking_timeout)
            return True

        def release(self) -> None:
            self.release_calls += 1

    lock = _DummyLock()
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.cache_provider",
        SimpleNamespace(lock=lambda *_args, **_kwargs: lock),
    )
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-lock-err",
    )
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.build_usage_metric_charges",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("lock-test-error")
        ),
    )

    with billing_settlement_app.app_context():
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-lock-error",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=1000,
                input_cache=0,
                output=0,
                total=1000,
            )
        )
        dao.db.session.commit()

        with pytest.raises(RuntimeError, match="lock-test-error"):
            settle_bill_usage(billing_settlement_app, usage_bid="usage-lock-error")

        assert lock.release_calls == 1


def test_persist_credit_wallet_snapshot_rejects_stale_version(
    billing_settlement_app: Flask,
) -> None:
    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-wallet-version", "5.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.commit()

        stale_wallet = CreditWallet.query.filter_by(
            creator_bid="creator-wallet-version"
        ).one()
        CreditWallet.query.filter_by(id=stale_wallet.id).update(
            {
                "version": 1,
                "updated_at": datetime(2026, 4, 8, 12, 30, 0),
            },
            synchronize_session=False,
        )

        with pytest.raises(RuntimeError, match="credit_wallet_version_conflict"):
            persist_credit_wallet_snapshot(
                stale_wallet,
                available_credits=Decimal("4.0000000000"),
                reserved_credits=Decimal(0),
                updated_at=datetime(2026, 4, 8, 13, 0, 0),
            )

        dao.db.session.rollback()


def test_replay_bill_usage_settlement_keeps_existing_consumption_idempotent(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-replay-1",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-replay-1", "3.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-replay-1",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-replay-1",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="3.0000000000",
            )
        )
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-replay-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit="1.0000000000",
            )
        )
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-replay-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=1000,
                input_cache=0,
                output=0,
                total=1000,
            )
        )
        dao.db.session.commit()

        first = settle_bill_usage(billing_settlement_app, usage_bid="usage-replay-1")
        second = replay_bill_usage_settlement(
            billing_settlement_app,
            creator_bid="creator-replay-1",
            usage_bid="usage-replay-1",
        )

        entries = CreditLedgerEntry.query.filter_by(source_bid="usage-replay-1").all()
        wallet = CreditWallet.query.filter_by(creator_bid="creator-replay-1").one()

        assert first["status"] == "settled"
        assert second["status"] == "already_settled"
        assert second["replay"] is True
        assert len(entries) == 1
        assert wallet.available_credits == Decimal("2.0000000000")


def test_replay_bill_usage_settlement_rejects_creator_mismatch(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-replay-real",
    )

    with billing_settlement_app.app_context():
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-replay-mismatch",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=1000,
                input_cache=0,
                output=0,
                total=1000,
            )
        )
        dao.db.session.commit()

        payload = replay_bill_usage_settlement(
            billing_settlement_app,
            creator_bid="creator-replay-wrong",
            usage_bid="usage-replay-mismatch",
        )

        assert payload["status"] == "creator_mismatch"
        assert payload["creator_bid"] == "creator-replay-real"
        assert payload["requested_creator_bid"] == "creator-replay-wrong"
        assert payload["replay"] is True


def test_backfill_bill_usage_settlement_replays_one_usage_range_safely(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-backfill-1",
    )

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-backfill-1", "4.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-backfill-1",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-backfill-1",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="4.0000000000",
            )
        )
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-backfill-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit="1.0000000000",
            )
        )
        dao.db.session.add_all(
            [
                _create_usage(
                    usage_bid="usage-backfill-1",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                ),
                _create_usage(
                    usage_bid="usage-backfill-2",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="openai",
                    model="gpt-test",
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                ),
            ]
        )
        dao.db.session.commit()

        first = backfill_bill_usage_settlement(
            billing_settlement_app,
            creator_bid="creator-backfill-1",
            usage_id_start=1,
            usage_id_end=1,
        )
        second = backfill_bill_usage_settlement(
            billing_settlement_app,
            creator_bid="creator-backfill-1",
            usage_id_start=1,
            usage_id_end=1,
        )

        wallet = CreditWallet.query.filter_by(creator_bid="creator-backfill-1").one()

        assert first["status"] == "completed"
        assert first["processed_count"] == 1
        assert first["status_counts"] == {"settled": 1}
        assert first["backfill"] is True
        assert second["status_counts"] == {"already_settled": 1}
        assert wallet.available_credits == Decimal("3.0000000000")


def test_build_usage_metric_charges_uses_public_charge_module(
    billing_settlement_app: Flask,
) -> None:
    with billing_settlement_app.app_context():
        dao.db.session.add(
            _create_rate(
                rate_bid="rate-public-charge-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit="1.0000000000",
            )
        )
        dao.db.session.add(
            _create_usage(
                usage_bid="usage-public-charge-1",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-test",
                input_value=1200,
                input_cache=0,
                output=0,
                total=1200,
            )
        )
        dao.db.session.commit()

        usage = BillUsageRecord.query.filter_by(usage_bid="usage-public-charge-1").one()
        charges = build_usage_metric_charges(
            usage,
            settlement_at=datetime(2026, 4, 8, 12, 0, 0),
        )

        assert len(charges) == 1
        assert charges[0]["billing_metric"] == BILLING_METRIC_LLM_INPUT_TOKENS
        assert charges[0]["raw_amount"] == 1200


def test_build_usage_metric_charges_matches_llm_rate_model_alias(
    billing_settlement_app: Flask,
    monkeypatch: object,
) -> None:
    from flaskr.service.billing import charges as charge_module

    monkeypatch.setattr(
        charge_module,
        "resolve_llm_rate_identity",
        lambda _model: ("qwen", ["deepseek-v4-flash", "qwen/deepseek-v4-flash"]),
    )

    with billing_settlement_app.app_context():
        dao.db.session.add_all(
            [
                _create_rate(
                    rate_bid="rate-alias-specific",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="qwen",
                    model="deepseek-v4-flash",
                    billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
                    credits_per_unit="6.0000000000",
                    unit_size=1000,
                ),
                _create_rate(
                    rate_bid="rate-alias-wildcard",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider="*",
                    model="*",
                    billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
                    credits_per_unit="3.0000000000",
                    unit_size=1000,
                ),
            ]
        )
        usage = _create_usage(
            usage_bid="usage-alias-specific",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="qwen",
            model="qwen/deepseek-v4-flash",
            input_value=0,
            input_cache=0,
            output=1000,
            total=1000,
        )
        dao.db.session.add(usage)
        dao.db.session.commit()

        [charge] = build_usage_metric_charges(
            usage,
            settlement_at=datetime(2026, 4, 8, 12, 0, 0),
        )

        assert charge.billing_metric == BILLING_METRIC_LLM_OUTPUT_TOKENS
        assert charge.credits_per_unit == Decimal("6.0000000000")
        assert charge.consumed_credits == Decimal("6.00")


def test_build_usage_metric_charges_uses_superseded_rate_for_old_settlement_time(
    billing_settlement_app: Flask,
    monkeypatch: object,
) -> None:
    from flaskr.service.billing import charges as charge_module

    monkeypatch.setattr(
        charge_module,
        "resolve_llm_rate_identity",
        lambda _model: ("deepseek", ["deepseek-v4-flash"]),
    )

    with billing_settlement_app.app_context():
        old_rate = _create_rate(
            rate_bid="rate-old-deepseek-flash",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="deepseek",
            model="deepseek-v4-flash",
            billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
            credits_per_unit="2.0000000000",
            unit_size=1000,
        )
        old_rate.effective_from = datetime(2026, 4, 1, 0, 0, 0)
        old_rate.effective_to = datetime(2026, 4, 8, 12, 0, 0)
        # Superseded rows stay active so delayed settlement can still resolve
        # by the usage's original settlement window.
        old_rate.status = CREDIT_USAGE_RATE_STATUS_ACTIVE

        new_rate = _create_rate(
            rate_bid="rate-new-deepseek-flash",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="deepseek",
            model="deepseek-v4-flash",
            billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
            credits_per_unit="8.0000000000",
            unit_size=1000,
        )
        new_rate.effective_from = datetime(2026, 4, 8, 12, 0, 0)

        wildcard_rate = _create_rate(
            rate_bid="rate-wildcard-fallback",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="*",
            model="*",
            billing_metric=BILLING_METRIC_LLM_OUTPUT_TOKENS,
            credits_per_unit="5.0000000000",
            unit_size=1000,
        )

        usage = _create_usage(
            usage_bid="usage-before-rate-change",
            usage_type=BILL_USAGE_TYPE_LLM,
            provider="deepseek",
            model="deepseek-v4-flash",
            input_value=0,
            input_cache=0,
            output=1000,
            total=1000,
        )
        dao.db.session.add_all([old_rate, new_rate, wildcard_rate, usage])
        dao.db.session.commit()

        [charge] = build_usage_metric_charges(
            usage,
            settlement_at=datetime(2026, 4, 8, 11, 59, 59),
        )

        assert charge["billing_metric"] == BILLING_METRIC_LLM_OUTPUT_TOKENS
        assert charge["credits_per_unit"] == Decimal("2.0000000000")
        assert charge["consumed_credits"] == Decimal("2.00")


def test_resolve_credit_multiplier_label_uses_utc_default_settlement(
    monkeypatch: object,
) -> None:
    from flaskr.service.billing import charges

    utc_sentinel = datetime(2026, 1, 1, 0, 0, 0)
    captured = []

    monkeypatch.setattr(charges, "now_utc", lambda: utc_sentinel)

    def fake_load_usage_rate(
        *, usage: object, billing_metric: object, settlement_at: object
    ) -> None:
        _ = (usage, billing_metric)
        captured.append(settlement_at)

    monkeypatch.setattr(charges, "load_usage_rate", fake_load_usage_rate)

    assert (
        resolve_credit_multiplier_label(
            usage_type=BILL_USAGE_TYPE_TTS,
            provider="minimax",
            model="speech-01-turbo",
        )
        is None
    )

    assert captured
    assert set(captured) == {utc_sentinel}


@pytest.mark.parametrize(
    ("stored_provider", "model", "rates", "expected_credits"),
    [
        # An unroutable bare endpoint id still follows its renamed provider.
        ("ark", "ep-123", [("volcengine", "ep-123", "2.0000000000")], 2),
        # A leftover row under the old name loses to the LiteLLM-named row the
        # migration kept for the same identity.
        (
            "qwen",
            "qwen/qwen-max",
            [
                ("qwen", "qwen-max", "1.0000000000"),
                ("dashscope", "qwen-max", "2.0000000000"),
            ],
            2,
        ),
    ],
)
def test_settle_usage_prefers_the_renamed_provider_rate(
    billing_settlement_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    stored_provider: str,
    model: str,
    rates: list[tuple[str, str, str]],
    expected_credits: int,
) -> None:
    """Pre-rename usage settles against the LiteLLM-named rate."""
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-alias",
    )
    install_llm_routes(
        monkeypatch, {"qwen/qwen-max": ("dashscope", "qwen-max")}, exclusive=True
    )
    usage_bid = f"usage-llm-alias-{stored_provider}"

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-alias", "3.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-alias",
                wallet_bid=wallet.wallet_bid,
                bucket_bid=f"bucket-alias-{stored_provider}",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="3.0000000000",
            )
        )
        dao.db.session.add_all(
            [
                _create_rate(
                    rate_bid=f"rate-alias-{stored_provider}-{index}",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit=rate_credits,
                    provider=provider,
                    model=rate_model,
                )
                for index, (provider, rate_model, rate_credits) in enumerate(rates)
            ]
        )
        dao.db.session.add(
            _create_usage(
                usage_bid=usage_bid,
                usage_type=BILL_USAGE_TYPE_LLM,
                provider=stored_provider,
                model=model,
                input_value=1000,
                input_cache=0,
                output=0,
                total=1000,
            )
        )
        dao.db.session.commit()

        payload = settle_bill_usage(billing_settlement_app, usage_bid=usage_bid)

    assert payload["status"] == "settled"
    assert payload["consumed_credits"] == expected_credits


def _load_rate_rename_migration() -> object:
    import importlib.util
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[3]
        / "migrations"
        / "versions"
        / "a3c5e7f9b1d2_copy_llm_rates_to_litellm_names.py"
    )
    spec = importlib.util.spec_from_file_location("rate_rename_migration", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("rate_model", "usage_provider", "usage_model"),
    [
        # A full legacy model id, used by a slot moved to the LiteLLM id.
        ("qwen/deepseek-v4-flash", "dashscope", "dashscope/deepseek-v4-flash"),
        # A provider-local model id, used by the LiteLLM id.
        ("deepseek-v4-flash", "dashscope", "dashscope/deepseek-v4-flash"),
        # A full legacy model id, used by usage recorded before the upgrade.
        ("qwen/deepseek-v4-flash", "qwen", "qwen/deepseek-v4-flash"),
    ],
)
# The release and the migration roll out in either order (CN rolls the image
# first; sim shares CN's database), so the rate must match both before and
# after the copy.
@pytest.mark.parametrize("run_migration", [True, False])
def test_migrated_legacy_rate_settles_usage_under_either_model_id(
    billing_settlement_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    rate_model: str,
    usage_provider: str,
    usage_model: str,
    run_migration: bool,
) -> None:
    """A ``qwen`` rate keeps charging before and after migration."""
    migration = _load_rate_rename_migration()
    monkeypatch.setattr(
        "flaskr.service.billing.settlement.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-migrated",
    )
    install_llm_routes(
        monkeypatch,
        {
            "qwen/deepseek-v4-flash": ("dashscope", "deepseek-v4-flash"),
            "dashscope/deepseek-v4-flash": ("dashscope", "deepseek-v4-flash"),
        },
        exclusive=True,
    )
    usage_bid = "usage-llm-migrated"

    with billing_settlement_app.app_context():
        wallet = _create_wallet("creator-migrated", "3.0000000000")
        dao.db.session.add(wallet)
        dao.db.session.add(
            _create_bucket(
                creator_bid="creator-migrated",
                wallet_bid=wallet.wallet_bid,
                bucket_bid="bucket-migrated",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="3.0000000000",
            )
        )
        dao.db.session.add_all(
            [
                _create_rate(
                    rate_bid="rate-migrated-wildcard",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="1.0000000000",
                ),
                _create_rate(
                    rate_bid="rate-migrated-legacy",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="2.0000000000",
                    provider="qwen",
                    model=rate_model,
                ),
                # Added later (larger id) for the same model under any
                # provider; the legacy row must win before and after the
                # migration, as its copy does.
                _create_rate(
                    rate_bid="rate-migrated-any-provider",
                    usage_type=BILL_USAGE_TYPE_LLM,
                    billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                    credits_per_unit="5.0000000000",
                    provider="*",
                    model=rate_model,
                ),
                _create_usage(
                    usage_bid=usage_bid,
                    usage_type=BILL_USAGE_TYPE_LLM,
                    provider=usage_provider,
                    model=usage_model,
                    input_value=1000,
                    input_cache=0,
                    output=0,
                    total=1000,
                ),
            ]
        )
        dao.db.session.commit()

        if run_migration:
            monkeypatch.setattr(migration.op, "get_bind", dao.db.session.connection)
            migration.upgrade()
            dao.db.session.commit()
            copied = CreditUsageRate.query.filter(
                CreditUsageRate.rate_bid.like(migration.COPY_RATE_BID_PREFIX + "%"),
                CreditUsageRate.provider == "dashscope",
            ).one()
            assert not copied.model.startswith("qwen/")
            # The earlier row stays for processes on the previous release.
            legacy = CreditUsageRate.query.filter_by(
                rate_bid="rate-migrated-legacy"
            ).one()
            assert legacy.provider == "qwen"

        payload = settle_bill_usage(billing_settlement_app, usage_bid=usage_bid)

    assert payload["status"] == "settled"
    assert payload["consumed_credits"] == 2


@pytest.mark.parametrize("replay", [False, True])
def test_tasks_retry_wallet_conflict_without_double_debit(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch, *, replay: bool
) -> None:
    """Roll back a flushed debit and retry the original task with the same usage."""
    pytest.importorskip("celery")
    from flaskr.service.billing import settlement, tasks

    creator = "creator-retry"
    usage = "usage-retry"
    task = tasks.replay_usage_settlement_task if replay else tasks.settle_usage_task
    monkeypatch.setattr(tasks, "_create_task_app", lambda: billing_settlement_app)
    wallet = _create_wallet(creator, "5")
    dao.db.session.add_all(
        [
            DraftShifu(shifu_bid="shifu-1", created_user_bid=creator),
            wallet,
            _create_bucket(
                creator_bid=creator,
                wallet_bid=wallet.wallet_bid,
                bucket_bid="retry-bucket",
                category=CREDIT_BUCKET_CATEGORY_FREE,
                priority=10,
                available_credits="5",
            ),
            _create_rate(
                rate_bid="retry-rate",
                usage_type=BILL_USAGE_TYPE_LLM,
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                credits_per_unit="1",
            ),
            _create_usage(
                usage_bid=usage,
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="test",
                input_value=1000,
                input_cache=0,
                output=0,
                total=1000,
            ),
        ]
    )
    dao.db.session.commit()
    calls = []

    def conflict_once(wallet: CreditWallet, **kwargs: object) -> CreditWallet:
        dao.db.session.flush()
        assert CreditLedgerEntry.query.count() == 1
        calls.append(wallet.version)
        if len(calls) == 1:
            CreditWallet.query.filter_by(id=wallet.id).update(
                {"version": wallet.version + 1}, synchronize_session=False
            )
        return persist_credit_wallet_snapshot(wallet, **kwargs)

    monkeypatch.setattr(settlement, "persist_credit_wallet_snapshot", conflict_once)
    params = {"usage_bid": usage, "creator_bid": creator}
    result = task.apply(kwargs=params, throw=False).get()
    assert result["status"] == "settled"
    assert result["usage_bid"] == usage
    assert result["requested_creator_bid"] == creator
    assert task.apply(kwargs=params, throw=False).get()["status"] == "already_settled"
    dao.db.session.expire_all()
    assert calls == [0, 0]
    assert CreditLedgerEntry.query.one().amount == Decimal(-1)
    assert CreditWalletBucket.query.one().available_credits == Decimal(4)
    assert wallet.available_credits == Decimal(4)
    assert wallet.lifetime_consumed_credits == Decimal(1)
    assert wallet.version == 1


@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize("conflict", [False, True])
def test_eager_tasks_bound_conflicts_and_reject_unrelated_errors(
    billing_settlement_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    *,
    replay: bool,
    conflict: bool,
) -> None:
    """Keep non-conflict failures and exhausted retries visible to operators."""
    pytest.importorskip("celery")
    from flaskr.service.billing import tasks
    from flaskr.service.billing.wallets import CreditWalletVersionConflictError

    task = tasks.replay_usage_settlement_task if replay else tasks.settle_usage_task
    monkeypatch.setattr(tasks, "_create_task_app", lambda: billing_settlement_app)
    calls = []
    error = CreditWalletVersionConflictError if conflict else RuntimeError

    def fail(_app: Flask, **kwargs: object) -> None:
        calls.append(kwargs["usage_bid"])
        message = "credit_wallet_version_conflict"
        raise error(message)

    monkeypatch.setattr(
        tasks, "replay_bill_usage_settlement" if replay else "settle_bill_usage", fail
    )
    result = task.apply(kwargs={"usage_bid": "usage-fail"}, throw=False)
    assert result.failed()
    assert isinstance(result.result, error)
    assert calls == ["usage-fail"] * (9 if conflict else 1)


@pytest.mark.parametrize("replay", [False, True])
def test_queued_settlement_keeps_retrying_with_capped_backoff(
    billing_settlement_app: Flask, monkeypatch: pytest.MonkeyPatch, *, replay: bool
) -> None:
    """A worker can retry beyond the eager recursion guard without a tight loop."""
    pytest.importorskip("celery")
    from celery.exceptions import Retry
    from flaskr.service.billing import tasks
    from flaskr.service.billing.wallets import CreditWalletVersionConflictError

    task = tasks.replay_usage_settlement_task if replay else tasks.settle_usage_task
    assert task.max_retries is None
    monkeypatch.setattr(tasks, "_create_task_app", lambda: billing_settlement_app)

    def fail(_app: Flask, **_kwargs: object) -> None:
        message = "credit_wallet_version_conflict"
        raise CreditWalletVersionConflictError(message)

    monkeypatch.setattr(
        tasks, "replay_bill_usage_settlement" if replay else "settle_bill_usage", fail
    )
    monkeypatch.setattr(tasks, "current_task", task)
    monkeypatch.setattr("celery.canvas.Signature.apply_async", lambda *_a, **_kw: None)
    task.push_request(
        retries=1000,
        is_eager=False,
        called_directly=False,
        kwargs={"usage_bid": "retry-long"},
    )
    try:
        with pytest.raises(Retry) as info:
            task.run(usage_bid="retry-long")
        assert 30 <= info.value.when <= 60
        assert info.value.sig.kwargs == {"usage_bid": "retry-long"}
        assert info.value.sig.options["retries"] == 1001
    finally:
        task.pop_request()

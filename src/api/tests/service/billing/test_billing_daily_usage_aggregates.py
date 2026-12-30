"""Verify billing daily usage aggregates behavior."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from flask import Flask
from flaskr import dao
from flaskr.service.billing.consts import (
    BILLING_METRIC_LLM_CACHE_TOKENS,
    BILLING_METRIC_LLM_INPUT_TOKENS,
    BILLING_METRIC_LLM_OUTPUT_TOKENS,
    CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
    CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
    CREDIT_ROUNDING_MODE_CEIL,
    CREDIT_SOURCE_TYPE_MANUAL,
    CREDIT_SOURCE_TYPE_USAGE,
    CREDIT_USAGE_RATE_STATUS_ACTIVE,
)
from flaskr.service.billing.daily_aggregates import (
    _load_settled_usage_metrics,
    aggregate_daily_usage_metrics,
)
from flaskr.service.billing.models import (
    BillingDailyUsageMetric,
    CreditLedgerEntry,
    CreditUsageRate,
)
from flaskr.service.billing.usage_corrections import (
    corrected_metrics,
    correction_filter,
    net_ledger_amount,
)
from flaskr.service.metering.consts import BILL_USAGE_SCENE_PROD, BILL_USAGE_TYPE_LLM
from flaskr.service.metering.models import BillUsageRecord
from flaskr.service.shifu.admin_user_credits import (
    _resolve_operator_credit_display_entry_type,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def billing_daily_usage_app(tmp_path: object) -> Iterator[Flask]:
    db_path = tmp_path / "billing-daily-usage.sqlite"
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
        TZ="UTC",
    )
    dao.db.init_app(app)
    with app.app_context():
        dao.db.create_all()
        yield app
        dao.db.session.remove()
        dao.db.drop_all()


def test_aggregate_daily_usage_metrics_respects_incremental_window_and_creator_scope(
    billing_daily_usage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.daily_aggregates.resolve_usage_creator_bid",
        lambda _app, usage: {
            "shifu-agg-1": "creator-agg-1",
            "shifu-agg-2": "creator-agg-2",
        }.get(usage.shifu_bid, ""),
    )

    with billing_daily_usage_app.app_context():
        _add_llm_rates()
        _add_usage(
            usage_bid="usage-morning",
            shifu_bid="shifu-agg-1",
            created_at=datetime(2026, 4, 8, 9, 0, 0),
            input_tokens=100,
            output_tokens=40,
        )
        _add_usage(
            usage_bid="usage-afternoon",
            shifu_bid="shifu-agg-1",
            created_at=datetime(2026, 4, 8, 18, 0, 0),
            input_tokens=70,
            output_tokens=20,
        )
        _add_usage(
            usage_bid="usage-other-creator",
            shifu_bid="shifu-agg-2",
            created_at=datetime(2026, 4, 8, 10, 0, 0),
            input_tokens=33,
            output_tokens=11,
        )
        _add_usage(
            usage_bid="usage-next-day",
            shifu_bid="shifu-agg-1",
            created_at=datetime(2026, 4, 9, 8, 0, 0),
            input_tokens=55,
            output_tokens=12,
        )
        _add_usage_ledger(
            creator_bid="creator-agg-1",
            usage_bid="usage-morning",
            metric_code=BILLING_METRIC_LLM_INPUT_TOKENS,
            amount=Decimal("-1.2500000000"),
            created_at=datetime(2026, 4, 8, 9, 1, 0),
        )
        _add_usage_ledger(
            creator_bid="creator-agg-1",
            usage_bid="usage-morning",
            metric_code=BILLING_METRIC_LLM_OUTPUT_TOKENS,
            amount=Decimal("-0.7500000000"),
            created_at=datetime(2026, 4, 8, 9, 1, 30),
        )
        _add_usage_ledger(
            creator_bid="creator-agg-1",
            usage_bid="usage-afternoon",
            metric_code=BILLING_METRIC_LLM_INPUT_TOKENS,
            amount=Decimal("-0.9000000000"),
            created_at=datetime(2026, 4, 8, 18, 1, 0),
        )
        _add_usage_ledger(
            creator_bid="creator-agg-1",
            usage_bid="usage-afternoon",
            metric_code=BILLING_METRIC_LLM_OUTPUT_TOKENS,
            amount=Decimal("-0.4500000000"),
            created_at=datetime(2026, 4, 8, 18, 1, 30),
        )
        dao.db.session.add(
            BillingDailyUsageMetric(
                daily_usage_metric_bid="existing-other-creator-row",
                stat_date="2026-04-08",
                creator_bid="creator-agg-2",
                shifu_bid="shifu-agg-2",
                usage_scene=BILL_USAGE_SCENE_PROD,
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-4o-mini",
                billing_metric=BILLING_METRIC_LLM_INPUT_TOKENS,
                raw_amount=99,
                record_count=9,
                consumed_credits=Decimal("9.0000000000"),
                window_started_at=datetime(2026, 4, 8, 0, 0, 0),
                window_ended_at=datetime(2026, 4, 8, 23, 59, 59),
            )
        )
        dao.db.session.commit()

        payload = aggregate_daily_usage_metrics(
            billing_daily_usage_app,
            stat_date="2026-04-08",
            creator_bid="creator-agg-1",
            now=datetime(2026, 4, 8, 12, 0, 0),
        )

        assert payload["status"] == "aggregated"
        assert payload["creator_bid"] == "creator-agg-1"
        assert payload["usage_count"] == 1
        assert payload["row_count"] == 2
        assert payload["window_ended_at"] == "2026-04-08T12:00:00"

        creator_rows = (
            BillingDailyUsageMetric.query.filter(
                BillingDailyUsageMetric.stat_date == "2026-04-08",
                BillingDailyUsageMetric.creator_bid == "creator-agg-1",
            )
            .order_by(BillingDailyUsageMetric.billing_metric.asc())
            .all()
        )
        assert len(creator_rows) == 2
        assert [
            (
                row.billing_metric,
                int(row.raw_amount or 0),
                int(row.record_count or 0),
                str(row.consumed_credits),
            )
            for row in creator_rows
        ] == [
            (
                BILLING_METRIC_LLM_INPUT_TOKENS,
                100,
                1,
                "1.2500000000",
            ),
            (
                BILLING_METRIC_LLM_OUTPUT_TOKENS,
                40,
                1,
                "0.7500000000",
            ),
        ]

        other_creator_rows = BillingDailyUsageMetric.query.filter(
            BillingDailyUsageMetric.stat_date == "2026-04-08",
            BillingDailyUsageMetric.creator_bid == "creator-agg-2",
        ).all()
        assert len(other_creator_rows) == 1
        assert (
            other_creator_rows[0].daily_usage_metric_bid == "existing-other-creator-row"
        )


def test_aggregate_daily_usage_metrics_supports_single_usage_ledger_with_multi_metric_metadata(
    billing_daily_usage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.daily_aggregates.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-agg-single-ledger",
    )

    with billing_daily_usage_app.app_context():
        _add_llm_rates()
        _add_usage(
            usage_bid="usage-single-ledger",
            shifu_bid="shifu-agg-1",
            created_at=datetime(2026, 4, 8, 9, 0, 0),
            input_tokens=100,
            output_tokens=40,
        )
        dao.db.session.add(
            CreditLedgerEntry(
                ledger_bid="ledger-usage-single-ledger",
                creator_bid="creator-agg-single-ledger",
                wallet_bid="wallet-creator-agg-single-ledger",
                wallet_bucket_bid="",
                entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
                source_type=CREDIT_SOURCE_TYPE_USAGE,
                source_bid="usage-single-ledger",
                idempotency_key="usage:usage-single-ledger:consume",
                amount=Decimal("-2.0000000000"),
                balance_after=Decimal(0),
                metadata_json={
                    "metric_breakdown": [
                        {
                            "billing_metric_code": BILLING_METRIC_LLM_INPUT_TOKENS,
                            "consumed_credits": "1.2500000000",
                        },
                        {
                            "billing_metric_code": BILLING_METRIC_LLM_OUTPUT_TOKENS,
                            "consumed_credits": "0.7500000000",
                        },
                    ],
                    "bucket_breakdown": [
                        {
                            "wallet_bucket_bid": "bucket-free",
                            "consumed_credits": "2.0000000000",
                        }
                    ],
                },
                created_at=datetime(2026, 4, 8, 9, 1, 0),
                updated_at=datetime(2026, 4, 8, 9, 1, 0),
            )
        )
        dao.db.session.commit()

        payload = aggregate_daily_usage_metrics(
            billing_daily_usage_app,
            stat_date="2026-04-08",
            creator_bid="creator-agg-single-ledger",
            now=datetime(2026, 4, 8, 23, 0, 0),
        )

        creator_rows = (
            BillingDailyUsageMetric.query.filter(
                BillingDailyUsageMetric.stat_date == "2026-04-08",
                BillingDailyUsageMetric.creator_bid == "creator-agg-single-ledger",
            )
            .order_by(BillingDailyUsageMetric.billing_metric.asc())
            .all()
        )

        assert payload["status"] == "aggregated"
        assert payload["usage_count"] == 1
        assert payload["metric_count"] == 2
        assert len(creator_rows) == 2
        assert [
            (
                row.billing_metric,
                int(row.raw_amount or 0),
                int(row.record_count or 0),
                str(row.consumed_credits),
            )
            for row in creator_rows
        ] == [
            (
                BILLING_METRIC_LLM_INPUT_TOKENS,
                100,
                1,
                "1.2500000000",
            ),
            (
                BILLING_METRIC_LLM_OUTPUT_TOKENS,
                40,
                1,
                "0.7500000000",
            ),
        ]


@pytest.mark.parametrize(
    ("cache_price", "posted_input", "include_cache"),
    [
        (0, 75, True),
        (0, None, True),
        (0, 100, False),  # Older input totals already include all cache hits.
        (1, 75, False),
        (None, 75, False),
    ],
)
def test_daily_usage_recovers_only_missing_free_tokens_from_partial_ledger(
    billing_daily_usage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    cache_price: int | None,
    posted_input: int | None,
    include_cache: bool,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.daily_aggregates.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-partial",
    )
    _add_usage(
        usage_bid="partial",
        shifu_bid="shifu-agg-1",
        created_at=datetime(2026, 4, 8, 9),
        input_tokens=100,
        output_tokens=40,
    )
    BillUsageRecord.query.one().input_cache = 25
    if cache_price is not None:
        dao.db.session.add(
            CreditUsageRate(
                rate_bid="cache-window",
                usage_type=BILL_USAGE_TYPE_LLM,
                usage_scene=BILL_USAGE_SCENE_PROD,
                provider="openai",
                model="gpt-4o-mini",
                billing_metric=BILLING_METRIC_LLM_CACHE_TOKENS,
                credits_per_unit=Decimal(cache_price),
                effective_from=datetime(2026, 4, 8),
                effective_to=datetime(2026, 4, 9),
            )
        )
    for metric, amount in (
        (BILLING_METRIC_LLM_INPUT_TOKENS, "-1.25"),
        (BILLING_METRIC_LLM_OUTPUT_TOKENS, "-0.75"),
    ):
        _add_usage_ledger(
            creator_bid="creator-partial",
            usage_bid="partial",
            metric_code=metric,
            amount=Decimal(amount),
            created_at=datetime(2026, 4, 9, 1),
        )
    if posted_input is not None:
        entry = CreditLedgerEntry.query.filter_by(amount=Decimal("-1.25")).one()
        item = entry.metadata_json["metric_breakdown"][0]
        entry.metadata_json = {
            "metric_breakdown": [{**item, "raw_amount": posted_input}]
        }
    dao.db.session.commit()

    aggregate_daily_usage_metrics(
        billing_daily_usage_app, stat_date="2026-04-08", finalize=True
    )
    expected = {
        BILLING_METRIC_LLM_INPUT_TOKENS: (posted_input or 75, 1, Decimal("1.25")),
        BILLING_METRIC_LLM_OUTPUT_TOKENS: (40, 1, Decimal("0.75")),
    }
    if include_cache:
        expected[BILLING_METRIC_LLM_CACHE_TOKENS] = (25, 1, Decimal(0))
    assert {
        row.billing_metric: (row.raw_amount, row.record_count, row.consumed_credits)
        for row in BillingDailyUsageMetric.query.all()
    } == expected
    assert CreditLedgerEntry.query.count() == 2


def test_aggregate_daily_usage_metrics_quantizes_consumed_credits_with_configured_precision(
    billing_daily_usage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.daily_aggregates.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-agg-precision",
    )
    monkeypatch.setattr(
        "flaskr.service.billing.primitives.get_config",
        lambda key, default=None: 2 if key == "BILL_CREDIT_PRECISION" else default,
    )

    with billing_daily_usage_app.app_context():
        _add_llm_rates()
        _add_usage(
            usage_bid="usage-agg-precision",
            shifu_bid="shifu-agg-1",
            created_at=datetime(2026, 4, 8, 9, 0, 0),
            input_tokens=100,
            output_tokens=0,
        )
        _add_usage_ledger(
            creator_bid="creator-agg-precision",
            usage_bid="usage-agg-precision",
            metric_code=BILLING_METRIC_LLM_INPUT_TOKENS,
            amount=Decimal("-1.2350000000"),
            created_at=datetime(2026, 4, 8, 9, 1, 0),
        )
        dao.db.session.commit()

        payload = aggregate_daily_usage_metrics(
            billing_daily_usage_app,
            stat_date="2026-04-08",
            creator_bid="creator-agg-precision",
            now=datetime(2026, 4, 8, 23, 0, 0),
        )

        row = BillingDailyUsageMetric.query.filter(
            BillingDailyUsageMetric.stat_date == "2026-04-08",
            BillingDailyUsageMetric.creator_bid == "creator-agg-precision",
            BillingDailyUsageMetric.billing_metric == BILLING_METRIC_LLM_INPUT_TOKENS,
        ).one()

        assert payload["status"] == "aggregated"
        assert str(row.consumed_credits) == "1.2400000000"


def test_aggregate_daily_usage_metrics_keeps_zero_amount_usage_ledgers(
    billing_daily_usage_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "flaskr.service.billing.daily_aggregates.resolve_usage_creator_bid",
        lambda _app, _usage: "creator-agg-zero-ledger",
    )

    with billing_daily_usage_app.app_context():
        _add_llm_rates()
        _add_usage(
            usage_bid="usage-agg-zero-ledger",
            shifu_bid="shifu-agg-1",
            created_at=datetime(2026, 4, 8, 9, 0, 0),
            input_tokens=100,
            output_tokens=0,
        )
        _add_usage_ledger(
            creator_bid="creator-agg-zero-ledger",
            usage_bid="usage-agg-zero-ledger",
            metric_code=BILLING_METRIC_LLM_INPUT_TOKENS,
            amount=Decimal(0),
            created_at=datetime(2026, 4, 8, 9, 1, 0),
        )
        dao.db.session.commit()

        payload = aggregate_daily_usage_metrics(
            billing_daily_usage_app,
            stat_date="2026-04-08",
            creator_bid="creator-agg-zero-ledger",
            now=datetime(2026, 4, 8, 23, 0, 0),
        )

        rows = BillingDailyUsageMetric.query.filter(
            BillingDailyUsageMetric.stat_date == "2026-04-08",
            BillingDailyUsageMetric.creator_bid == "creator-agg-zero-ledger",
        ).all()

        assert payload["status"] == "aggregated"
        assert payload["usage_count"] == 1
        assert payload["metric_count"] == 1
        assert len(rows) == 1
        assert rows[0].billing_metric == BILLING_METRIC_LLM_INPUT_TOKENS
        assert int(rows[0].raw_amount or 0) == 100
        assert int(rows[0].record_count or 0) == 1
        assert rows[0].consumed_credits == Decimal(0)


def _add_llm_rates() -> None:
    for metric_code in (
        BILLING_METRIC_LLM_INPUT_TOKENS,
        BILLING_METRIC_LLM_OUTPUT_TOKENS,
    ):
        dao.db.session.add(
            CreditUsageRate(
                rate_bid=f"rate-{metric_code}",
                usage_type=BILL_USAGE_TYPE_LLM,
                provider="openai",
                model="gpt-4o-mini",
                usage_scene=BILL_USAGE_SCENE_PROD,
                billing_metric=metric_code,
                unit_size=100,
                credits_per_unit=Decimal("1.0000000000"),
                rounding_mode=CREDIT_ROUNDING_MODE_CEIL,
                effective_from=datetime(2026, 1, 1, 0, 0, 0),
                status=CREDIT_USAGE_RATE_STATUS_ACTIVE,
            )
        )
    dao.db.session.flush()


def _add_usage(
    *,
    usage_bid: str,
    shifu_bid: str,
    created_at: datetime,
    input_tokens: int,
    output_tokens: int,
) -> None:
    dao.db.session.add(
        BillUsageRecord(
            usage_bid=usage_bid,
            user_bid="user-agg-1",
            shifu_bid=shifu_bid,
            usage_type=BILL_USAGE_TYPE_LLM,
            usage_scene=BILL_USAGE_SCENE_PROD,
            provider="openai",
            model="gpt-4o-mini",
            input=input_tokens,
            output=output_tokens,
            total=input_tokens + output_tokens,
            billable=1,
            status=0,
            created_at=created_at,
            updated_at=created_at,
        )
    )
    dao.db.session.flush()


def _add_usage_ledger(
    *,
    creator_bid: str,
    usage_bid: str,
    metric_code: int,
    amount: Decimal,
    created_at: datetime,
) -> None:
    dao.db.session.add(
        CreditLedgerEntry(
            ledger_bid=f"ledger-{usage_bid}-{metric_code}-{created_at.timestamp()}",
            creator_bid=creator_bid,
            wallet_bid=f"wallet-{creator_bid}",
            wallet_bucket_bid=f"bucket-{usage_bid}-{metric_code}",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            source_type=CREDIT_SOURCE_TYPE_USAGE,
            source_bid=usage_bid,
            idempotency_key=f"{usage_bid}:{metric_code}:{created_at.timestamp()}",
            amount=amount,
            balance_after=Decimal(0),
            metadata_json={
                "metric_breakdown": [
                    {
                        "billing_metric_code": metric_code,
                        "consumed_credits": str(-amount),
                    }
                ]
            },
            created_at=created_at,
            updated_at=created_at,
        )
    )
    dao.db.session.flush()


@pytest.mark.usefixtures("billing_daily_usage_app")
def test_usage_adjustments_net_by_original_payer_and_reverse() -> None:
    """A later credit changes consumption on the original usage date."""
    at = datetime(2026, 4, 8, 11)
    code = BILLING_METRIC_LLM_INPUT_TOKENS
    _add_usage(
        usage_bid="use",
        shifu_bid="course",
        created_at=at,
        input_tokens=12,
        output_tokens=0,
    )
    _add_usage_ledger(
        creator_bid="owner",
        usage_bid="use",
        metric_code=code,
        amount=Decimal(-3),
        created_at=at,
    )
    debit = CreditLedgerEntry.query.one()

    def post(
        bid: str, source: str, value: int, *, owner: str = "owner", kind: str = "debit"
    ) -> CreditLedgerEntry:
        row = CreditLedgerEntry(
            creator_bid=owner,
            wallet_bid=debit.wallet_bid,
            ledger_bid=bid,
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
            source_type=CREDIT_SOURCE_TYPE_MANUAL,
            source_bid=source,
            idempotency_key=bid,
            amount=Decimal(value),
            balance_after=Decimal(2),
            metadata_json={
                "issue": "cn3603",
                "scope": "effective-origin-7411",
                "kind": kind,
                "mode": "apply" if value > 0 else "reverse",
                "delta": value * 100,
                "details": {},
            },
            created_at=datetime(2026, 5, 9),
        )
        dao.db.session.add(row)
        dao.db.session.flush()
        return row

    def assert_cost(expected: int) -> None:
        amount = (
            dao.db.session.query(net_ledger_amount())
            .filter(CreditLedgerEntry.id == debit.id)
            .scalar()
        )
        assert amount == -expected
        charges = _load_settled_usage_metrics(
            window_started_at=datetime(2026, 4, 8), window_ended_at=datetime(2026, 4, 9)
        )
        assert charges["use"][code].consumed_credits == expected
        assert debit.amount == -3

    other = post("other", debit.ledger_bid, 2, owner="another")
    post("transfer", debit.ledger_bid, 2, kind="adjustment")
    grant = post("grant", debit.ledger_bid, 2)
    grant.metadata_json = {}
    dao.db.session.flush()
    assert_cost(3)
    credit = post("apply", debit.ledger_bid, 2)
    assert_cost(1)
    assert CreditLedgerEntry.query.filter(correction_filter()).count() == 3
    assert (
        _resolve_operator_credit_display_entry_type(
            credit, metadata=credit.metadata_json
        )
        == "adjustment"
    )
    assert (
        _resolve_operator_credit_display_entry_type(grant, metadata={})
        == "manual_credit"
    )
    post("unrelated", other.ledger_bid, -2)
    assert_cost(1)
    undo = post("undo", credit.ledger_bid, -2)
    assert_cost(3)
    assert (
        _resolve_operator_credit_display_entry_type(undo, metadata=undo.metadata_json)
        == "adjustment"
    )
    undo.deleted = 1
    dao.db.session.flush()
    assert_cost(1)


def test_net_metric_breakdown_preserves_units_and_rejects_wrong_total() -> None:
    """Use the exact per-metric net amounts, without proportional rounding."""
    parts = [
        {"raw_amount": 5, "consumed_credits": "2"},
        {"raw_amount": 8, "consumed_credits": "1"},
    ]
    row = CreditLedgerEntry(
        amount=Decimal(-3), metadata_json={"metric_breakdown": parts}
    )
    net = corrected_metrics(
        row, {"delta": 200, "details": {"net_metric_credits": ["0.25", "0.75"]}}
    )
    assert [x["raw_amount"] for x in net] == [5, 8]
    assert [x["consumed_credits"] for x in net] == [Decimal("0.25"), Decimal("0.75")]
    assert parts[0]["consumed_credits"] == "2"
    with pytest.raises(ValueError, match="Inconsistent"):
        corrected_metrics(
            row, {"delta": 200, "details": {"net_metric_credits": ["1", "1"]}}
        )

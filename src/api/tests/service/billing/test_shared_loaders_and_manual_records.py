"""Verify the shared billing row loaders and the platform-issued row builders."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from flaskr.dao import db
from flaskr.service.billing import queries, wallets
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_PRODUCT_STATUS_ACTIVE,
    BILLING_PRODUCT_STATUS_INACTIVE,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
    CREDIT_BUCKET_STATUS_ACTIVE,
    CREDIT_LEDGER_ENTRY_TYPE_GRANT,
    CREDIT_SOURCE_TYPE_SUBSCRIPTION,
)
from flaskr.service.billing.manual_records import (
    build_manual_paid_order,
    build_manual_subscription,
)
from flaskr.service.billing.models import (
    BillingOrder,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)

from tests.common.fixtures.bill_products import build_billing_product
from tests.common.fixtures.model_factories import build_row

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.service.billing.models import BillingProduct


def _add(row: object) -> object:
    db.session.add(row)
    db.session.commit()
    return row


def _order(**overrides: object) -> BillingOrder:
    values = {
        "bill_order_bid": uuid4().hex,
        "creator_bid": uuid4().hex,
        "product_bid": uuid4().hex,
        "metadata_json": {},
    }
    return _add(build_row(BillingOrder, **{**values, **overrides}))


def _wallet(**overrides: object) -> CreditWallet:
    values = {"wallet_bid": uuid4().hex, "creator_bid": uuid4().hex}
    return _add(build_row(CreditWallet, **{**values, **overrides}))


def _bucket(**overrides: object) -> CreditWalletBucket:
    values = {
        "wallet_bucket_bid": uuid4().hex,
        "wallet_bid": uuid4().hex,
        "creator_bid": uuid4().hex,
        "bucket_category": CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
        "source_type": CREDIT_SOURCE_TYPE_SUBSCRIPTION,
        "source_bid": uuid4().hex,
        "priority": 0,
        "status": CREDIT_BUCKET_STATUS_ACTIVE,
        "effective_from": datetime(2026, 7, 1, 8, 0, 0),
        "metadata_json": {},
    }
    return _add(build_row(CreditWalletBucket, **{**values, **overrides}))


def _ledger(**overrides: object) -> CreditLedgerEntry:
    values = {
        "ledger_bid": uuid4().hex,
        "creator_bid": uuid4().hex,
        "wallet_bid": uuid4().hex,
        "wallet_bucket_bid": uuid4().hex,
        "entry_type": CREDIT_LEDGER_ENTRY_TYPE_GRANT,
        "source_type": CREDIT_SOURCE_TYPE_SUBSCRIPTION,
        "source_bid": uuid4().hex,
        "idempotency_key": f"grant:{uuid4().hex}",
        "metadata_json": {},
    }
    return _add(build_row(CreditLedgerEntry, **{**values, **overrides}))


def _plan_product(*, status: int, deleted: int = 0) -> BillingProduct:
    product = build_billing_product(
        "bill-product-plan-monthly",
        overrides={
            "product_bid": uuid4().hex,
            "product_code": uuid4().hex,
            "status": status,
            "deleted": deleted,
        },
    )
    return _add(product)


def test_order_loader_finds_the_order_and_skips_deleted_rows(app: Flask) -> None:
    with app.app_context():
        order = _order()
        deleted = _order(deleted=1)

        found = queries.load_billing_order_by_bid(order.bill_order_bid)

        assert found is not None
        assert found.id == order.id
        assert queries.load_billing_order_by_bid(deleted.bill_order_bid) is None
        assert queries.load_billing_order_by_bid(uuid4().hex) is None
        # The bid is compared as given: the loader does not trim it.
        assert queries.load_billing_order_by_bid(f" {order.bill_order_bid}") is None


def test_creator_order_loader_requires_the_owning_creator(app: Flask) -> None:
    with app.app_context():
        order = _order()
        deleted = _order(deleted=1)

        found = queries.load_creator_billing_order(
            order.creator_bid, order.bill_order_bid
        )

        assert found is not None
        assert found.id == order.id
        assert (
            queries.load_creator_billing_order(uuid4().hex, order.bill_order_bid)
            is None
        )
        assert (
            queries.load_creator_billing_order(
                deleted.creator_bid, deleted.bill_order_bid
            )
            is None
        )


def test_wallet_loader_finds_the_creator_wallet_and_skips_deleted_rows(
    app: Flask,
) -> None:
    with app.app_context():
        wallet = _wallet()
        deleted = _wallet(deleted=1)

        found = queries.load_credit_wallet(wallet.creator_bid)

        assert found is not None
        assert found.id == wallet.id
        assert queries.load_credit_wallet(deleted.creator_bid) is None
        assert queries.load_credit_wallet(uuid4().hex) is None
        assert queries.load_credit_wallet(f"{wallet.creator_bid} ") is None


def test_bucket_loader_finds_the_bucket_and_skips_deleted_rows(app: Flask) -> None:
    with app.app_context():
        bucket = _bucket()
        deleted = _bucket(deleted=1)

        found = queries.load_credit_bucket_by_bid(bucket.wallet_bucket_bid)

        assert found is not None
        assert found.id == bucket.id
        assert queries.load_credit_bucket_by_bid(deleted.wallet_bucket_bid) is None
        assert queries.load_credit_bucket_by_bid(uuid4().hex) is None


def test_ledger_loader_matches_creator_and_idempotency_key(app: Flask) -> None:
    with app.app_context():
        entry = _ledger()
        deleted = _ledger(deleted=1)

        found = queries.load_ledger_entry_by_idempotency_key(
            entry.creator_bid, entry.idempotency_key
        )

        assert found is not None
        assert found.id == entry.id
        assert (
            queries.load_ledger_entry_by_idempotency_key(
                uuid4().hex, entry.idempotency_key
            )
            is None
        )
        assert (
            queries.load_ledger_entry_by_idempotency_key(
                entry.creator_bid, f"grant:{uuid4().hex}"
            )
            is None
        )
        assert (
            queries.load_ledger_entry_by_idempotency_key(
                deleted.creator_bid, deleted.idempotency_key
            )
            is None
        )


def test_plan_product_loader_trims_the_bid_and_honors_active_only(app: Flask) -> None:
    with app.app_context():
        active = _plan_product(status=BILLING_PRODUCT_STATUS_ACTIVE)
        inactive = _plan_product(status=BILLING_PRODUCT_STATUS_INACTIVE)
        deleted = _plan_product(status=BILLING_PRODUCT_STATUS_ACTIVE, deleted=1)
        topup = _add(
            build_billing_product(
                "bill-product-topup-small",
                overrides={"product_bid": uuid4().hex, "product_code": uuid4().hex},
            )
        )

        assert queries.load_plan_product_by_bid(active.product_bid).id == active.id
        assert (
            queries.load_plan_product_by_bid(f"  {active.product_bid} ").id == active.id
        )
        assert (
            queries.load_plan_product_by_bid(active.product_bid, active_only=True).id
            == active.id
        )
        # An inactive plan is still a plan, but not an active one.
        assert queries.load_plan_product_by_bid(inactive.product_bid).id == inactive.id
        assert (
            queries.load_plan_product_by_bid(inactive.product_bid, active_only=True)
            is None
        )
        assert queries.load_plan_product_by_bid(deleted.product_bid) is None
        assert queries.load_plan_product_by_bid(topup.product_bid) is None
        assert queries.load_plan_product_by_bid("") is None
        assert queries.load_plan_product_by_bid("   ", active_only=True) is None


def test_wallet_creation_returns_the_existing_wallet_or_an_empty_new_one(
    app: Flask,
) -> None:
    with app.app_context():
        creator_bid = uuid4().hex

        created = wallets.load_or_create_credit_wallet(app, creator_bid)
        db.session.commit()

        assert created.creator_bid == creator_bid
        assert created.wallet_bid
        assert created.available_credits == Decimal(0)
        assert created.reserved_credits == Decimal(0)
        assert created.lifetime_granted_credits == Decimal(0)
        assert created.lifetime_consumed_credits == Decimal(0)
        assert created.last_settled_usage_id == 0
        assert created.version == 0

        again = wallets.load_or_create_credit_wallet(app, creator_bid)

        assert again.id == created.id
        assert CreditWallet.query.filter_by(creator_bid=creator_bid).count() == 1


def test_private_wallet_creation_trims_the_creator_bid(app: Flask) -> None:
    with app.app_context():
        creator_bid = uuid4().hex

        created = wallets._load_or_create_credit_wallet(app, f"  {creator_bid} ")
        db.session.commit()

        assert created.creator_bid == creator_bid
        assert wallets._load_or_create_credit_wallet(app, creator_bid).id == created.id


def test_manual_subscription_is_a_draft_platform_issued_period() -> None:
    period_start_at = datetime(2026, 7, 1, 8, 0, 0)
    period_end_at = datetime(2026, 7, 31, 15, 59, 59)

    subscription = build_manual_subscription(
        subscription_bid="subscription-1",
        creator_bid="creator-1",
        product_bid="product-1",
        period_start_at=period_start_at,
        period_end_at=period_end_at,
        metadata_json={"source": "test"},
    )

    assert subscription.subscription_bid == "subscription-1"
    assert subscription.creator_bid == "creator-1"
    assert subscription.product_bid == "product-1"
    assert subscription.status == BILLING_SUBSCRIPTION_STATUS_DRAFT
    assert subscription.billing_provider == "manual"
    assert subscription.provider_subscription_id == ""
    assert subscription.provider_customer_id == ""
    assert subscription.billing_anchor_at == period_start_at
    assert subscription.current_period_start_at == period_start_at
    assert subscription.current_period_end_at == period_end_at
    assert subscription.grace_period_end_at is None
    assert subscription.cancel_at_period_end == 0
    assert subscription.next_product_bid == ""
    assert subscription.last_renewed_at is None
    assert subscription.last_failed_at is None
    assert subscription.metadata_json == {"source": "test"}


@pytest.mark.parametrize(
    ("reference", "expected_reference"),
    [
        pytest.param(None, "", id="default-reference"),
        pytest.param("manual-grant:request-1", "manual-grant:request-1", id="given"),
    ],
)
def test_manual_order_is_paid_in_full_at_zero_amount(
    reference: str | None, expected_reference: str
) -> None:
    paid_at = datetime(2026, 7, 1, 8, 0, 0)
    extra = {} if reference is None else {"provider_reference_id": reference}

    order = build_manual_paid_order(
        bill_order_bid="order-1",
        creator_bid="creator-1",
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        product_bid="product-1",
        subscription_bid="subscription-1",
        currency="USD",
        paid_at=paid_at,
        metadata_json={"checkout_type": "manual_grant"},
        **extra,
    )

    assert order.bill_order_bid == "order-1"
    assert order.creator_bid == "creator-1"
    assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    assert order.order_type != BILLING_ORDER_TYPE_SUBSCRIPTION_START
    assert order.product_bid == "product-1"
    assert order.subscription_bid == "subscription-1"
    assert order.currency == "USD"
    assert order.payable_amount == 0
    assert order.paid_amount == 0
    assert order.payment_provider == "manual"
    assert order.channel == "manual"
    assert order.provider_reference_id == expected_reference
    assert order.status == BILLING_ORDER_STATUS_PAID
    assert order.paid_at == paid_at
    assert order.metadata_json == {"checkout_type": "manual_grant"}

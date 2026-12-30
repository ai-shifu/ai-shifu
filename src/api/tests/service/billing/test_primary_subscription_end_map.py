"""Pin which subscription supplies a creator's plan end date on a page of creators."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from flaskr.dao import db
from flaskr.service.billing.api import (
    load_primary_active_subscription,
    load_primary_active_subscription_end_map,
)
from flaskr.service.billing.consts import (
    BILLING_PRODUCT_TYPE_PLAN,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    BILLING_SUBSCRIPTION_STATUS_EXPIRED,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
)
from flaskr.service.billing.models import BillingProduct, BillingSubscription

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask import Flask

_end_map = load_primary_active_subscription_end_map

_AS_OF = datetime(2026, 6, 15, 12, 0, 0)


@pytest.fixture
def creator(app: Flask) -> Iterator[str]:
    with app.app_context():
        yield uuid.uuid4().hex
        db.session.rollback()


def _product(sort_order: int, *, deleted: int = 0) -> str:
    product_bid = uuid.uuid4().hex
    db.session.add(
        BillingProduct(
            product_bid=product_bid,
            product_code=product_bid,
            product_type=BILLING_PRODUCT_TYPE_PLAN,
            sort_order=sort_order,
            deleted=deleted,
        )
    )
    return product_bid


def _subscription(
    creator_bid: str, *, ends_in_days: float | None = 30, **overrides: object
) -> BillingSubscription:
    values: dict[str, object] = {
        "subscription_bid": uuid.uuid4().hex,
        "creator_bid": creator_bid,
        "product_bid": "",
        "status": BILLING_SUBSCRIPTION_STATUS_ACTIVE,
        "current_period_start_at": _AS_OF - timedelta(days=1),
        "current_period_end_at": (
            None if ends_in_days is None else _AS_OF + timedelta(days=ends_in_days)
        ),
    }
    values.update(overrides)
    row = BillingSubscription(**values)
    db.session.add(row)
    db.session.flush()
    return row


def _ends(days: float) -> datetime:
    return _AS_OF + timedelta(days=days)


def test_the_plan_with_the_higher_sort_order_wins_over_a_later_end(
    creator: str,
) -> None:
    _subscription(creator, product_bid=_product(10), ends_in_days=9)
    _subscription(creator, product_bid=_product(20), ends_in_days=3)

    assert _end_map([creator], as_of=_AS_OF) == {creator: _ends(3)}


@pytest.mark.parametrize("unranked", ["no product", "unknown product", "deleted"])
def test_a_subscription_without_a_usable_product_ranks_below_any_plan(
    unranked: str, creator: str
) -> None:
    product_bid = {
        "no product": "",
        "unknown product": uuid.uuid4().hex,
        "deleted": _product(99, deleted=1),
    }[unranked]
    _subscription(creator, product_bid=product_bid, ends_in_days=9)
    _subscription(creator, product_bid=_product(0), ends_in_days=3)

    assert _end_map([creator], as_of=_AS_OF) == {creator: _ends(3)}


def test_between_equal_plans_the_later_end_wins(creator: str) -> None:
    product_bid = _product(5)
    _subscription(creator, product_bid=product_bid, ends_in_days=3)
    _subscription(creator, product_bid=product_bid, ends_in_days=9)
    _subscription(creator, product_bid=product_bid, ends_in_days=6)

    assert _end_map([creator], as_of=_AS_OF) == {creator: _ends(9)}


@pytest.mark.parametrize(
    ("overrides", "counts"),
    [
        ({"status": BILLING_SUBSCRIPTION_STATUS_ACTIVE}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_PAST_DUE}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_PAUSED}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_DRAFT}, True),
        ({"status": BILLING_SUBSCRIPTION_STATUS_CANCELED}, False),
        ({"status": BILLING_SUBSCRIPTION_STATUS_EXPIRED}, False),
        ({"deleted": 1}, False),
        ({"current_period_start_at": None}, True),
        ({"current_period_start_at": _AS_OF}, True),
        ({"current_period_start_at": _AS_OF + timedelta(seconds=1)}, False),
        ({"ends_in_days": None}, False),
        ({"ends_in_days": 0}, False),
        ({"ends_in_days": -1}, False),
    ],
)
def test_only_a_subscription_whose_period_covers_the_moment_counts(
    overrides: dict[str, object], counts: bool, creator: str
) -> None:
    _subscription(creator, **{"ends_in_days": 7, **overrides})

    assert _end_map([creator], as_of=_AS_OF) == ({creator: _ends(7)} if counts else {})
    # The lookup for one creator applies the same filter.
    single = load_primary_active_subscription(creator, as_of=_AS_OF)
    assert (single is not None) == counts


def test_each_creator_of_a_page_gets_their_own_plan_end(creator: str) -> None:
    second = uuid.uuid4().hex
    without_plan = uuid.uuid4().hex
    not_asked = uuid.uuid4().hex
    _subscription(creator, product_bid=_product(1), ends_in_days=4)
    _subscription(creator, product_bid=_product(2), ends_in_days=2)
    _subscription(second, ends_in_days=8)
    _subscription(without_plan, status=BILLING_SUBSCRIPTION_STATUS_EXPIRED)
    _subscription(not_asked, ends_in_days=5)

    result = _end_map(
        [f" {creator} ", "", None, second, without_plan, second], as_of=_AS_OF
    )

    assert result == {creator: _ends(2), second: _ends(8)}


def test_no_creator_means_no_query_and_no_result(creator: str) -> None:
    _subscription(creator)

    assert _end_map([], as_of=_AS_OF) == {}
    assert _end_map(["", None], as_of=_AS_OF) == {}


def test_the_page_pick_is_the_subscription_the_single_lookup_returns(
    creator: str,
) -> None:
    low, high = _product(1), _product(7)
    _subscription(creator, product_bid=low, ends_in_days=20)
    _subscription(creator, product_bid=high, ends_in_days=2)
    _subscription(creator, product_bid=high, ends_in_days=11)
    _subscription(creator, product_bid=high, ends_in_days=11)
    _subscription(
        creator,
        product_bid=high,
        ends_in_days=40,
        status=BILLING_SUBSCRIPTION_STATUS_EXPIRED,
    )

    single = load_primary_active_subscription(creator, as_of=_AS_OF)

    assert single is not None
    assert single.current_period_end_at == _ends(11)
    assert _end_map([creator], as_of=_AS_OF) == {creator: _ends(11)}

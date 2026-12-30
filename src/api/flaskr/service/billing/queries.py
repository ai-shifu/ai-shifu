"""Query, filter, and pagination helpers for billing surfaces."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.dao import db
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.util.datetime import NAIVE_DATETIME_MIN, now_utc, parse_naive_utc
from sqlalchemy import case, or_

from .consts import (
    ACTIVE_SUBSCRIPTION_STATUSES,
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_INIT,
    BILLING_ORDER_STATUS_LABELS,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_PRODUCT_STATUS_ACTIVE,
    BILLING_PRODUCT_TYPE_PLAN,
    BILLING_RENEWAL_EVENT_STATUS_FAILED,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
    BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    BILLING_SUBSCRIPTION_STATUS_LABELS,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
    RENEWING_SUBSCRIPTION_STATUSES,
)
from .models import (
    BillingDailyLedgerSummary,
    BillingDailyUsageMetric,
    BillingDomainBinding,
    BillingEntitlement,
    BillingOrder,
    BillingProduct,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)
from .payment_policy import (
    ALIPAY_PROVIDER,
    LEGACY_PINGXX_PROVIDER,
    MANUAL_PROVIDER,
    STRIPE_PROVIDER,
    WECHATPAY_PROVIDER,
)
from .primitives import coerce_datetime, normalize_bid
from .value_objects import PageWindow

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from sqlalchemy.sql.elements import ColumnElement

_ACTIVE_SUBSCRIPTION_STATUSES = ACTIVE_SUBSCRIPTION_STATUSES

_SUBSCRIPTION_STATUS_CODES_BY_LABEL = {
    label: code for code, label in BILLING_SUBSCRIPTION_STATUS_LABELS.items()
}

_ORDER_STATUS_CODES_BY_LABEL = {
    label: code for code, label in BILLING_ORDER_STATUS_LABELS.items()
}


def normalize_stat_date_filter(value: object, *, parameter_name: str) -> str:
    """Normalize stat date filter."""
    normalized_value = normalize_bid(value)
    if not normalized_value:
        return ""
    try:
        parse_naive_utc(normalized_value, "%Y-%m-%d")
    except ValueError:
        raise_param_error(parameter_name)
    return normalized_value


def normalize_payment_provider_hint(value: object) -> str:
    """Normalize payment provider hint."""
    provider = str(value or "").strip().lower()
    if not provider:
        return ""
    if provider not in {
        STRIPE_PROVIDER,
        LEGACY_PINGXX_PROVIDER,
        ALIPAY_PROVIDER,
        WECHATPAY_PROVIDER,
    }:
        raise_error("server.pay.payChannelNotSupport")
    return provider


def load_subscription_by_bid(subscription_bid: str) -> BillingSubscription | None:
    """Load subscription by BID."""
    normalized_subscription_bid = normalize_bid(subscription_bid)
    if not normalized_subscription_bid:
        return None
    return (
        BillingSubscription.query.filter(
            BillingSubscription.deleted == 0,
            BillingSubscription.subscription_bid == normalized_subscription_bid,
        )
        .order_by(BillingSubscription.id.desc())
        .first()
    )


def load_billing_order_by_bid(bill_order_bid: str) -> BillingOrder | None:
    """Load the newest non-deleted order with this bid, used as given."""
    return (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.bill_order_bid == bill_order_bid,
        )
        .order_by(BillingOrder.id.desc())
        .first()
    )


def load_creator_billing_order(
    creator_bid: str,
    bill_order_bid: str,
) -> BillingOrder | None:
    """Load the newest non-deleted order of a creator, bids used as given."""
    return (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == creator_bid,
            BillingOrder.bill_order_bid == bill_order_bid,
        )
        .order_by(BillingOrder.id.desc())
        .first()
    )


def load_credit_wallet(creator_bid: str) -> CreditWallet | None:
    """Load the newest non-deleted wallet of a creator, bid used as given."""
    return (
        CreditWallet.query.filter(
            CreditWallet.deleted == 0,
            CreditWallet.creator_bid == creator_bid,
        )
        .order_by(CreditWallet.id.desc())
        .first()
    )


def load_credit_bucket_by_bid(wallet_bucket_bid: str) -> CreditWalletBucket | None:
    """Load the newest non-deleted credit bucket with this bid, used as given."""
    return (
        CreditWalletBucket.query.filter(
            CreditWalletBucket.deleted == 0,
            CreditWalletBucket.wallet_bucket_bid == wallet_bucket_bid,
        )
        .order_by(CreditWalletBucket.id.desc())
        .first()
    )


def load_ledger_entry_by_idempotency_key(
    creator_bid: str,
    idempotency_key: str,
) -> CreditLedgerEntry | None:
    """Load the newest non-deleted ledger entry a creator has for this key."""
    return (
        CreditLedgerEntry.query.filter(
            CreditLedgerEntry.deleted == 0,
            CreditLedgerEntry.creator_bid == creator_bid,
            CreditLedgerEntry.idempotency_key == idempotency_key,
        )
        .order_by(CreditLedgerEntry.id.desc())
        .first()
    )


def load_plan_product_by_bid(
    product_bid: str,
    *,
    active_only: bool = False,
) -> BillingProduct | None:
    """Load the newest non-deleted plan product, optionally only when active."""
    normalized_product_bid = normalize_bid(product_bid)
    if not normalized_product_bid:
        return None
    query = BillingProduct.query.filter(
        BillingProduct.deleted == 0,
        BillingProduct.product_bid == normalized_product_bid,
        BillingProduct.product_type == BILLING_PRODUCT_TYPE_PLAN,
    )
    if active_only:
        query = query.filter(BillingProduct.status == BILLING_PRODUCT_STATUS_ACTIVE)
    return query.order_by(BillingProduct.id.desc()).first()


def load_latest_billing_order_by_subscription(
    subscription_bid: str,
) -> BillingOrder | None:
    """Load latest billing order by subscription."""
    normalized_subscription_bid = normalize_bid(subscription_bid)
    if not normalized_subscription_bid:
        return None
    return (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.subscription_bid == normalized_subscription_bid,
            # An unissued gift cannot be the target of a payment webhook.
            ~(
                (BillingOrder.status == BILLING_ORDER_STATUS_INIT)
                & (BillingOrder.payment_provider == MANUAL_PROVIDER)
            ),
        )
        .order_by(BillingOrder.created_at.desc(), BillingOrder.id.desc())
        .first()
    )


def load_latest_subscription_renewal_order(
    subscription_bid: str,
    *,
    statuses: tuple[int, ...] | None = None,
) -> BillingOrder | None:
    """Load latest subscription renewal order."""
    normalized_subscription_bid = normalize_bid(subscription_bid)
    if not normalized_subscription_bid:
        return None
    query = BillingOrder.query.filter(
        BillingOrder.deleted == 0,
        BillingOrder.subscription_bid == normalized_subscription_bid,
        BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    )
    if statuses:
        query = query.filter(BillingOrder.status.in_(statuses))
    return query.order_by(
        BillingOrder.created_at.desc(), BillingOrder.id.desc()
    ).first()


def extract_order_metadata_datetime(metadata: object, key: str) -> datetime | None:
    """Extract order metadata datetime."""
    if not isinstance(metadata, dict):
        return None
    return coerce_datetime(metadata.get(key))


def extract_resolved_order_cycle_start_at(metadata: object) -> datetime | None:
    """Extract resolved order cycle start at."""
    return extract_order_metadata_datetime(
        metadata,
        "applied_cycle_start_at",
    ) or extract_order_metadata_datetime(
        metadata, BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY
    )


def extract_resolved_order_cycle_end_at(metadata: object) -> datetime | None:
    """Extract resolved order cycle end at."""
    return extract_order_metadata_datetime(
        metadata,
        "applied_cycle_end_at",
    ) or extract_order_metadata_datetime(
        metadata, BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY
    )


def load_subscription_renewal_order_by_cycle(
    subscription_bid: str,
    *,
    cycle_start_at: datetime | None = None,
    cycle_end_at: datetime | None = None,
    statuses: tuple[int, ...] | None = None,
) -> BillingOrder | None:
    """Load subscription renewal order by cycle."""
    normalized_subscription_bid = normalize_bid(subscription_bid)
    if not normalized_subscription_bid:
        return None
    query = BillingOrder.query.filter(
        BillingOrder.deleted == 0,
        BillingOrder.subscription_bid == normalized_subscription_bid,
        BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    )
    if statuses:
        query = query.filter(BillingOrder.status.in_(statuses))
    rows = query.order_by(BillingOrder.created_at.desc(), BillingOrder.id.desc()).all()
    for row in rows:
        metadata = row.metadata_json if isinstance(row.metadata_json, dict) else {}
        expected_start = extract_order_metadata_datetime(
            metadata, BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY
        )
        expected_end = extract_order_metadata_datetime(
            metadata, BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY
        )
        if cycle_start_at is not None and expected_start != cycle_start_at:
            continue
        if cycle_end_at is not None and expected_end != cycle_end_at:
            continue
        return row
    return None


def _plan_sort_order() -> ColumnElement[int]:
    """Rank a subscription by its plan; without a live product it ranks last."""
    return case(
        (BillingProduct.sort_order.is_(None), -1),
        else_=BillingProduct.sort_order,
    )


def _live_plan_join() -> ColumnElement[bool]:
    return (BillingProduct.product_bid == BillingSubscription.product_bid) & (
        BillingProduct.deleted == 0
    )


def _active_period_conditions(as_of: datetime) -> tuple[ColumnElement[bool], ...]:
    """Conditions of a subscription that entitles its creator at ``as_of``."""
    return (
        BillingSubscription.status.in_(_ACTIVE_SUBSCRIPTION_STATUSES),
        or_(
            BillingSubscription.current_period_start_at.is_(None),
            BillingSubscription.current_period_start_at <= as_of,
        ),
        BillingSubscription.current_period_end_at.isnot(None),
        BillingSubscription.current_period_end_at > as_of,
    )


def load_primary_active_subscription(
    creator_bid: str,
    *,
    as_of: datetime | None = None,
    for_update: bool = False,
) -> BillingSubscription | None:
    """Load primary active subscription."""
    normalized_creator_bid = normalize_bid(creator_bid)
    if not normalized_creator_bid:
        return None

    resolved_at = as_of or now_utc()
    query = (
        BillingSubscription.query.outerjoin(BillingProduct, _live_plan_join())
        .filter(
            BillingSubscription.deleted == 0,
            BillingSubscription.creator_bid == normalized_creator_bid,
            *_active_period_conditions(resolved_at),
        )
        .order_by(
            _plan_sort_order().desc(),
            BillingSubscription.current_period_end_at.desc(),
            BillingSubscription.created_at.desc(),
            BillingSubscription.id.desc(),
        )
    )
    if for_update:
        query = query.populate_existing().with_for_update(of=BillingSubscription)
    return query.first()


def load_primary_active_subscription_end_map(
    creator_bids: Sequence[str],
    *,
    as_of: datetime,
) -> dict[str, datetime]:
    """Map each creator to the period end of their primary active subscription.

    The answer of ``load_primary_active_subscription`` for a whole page of
    creators, without one query per creator. A creator with no such
    subscription is left out.
    """
    normalized_creator_bids = [
        str(creator_bid or "").strip() for creator_bid in creator_bids if creator_bid
    ]
    if not normalized_creator_bids:
        return {}
    # One IN(...) query for the whole page; the pick per creator below applies
    # the ordering of load_primary_active_subscription (plan sort order, then
    # latest period end, then latest created/id) to the same rows.
    rows = (
        db.session.query(
            BillingSubscription.creator_bid,
            BillingSubscription.current_period_end_at,
            _plan_sort_order().label("product_sort_order"),
            BillingSubscription.created_at,
            BillingSubscription.id,
        )
        .outerjoin(BillingProduct, _live_plan_join())
        .filter(
            BillingSubscription.deleted == 0,
            BillingSubscription.creator_bid.in_(normalized_creator_bids),
            *_active_period_conditions(as_of),
        )
        .all()
    )
    best_by_creator: dict[str, tuple] = {}
    for row in rows:
        sort_key = (
            row.product_sort_order if row.product_sort_order is not None else -1,
            row.current_period_end_at,
            row.created_at or NAIVE_DATETIME_MIN,
            row.id,
        )
        current = best_by_creator.get(row.creator_bid)
        if current is None or sort_key > current[0]:
            best_by_creator[row.creator_bid] = (sort_key, row.current_period_end_at)
    return {
        creator_bid: period_end
        for creator_bid, (_, period_end) in best_by_creator.items()
    }


def load_renewing_subscriptions(creator_bid: str) -> list[BillingSubscription]:
    """Load the subscriptions of a creator that would still renew.

    The bid is matched as given: the caller normalizes it.
    """
    return BillingSubscription.query.filter(
        BillingSubscription.creator_bid == creator_bid,
        BillingSubscription.status.in_(RENEWING_SUBSCRIPTION_STATUSES),
        BillingSubscription.cancel_at_period_end == 0,
        BillingSubscription.deleted == 0,
    ).all()


def load_current_subscription(creator_bid: str) -> BillingSubscription | None:
    """Load current subscription."""
    normalized_creator_bid = normalize_bid(creator_bid)
    if not normalized_creator_bid:
        return None

    prioritized = load_primary_active_subscription(normalized_creator_bid)
    if prioritized is not None:
        return prioritized
    return (
        BillingSubscription.query.filter(
            BillingSubscription.deleted == 0,
            BillingSubscription.creator_bid == normalized_creator_bid,
        )
        .order_by(BillingSubscription.created_at.desc(), BillingSubscription.id.desc())
        .first()
    )


def load_billing_product_by_bid(product_bid: str) -> BillingProduct | None:
    """Load the newest non-deleted billing product for a product bid."""
    normalized_product_bid = normalize_bid(product_bid)
    if not normalized_product_bid:
        return None
    return (
        BillingProduct.query.filter(
            BillingProduct.deleted == 0,
            BillingProduct.product_bid == normalized_product_bid,
        )
        .order_by(BillingProduct.id.desc())
        .first()
    )


def load_product_code_map(product_bids: list[str]) -> dict[str, str]:
    """Load product code map."""
    normalized_bids = [bid for bid in product_bids if bid]
    if not normalized_bids:
        return {}
    rows = (
        BillingProduct.query.filter(
            BillingProduct.deleted == 0,
            BillingProduct.product_bid.in_(normalized_bids),
        )
        .order_by(BillingProduct.id.desc())
        .all()
    )
    return {row.product_bid: row.product_code for row in rows}


def load_product_name_key_map(product_bids: list[str]) -> dict[str, str]:
    """Load product display-name keys, including inactive products."""
    normalized_bids = [bid for bid in product_bids if bid]
    if not normalized_bids:
        return {}
    rows = (
        BillingProduct.query.filter(
            BillingProduct.deleted == 0,
            BillingProduct.product_bid.in_(normalized_bids),
        )
        .order_by(BillingProduct.id.desc())
        .all()
    )
    return {row.product_bid: str(row.display_name_i18n_key or "") for row in rows}


def load_wallet_map(creator_bids: list[str]) -> dict[str, CreditWallet]:
    """Load wallet map."""
    normalized_creator_bids = [normalize_bid(bid) for bid in creator_bids if bid]
    if not normalized_creator_bids:
        return {}
    rows = (
        CreditWallet.query.filter(
            CreditWallet.deleted == 0,
            CreditWallet.creator_bid.in_(normalized_creator_bids),
        )
        .order_by(CreditWallet.creator_bid.asc(), CreditWallet.id.desc())
        .all()
    )
    payload: dict[str, CreditWallet] = {}
    for row in rows:
        payload.setdefault(row.creator_bid, row)
    return payload


def load_latest_renewal_event_map(
    subscription_bids: list[str],
) -> dict[str, BillingRenewalEvent]:
    """Load latest renewal event map."""
    normalized_subscription_bids = [
        normalize_bid(bid) for bid in subscription_bids if bid
    ]
    if not normalized_subscription_bids:
        return {}
    rows = (
        BillingRenewalEvent.query.filter(
            BillingRenewalEvent.deleted == 0,
            BillingRenewalEvent.subscription_bid.in_(normalized_subscription_bids),
            BillingRenewalEvent.event_type
            != BILLING_RENEWAL_EVENT_TYPE_OPERATOR_PLAN_GRANT,
        )
        .order_by(
            BillingRenewalEvent.subscription_bid.asc(),
            BillingRenewalEvent.scheduled_at.desc(),
            BillingRenewalEvent.id.desc(),
        )
        .all()
    )
    payload: dict[str, BillingRenewalEvent] = {}
    for row in rows:
        payload.setdefault(row.subscription_bid, row)
    return payload


def load_admin_creator_bids(*, creator_bid: str = "") -> list[str]:
    """Load admin creator bids."""
    normalized_creator_bid = normalize_bid(creator_bid)
    if normalized_creator_bid:
        return [normalized_creator_bid]

    creator_bids: set[str] = set()
    creator_columns = (
        (BillingEntitlement, BillingEntitlement.creator_bid),
        (BillingSubscription, BillingSubscription.creator_bid),
        (BillingOrder, BillingOrder.creator_bid),
        (BillingDomainBinding, BillingDomainBinding.creator_bid),
        (CreditWallet, CreditWallet.creator_bid),
        (BillingDailyUsageMetric, BillingDailyUsageMetric.creator_bid),
        (BillingDailyLedgerSummary, BillingDailyLedgerSummary.creator_bid),
    )
    for model, column in creator_columns:
        rows = (
            db.session.query(column)
            .filter(model.deleted == 0, column != "")
            .distinct()
            .all()
        )
        creator_bids.update(
            normalized
            for normalized in (normalize_bid(row[0]) for row in rows)
            if normalized
        )
    return sorted(creator_bids)


def subscription_has_attention(
    row: BillingSubscription,
    *,
    renewal_event: BillingRenewalEvent | None,
) -> bool:
    """Return whether subscription has attention."""
    if row.status in {
        BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
        BILLING_SUBSCRIPTION_STATUS_PAUSED,
        BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    }:
        return True
    if renewal_event is None:
        return False
    if renewal_event.status in {
        BILLING_RENEWAL_EVENT_STATUS_PENDING,
        BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
        BILLING_RENEWAL_EVENT_STATUS_FAILED,
    }:
        return True
    return bool(str(renewal_event.last_error or "").strip())


def resolve_subscription_status_filter(value: str) -> int | None:
    """Resolve subscription status filter."""
    normalized_value = normalize_bid(value)
    if not normalized_value:
        return None
    if normalized_value not in _SUBSCRIPTION_STATUS_CODES_BY_LABEL:
        raise_param_error("status")
    return _SUBSCRIPTION_STATUS_CODES_BY_LABEL[normalized_value]


def resolve_order_status_filter(value: str) -> int | None:
    """Resolve order status filter."""
    normalized_value = normalize_bid(value)
    if not normalized_value:
        return None
    if normalized_value not in _ORDER_STATUS_CODES_BY_LABEL:
        raise_param_error("status")
    return _ORDER_STATUS_CODES_BY_LABEL[normalized_value]


def build_page_payload(
    query: object, *, page_index: int, page_size: int, serializer: object
) -> PageWindow[object]:
    """Build page payload."""
    total = query.order_by(None).count()
    if total == 0:
        return PageWindow(
            items=[],
            page=page_index,
            page_count=0,
            page_size=page_size,
            total=0,
        )

    page_count = (total + page_size - 1) // page_size
    resolved_page = min(page_index, max(page_count, 1))
    offset = (resolved_page - 1) * page_size
    rows = query.offset(offset).limit(page_size).all()
    return PageWindow(
        items=[serializer(row) for row in rows],
        page=resolved_page,
        page_count=page_count,
        page_size=page_size,
        total=total,
    )


def build_list_page_payload(
    items: list[object],
    *,
    page_index: int,
    page_size: int,
) -> PageWindow[object]:
    """Build list page payload."""
    total = len(items)
    if total == 0:
        return PageWindow(
            items=[],
            page=page_index,
            page_count=0,
            page_size=page_size,
            total=0,
        )

    page_count = (total + page_size - 1) // page_size
    resolved_page = min(page_index, max(page_count, 1))
    offset = (resolved_page - 1) * page_size
    return PageWindow(
        items=items[offset : offset + page_size],
        page=resolved_page,
        page_count=page_count,
        page_size=page_size,
        total=total,
    )

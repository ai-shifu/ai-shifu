"""Resolve when the credits granted by a billing order start and expire."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .consts import (
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
)
from .cycle_transitions import (
    resolve_order_effective_from as _resolve_order_effective_from,
)
from .cycle_transitions import resolve_order_effective_to as _resolve_order_effective_to
from .cycles import calculate_billing_cycle_end as _calc_provider_cycle_end
from .cycles import (
    calculate_self_managed_billing_cycle_end as _calc_self_managed_cycle_end,
)
from .plan_placement import keep_running_period_end
from .queries import (
    load_primary_active_subscription as _load_primary_active_subscription,
)
from .queries import load_subscription_by_bid as _load_subscription_by_bid
from .subscriptions import is_self_managed_billing_provider

if TYPE_CHECKING:
    from datetime import datetime

    from .models import BillingOrder, BillingProduct, BillingSubscription


def load_effective_topup_subscription(
    creator_bid: str,
    *,
    as_of: datetime | None = None,
) -> BillingSubscription | None:
    """Load effective topup subscription."""
    return _load_primary_active_subscription(creator_bid, as_of=as_of)


def resolve_credit_bucket_effective_to(
    *,
    order: BillingOrder,
    product: BillingProduct,
    effective_from: datetime,
) -> datetime | None:
    """Return when the credits granted by an order expire, or None when they do not."""
    return _keep_running_period_end(
        order=order,
        effective_from=effective_from,
        effective_to=_resolve_own_effective_to(
            order=order,
            product=product,
            effective_from=effective_from,
        ),
    )


def _keep_running_period_end(
    *,
    order: BillingOrder,
    effective_from: datetime,
    effective_to: datetime | None,
) -> datetime | None:
    """Apply the extend-only rule to an order that starts a plan now."""
    if (
        effective_to is None
        or not order.subscription_bid
        or order.order_type
        not in (
            BILLING_ORDER_TYPE_SUBSCRIPTION_START,
            BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        )
        or not _is_self_managed_billing_order(order)
    ):
        return effective_to
    return keep_running_period_end(
        _load_subscription_by_bid(order.subscription_bid),
        effective_from=effective_from,
        effective_to=effective_to,
    )


def _resolve_own_effective_to(
    *,
    order: BillingOrder,
    product: BillingProduct,
    effective_from: datetime,
) -> datetime | None:
    return _resolve_order_effective_to(
        order=order,
        product=product,
        effective_from=effective_from,
        load_subscription_by_bid=_load_subscription_by_bid,
        resolve_topup_effective_to=lambda creator_bid, from_at: (
            _resolve_topup_bucket_effective_to(
                creator_bid=creator_bid,
                effective_from=from_at,
            )
        ),
        is_self_managed_order=_is_self_managed_billing_order,
        calculate_provider_cycle_end=lambda resolved_product, cycle_start_at: (
            _calc_provider_cycle_end(
                resolved_product,
                cycle_start_at=cycle_start_at,
            )
        ),
        calculate_self_managed_cycle_end=lambda resolved_product, cycle_start_at: (
            _calc_self_managed_cycle_end(
                resolved_product,
                cycle_start_at=cycle_start_at,
            )
        ),
    )


def _is_self_managed_billing_order(order: BillingOrder) -> bool:
    return is_self_managed_billing_provider(order.payment_provider)


def _resolve_topup_bucket_effective_to(
    *,
    creator_bid: str,
    effective_from: datetime,
) -> datetime | None:
    subscription = load_effective_topup_subscription(
        creator_bid,
        as_of=effective_from,
    )
    if subscription is None:
        return None
    return subscription.current_period_end_at


def resolve_credit_bucket_effective_from(
    *,
    order: BillingOrder,
    default_effective_from: datetime,
) -> datetime:
    """Return when the credits granted by an order start to count."""
    return _resolve_order_effective_from(
        order=order,
        default_effective_from=default_effective_from,
        load_subscription_by_bid=_load_subscription_by_bid,
    )

"""Subscription cancel, resume, renewal orders and lifecycle events."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_error
from flaskr.service.order.payment_providers import get_payment_provider
from flaskr.util.datetime import now_utc, to_utc_iso
from flaskr.util.uuid import generate_id

from .consts import (
    BILLING_CHECKOUT_TYPE_CACHE_OVERCHARGE_BONUS_PLAN,
    BILLING_CHECKOUT_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
    BILLING_RENEWAL_EVENT_TYPE_RETRY,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_SUBSCRIPTION_STATUS_PAUSED,
    ENDED_SUBSCRIPTION_STATUSES,
    LIVE_SUBSCRIPTION_STATUSES,
)
from .cycles import (
    calculate_billing_cycle_end as _calc_provider_cycle_end,
)
from .cycles import (
    calculate_self_managed_billing_cycle_end as _calc_self_managed_cycle_end,
)
from .cycles import (
    calculate_self_managed_billing_cycle_end_after_boundary as _calc_self_managed_cycle_end_after_boundary,
)
from .models import (
    BillingOrder,
    BillingProduct,
    BillingSubscription,
)
from .payment_policy import (
    MANUAL_PAYMENT_PROVIDERS,
    MANUAL_PROVIDER,
    STRIPE_PROVIDER,
    WECHATPAY_PROVIDER,
    is_manual_payment_provider,
)
from .plan_grant_schedule import is_operator_plan_renewal
from .preorders import (
    is_preorder_order as _is_preorder_order,
)
from .primitives import normalize_bid as _normalize_bid
from .primitives import normalize_json_object as _normalize_json_object
from .primitives import normalize_json_value as _normalize_json_value
from .queries import (
    load_billing_product_by_bid as _load_billing_product_by_bid,
)
from .queries import load_renewing_subscriptions
from .queries import (
    load_subscription_renewal_order_by_cycle as _load_subscription_renewal_order_by_cycle,
)
from .renewal_event_transitions import (
    cancel_subscription_renewal_events as _cancel_subscription_renewal_events,
)
from .renewal_event_transitions import (
    upsert_subscription_renewal_event as _upsert_subscription_renewal_event,
)
from .reserved_renewal_activation import (
    IncompleteReservedGrantActivationError,  # noqa: F401
    validate_reserved_renewal_cycle_activation,  # noqa: F401
)
from .reserved_renewal_activation import (
    is_referral_invitation_renewal as _is_referral_invitation_renewal,
)
from .serializers import serialize_subscription as _serialize_subscription
from .value_objects import JsonObjectMap

if TYPE_CHECKING:
    from flask import Flask

    from .dtos import BillingSubscriptionDTO

SELF_MANAGED_BILLING_PROVIDERS = {*MANUAL_PAYMENT_PROVIDERS, MANUAL_PROVIDER}


def is_self_managed_billing_provider(provider: str | None) -> bool:
    """Return whether self managed billing provider."""
    return _normalize_bid(provider).lower() in SELF_MANAGED_BILLING_PROVIDERS


def _load_owned_subscription(
    creator_bid: str,
    subscription_bid: str,
) -> BillingSubscription:
    query = BillingSubscription.query.filter(
        BillingSubscription.deleted == 0,
        BillingSubscription.creator_bid == creator_bid,
    )
    if subscription_bid:
        query = query.filter(BillingSubscription.subscription_bid == subscription_bid)
    subscription = query.order_by(BillingSubscription.created_at.desc()).first()
    if subscription is None:
        raise_error("server.order.orderNotFound")
    return subscription


def merge_provider_metadata(
    *,
    existing: object,
    provider: str,
    source: str,
    event_type: str,
    payload: dict[str, object],
    event_time: datetime | None,
) -> JsonObjectMap:
    """Merge a provider event into the stored provider metadata of a subscription."""
    if isinstance(existing, JsonObjectMap):
        metadata = existing.copy()
    elif isinstance(existing, dict):
        metadata = JsonObjectMap(values=dict(existing))
    else:
        metadata = JsonObjectMap()
    metadata["provider"] = provider
    metadata["latest_source"] = source
    metadata["latest_event_type"] = event_type
    metadata["latest_provider_payload"] = _normalize_json_value(payload)
    if event_time is not None:
        metadata["latest_event_time"] = event_time.isoformat()
    return _normalize_json_object(metadata)


def _resolve_manual_renewal_scheduled_at(
    subscription: BillingSubscription,
) -> datetime | None:
    scheduled_at = subscription.current_period_end_at
    if scheduled_at is None:
        return None
    renewal_at = scheduled_at - timedelta(days=7)
    current_period_start_at = subscription.current_period_start_at
    if current_period_start_at is not None and current_period_start_at > renewal_at:
        return current_period_start_at
    return renewal_at


def cancel_billing_subscription(
    app: Flask,
    creator_bid: str,
    payload: dict[str, object],
) -> BillingSubscriptionDTO:
    """Mark the current subscription to cancel at period end."""
    with app_context_scope(app), unit_of_work():
        subscription = _load_owned_subscription(
            _normalize_bid(creator_bid),
            _normalize_bid(payload.get("subscription_bid")),
        )
        if _normalize_bid(subscription.billing_provider) == MANUAL_PROVIDER:
            raise_error("server.order.orderStatusError")
        if subscription.status not in LIVE_SUBSCRIPTION_STATUSES:
            raise_error("server.order.orderStatusError")
        if subscription.provider_subscription_id:
            provider = get_payment_provider(subscription.billing_provider)
            provider_result = provider.cancel_subscription(
                subscription_bid=subscription.subscription_bid,
                provider_subscription_id=subscription.provider_subscription_id,
                app=app,
            )
            subscription.metadata_json = merge_provider_metadata(
                existing=subscription.metadata_json,
                provider=subscription.billing_provider,
                source="api_cancel",
                event_type="cancel_subscription",
                payload=provider_result.raw_response,
                event_time=None,
            ).to_metadata_json()
        subscription.cancel_at_period_end = 1
        subscription.status = BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED
        subscription.updated_at = now_utc()
        sync_subscription_lifecycle_events(app, subscription)
        db.session.add(subscription)
        return _serialize_subscription(app, subscription)


def cancel_creator_subscription_renewals(app: Flask, creator_bid: str) -> int:
    """Stop every renewing subscription of a creator at its period end.

    For an account that is itself being cancelled. A manually granted
    subscription, which ``cancel_billing_subscription`` refuses, is scheduled
    to end here and loses its open renewal events. Returns the number of
    subscriptions stopped. Runs in the caller's app context.
    """
    normalized_creator_bid = _normalize_bid(creator_bid)
    cancelled_count = 0
    for subscription in load_renewing_subscriptions(normalized_creator_bid):
        if _normalize_bid(subscription.billing_provider).lower() == MANUAL_PROVIDER:
            with unit_of_work():
                subscription.cancel_at_period_end = 1
                subscription.status = BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED
                subscription.updated_at = now_utc()
                _cancel_subscription_renewal_events(subscription.subscription_bid)
        else:
            cancel_billing_subscription(
                app,
                normalized_creator_bid,
                {"subscription_bid": subscription.subscription_bid},
            )
        cancelled_count += 1
    return cancelled_count


def resume_billing_subscription(
    app: Flask,
    creator_bid: str,
    payload: dict[str, object],
) -> BillingSubscriptionDTO:
    """Resume a cancel-scheduled subscription."""
    with app_context_scope(app), unit_of_work():
        subscription = _load_owned_subscription(
            _normalize_bid(creator_bid),
            _normalize_bid(payload.get("subscription_bid")),
        )
        if _normalize_bid(subscription.billing_provider) == MANUAL_PROVIDER:
            raise_error("server.order.orderStatusError")
        if subscription.status not in (
            BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED,
            BILLING_SUBSCRIPTION_STATUS_PAUSED,
        ):
            raise_error("server.order.orderStatusError")
        if subscription.provider_subscription_id:
            provider = get_payment_provider(subscription.billing_provider)
            provider_result = provider.resume_subscription(
                subscription_bid=subscription.subscription_bid,
                provider_subscription_id=subscription.provider_subscription_id,
                app=app,
            )
            subscription.metadata_json = merge_provider_metadata(
                existing=subscription.metadata_json,
                provider=subscription.billing_provider,
                source="api_resume",
                event_type="resume_subscription",
                payload=provider_result.raw_response,
                event_time=None,
            ).to_metadata_json()
        subscription.cancel_at_period_end = 0
        subscription.status = BILLING_SUBSCRIPTION_STATUS_ACTIVE
        subscription.updated_at = now_utc()
        sync_subscription_lifecycle_events(app, subscription)
        db.session.add(subscription)
        return _serialize_subscription(app, subscription)


def ensure_subscription_renewal_order(
    app: Flask,
    subscription: BillingSubscription,
    *,
    renewal_event_bid: str = "",
    scheduled_at: datetime | None = None,
) -> BillingOrder | None:
    """Ensure subscription renewal order."""
    cycle_start_at = scheduled_at or subscription.current_period_end_at
    provider_name = _normalize_bid(subscription.billing_provider).lower()
    if (
        is_manual_payment_provider(provider_name)
        and subscription.current_period_end_at is not None
    ):
        cycle_start_at = subscription.current_period_end_at
    if cycle_start_at is None:
        return None

    provider_reference_id = _normalize_bid(subscription.provider_subscription_id)
    if provider_name != STRIPE_PROVIDER and not is_manual_payment_provider(
        provider_name
    ):
        return None
    if provider_name == STRIPE_PROVIDER and not provider_reference_id:
        return None

    product_bid = _normalize_bid(subscription.next_product_bid) or _normalize_bid(
        subscription.product_bid
    )
    product = _load_billing_product_by_bid(product_bid)
    if product is None:
        return None

    if is_self_managed_billing_provider(provider_name):
        cycle_end_at = _calc_self_managed_cycle_end_after_boundary(
            product,
            cycle_boundary_at=cycle_start_at,
        )
    else:
        cycle_end_at = calculate_subscription_cycle_end(
            product,
            cycle_start_at=cycle_start_at,
            payment_provider=provider_name,
        )
    if cycle_end_at is None:
        return None

    order = _load_subscription_renewal_order_by_cycle(
        subscription.subscription_bid,
        cycle_start_at=cycle_start_at,
        cycle_end_at=cycle_end_at,
    )
    if order is not None and (
        is_paid_referral_invitation_renewal(order)
        or _is_preorder_order(order)
        or _normalize_bid(order.payment_provider).lower() != provider_name
        or order.status != BILLING_ORDER_STATUS_PENDING
        or (
            is_manual_payment_provider(order.payment_provider)
            and order.provider_reference_id
        )
    ):
        metadata = (
            dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
        )
        metadata["renewal_event_bid"] = _normalize_bid(renewal_event_bid) or None
        order.metadata_json = _normalize_json_object(metadata).to_metadata_json()
        db.session.add(order)
        db.session.flush()
        return order

    metadata = (
        dict(order.metadata_json)
        if order and isinstance(order.metadata_json, dict)
        else {}
    )
    metadata.update(
        _normalize_json_object(
            {
                BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_SUBSCRIPTION_RENEWAL,
                "provider_reference_type": (
                    "subscription" if provider_name == STRIPE_PROVIDER else "charge"
                ),
                "renewal_event_bid": _normalize_bid(renewal_event_bid) or None,
                BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY: to_utc_iso(cycle_start_at),
                BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY: to_utc_iso(cycle_end_at),
                "subscription_bid": subscription.subscription_bid,
                "product_bid": product.product_bid,
            }
        )
    )

    if order is None:
        order = BillingOrder(
            bill_order_bid=generate_id(app),
            creator_bid=subscription.creator_bid,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            product_bid=product.product_bid,
            subscription_bid=subscription.subscription_bid,
            currency=product.currency,
            payable_amount=int(product.price_amount or 0),
            paid_amount=0,
            payment_provider=provider_name,
            channel=(
                "subscription"
                if provider_name == STRIPE_PROVIDER
                else "wx_pub_qr"
                if provider_name == WECHATPAY_PROVIDER
                else "alipay_qr"
            ),
            provider_reference_id=provider_reference_id
            if provider_name == STRIPE_PROVIDER
            else "",
            status=BILLING_ORDER_STATUS_PENDING,
            metadata_json=metadata,
        )

    else:
        # An unissued manual order can refresh its price. Pending Stripe
        # subscription-reference rows also follow the same current contract;
        # terminal orders and cross-provider identities are preserved above.
        order.creator_bid = subscription.creator_bid
        order.product_bid = product.product_bid
        order.currency = product.currency
        order.payable_amount = int(product.price_amount or 0)
        order.payment_provider = provider_name
        order.channel = order.channel or (
            "subscription"
            if provider_name == STRIPE_PROVIDER
            else "wx_pub_qr"
            if provider_name == WECHATPAY_PROVIDER
            else "alipay_qr"
        )
        if provider_name == STRIPE_PROVIDER:
            order.provider_reference_id = provider_reference_id
        order.metadata_json = metadata

    db.session.add(order)
    db.session.flush()
    return order


def calculate_subscription_cycle_end(
    product: BillingProduct,
    *,
    cycle_start_at: datetime,
    payment_provider: str = "",
) -> datetime | None:
    """Return the end of a cycle by the rule of its payment provider."""
    provider = _normalize_bid(payment_provider)
    if is_self_managed_billing_provider(provider):
        return _calc_self_managed_cycle_end(
            product,
            cycle_start_at=cycle_start_at,
        )
    return _calc_provider_cycle_end(
        product,
        cycle_start_at=cycle_start_at,
    )


def is_deferred_compensation_bonus_renewal(order: BillingOrder) -> bool:
    """Tell whether a renewal order is a cache overcharge compensation bonus plan."""
    if order.order_type != BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL:
        return False

    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    return str(metadata.get(BILLING_METADATA_CHECKOUT_TYPE_KEY) or "").strip() == (
        BILLING_CHECKOUT_TYPE_CACHE_OVERCHARGE_BONUS_PLAN
    )


def is_paid_referral_invitation_renewal(order: BillingOrder) -> bool:
    """Tell whether a renewal order is a paid referral invitation reward."""
    return int(
        order.status or 0
    ) == BILLING_ORDER_STATUS_PAID and _is_referral_invitation_renewal(order)


def _has_paid_deferred_manual_renewal_at_boundary(
    subscription: BillingSubscription,
    *,
    boundary_at: datetime | None,
) -> bool:
    if boundary_at is None:
        return False
    order = _load_subscription_renewal_order_by_cycle(
        subscription.subscription_bid,
        cycle_start_at=boundary_at,
        statuses=(BILLING_ORDER_STATUS_PAID,),
    )
    if order is None:
        return False
    return _is_referral_invitation_renewal(
        order
    ) or is_deferred_compensation_bonus_renewal(order)


def align_preorder_cycle_to_boundary(
    order: BillingOrder,
    *,
    boundary_at: datetime | None,
) -> None:
    """Use the actual subscription boundary at settlement and activation."""
    if boundary_at is None or not _is_preorder_order(order):
        return

    product = _load_billing_product_by_bid(order.product_bid)
    if product is None:
        return
    cycle_end_at = _calc_self_managed_cycle_end_after_boundary(
        product,
        cycle_boundary_at=boundary_at,
    )
    if cycle_end_at is None:
        return

    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    metadata.update(
        {
            BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY: boundary_at.isoformat(),
            BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY: cycle_end_at.isoformat(),
            "preorder_effective_at": boundary_at.isoformat(),
            "preorder_effective_at_source": "cycle_boundary",
        }
    )
    order.metadata_json = metadata
    order.updated_at = now_utc()
    db.session.add(order)


def sync_subscription_lifecycle_events(
    app: Flask,
    subscription: BillingSubscription,
) -> None:
    """Schedule or cancel the renewal events that match the state of a subscription."""
    scheduled_at = subscription.current_period_end_at
    provider_name = _normalize_bid(subscription.billing_provider)
    product = _load_billing_product_by_bid(subscription.product_bid)

    if subscription.status in ENDED_SUBSCRIPTION_STATUSES:
        subscription.grace_period_end_at = None
        _cancel_subscription_renewal_events(subscription.subscription_bid)
        return

    # A paid operator renewal needs one boundary transition and no provider
    # charge. This also honors a non-renewing subscription's remaining days.
    if scheduled_at is not None and is_self_managed_billing_provider(provider_name):
        boundary_order = _load_subscription_renewal_order_by_cycle(
            subscription.subscription_bid,
            cycle_start_at=scheduled_at,
            statuses=(BILLING_ORDER_STATUS_PAID,),
        )
        if is_operator_plan_renewal(boundary_order):
            _cancel_subscription_renewal_events(
                subscription.subscription_bid,
                event_types=(
                    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
                    BILLING_RENEWAL_EVENT_TYPE_RETRY,
                    BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
                    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
                ),
            )
            _upsert_subscription_renewal_event(
                app,
                subscription,
                event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
                scheduled_at=scheduled_at,
            )
            return

    if subscription.status == BILLING_SUBSCRIPTION_STATUS_PAST_DUE:
        grace_period_end_at = (
            subscription.grace_period_end_at
            or scheduled_at
            or subscription.current_period_start_at
        )
        subscription.grace_period_end_at = grace_period_end_at
        _cancel_subscription_renewal_events(
            subscription.subscription_bid,
            event_types=(
                BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
                BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
                BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
                BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
            ),
        )
        if grace_period_end_at is not None:
            _upsert_subscription_renewal_event(
                app,
                subscription,
                event_type=BILLING_RENEWAL_EVENT_TYPE_RETRY,
                scheduled_at=grace_period_end_at,
            )
        return

    subscription.grace_period_end_at = None
    _cancel_subscription_renewal_events(
        subscription.subscription_bid,
        event_types=(BILLING_RENEWAL_EVENT_TYPE_RETRY,),
    )

    if scheduled_at is None:
        _cancel_subscription_renewal_events(subscription.subscription_bid)
        return

    if subscription.cancel_at_period_end or (
        subscription.status == BILLING_SUBSCRIPTION_STATUS_CANCEL_SCHEDULED
    ):
        _upsert_subscription_renewal_event(
            app,
            subscription,
            event_type=BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,
            scheduled_at=scheduled_at,
        )
        _cancel_subscription_renewal_events(
            subscription.subscription_bid,
            event_types=(
                BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
                BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
                BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
            ),
        )
        return

    _cancel_subscription_renewal_events(
        subscription.subscription_bid,
        event_types=(BILLING_RENEWAL_EVENT_TYPE_CANCEL_EFFECTIVE,),
    )

    if subscription.next_product_bid:
        _upsert_subscription_renewal_event(
            app,
            subscription,
            event_type=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
            scheduled_at=scheduled_at,
        )
    else:
        _cancel_subscription_renewal_events(
            subscription.subscription_bid,
            event_types=(BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,),
        )

    if (
        subscription.status == BILLING_SUBSCRIPTION_STATUS_ACTIVE
        and product is not None
        and int(product.auto_renew_enabled or 0) == 1
    ):
        renewal_scheduled_at = scheduled_at
        if is_manual_payment_provider(provider_name):
            renewal_scheduled_at = _resolve_manual_renewal_scheduled_at(subscription)
        _upsert_subscription_renewal_event(
            app,
            subscription,
            event_type=BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
            scheduled_at=renewal_scheduled_at or scheduled_at,
        )
        if is_manual_payment_provider(
            provider_name
        ) or _has_paid_deferred_manual_renewal_at_boundary(
            subscription,
            boundary_at=scheduled_at,
        ):
            _upsert_subscription_renewal_event(
                app,
                subscription,
                event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
                scheduled_at=scheduled_at,
            )
        else:
            _cancel_subscription_renewal_events(
                subscription.subscription_bid,
                event_types=(BILLING_RENEWAL_EVENT_TYPE_EXPIRE,),
            )
        return

    if (
        subscription.status == BILLING_SUBSCRIPTION_STATUS_ACTIVE
        and product is not None
    ):
        _upsert_subscription_renewal_event(
            app,
            subscription,
            event_type=BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
            scheduled_at=scheduled_at,
        )
        _cancel_subscription_renewal_events(
            subscription.subscription_bid,
            event_types=(BILLING_RENEWAL_EVENT_TYPE_RENEWAL,),
        )
        return

    _cancel_subscription_renewal_events(
        subscription.subscription_bid,
        event_types=(
            BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
            BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
        ),
    )

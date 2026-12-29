"""Create and reopen checkouts for billing subscription and top-up orders."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING

from flaskr.common import cache_provider
from flaskr.dao import db, uow
from flaskr.dao.uow import (
    app_context_scope,
    require_transaction_owner,
    unit_of_work,
)
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.common.native_payment_status import (
    is_native_payment_payable,
)
from flaskr.service.common.payment_channels import resolve_payment_channel
from flaskr.service.user.models import UserInfo
from flaskr.util.datetime import now_utc
from flaskr.util.uuid import generate_id

from .campaigns import resolve_applied_billing_campaign
from .checkout_pricing import (
    build_campaign_provider_discount_order_metadata,
    build_provider_price_order_metadata,
    resolve_checkout_payable_amount,
    resolve_required_stripe_provider_price_mapping,
    resolve_stripe_campaign_provider_discount,
    stored_provider_price_snapshot_matches_mapping,
)
from .checkout_replacement import (
    ManualPaymentNeedsClosureError,
    build_stored_stripe_checkout_result,
    close_manual_payment_before_replacement,
    prepare_pending_order_for_replacement,
    reconcile_stored_stripe_checkout_before_replacement,
    stored_stripe_checkout_session_id,
)
from .consts import (
    BILLING_CHECKOUT_TYPE_SUBSCRIPTION,
    BILLING_CHECKOUT_TYPE_TOPUP,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_FAILED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_STATUS_TIMEOUT,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_ORDER_TYPE_TOPUP,
    BILLING_PRODUCT_STATUS_ACTIVE,
    BILLING_PRODUCT_TYPE_PLAN,
    BILLING_PRODUCT_TYPE_TOPUP,
    BILLING_SUBSCRIPTION_STATUS_DRAFT,
    BILLING_TRIAL_PRODUCT_CODE,
    BILLING_TRIAL_PRODUCT_METADATA_PUBLIC_FLAG,
)
from .credit_grant_windows import (
    load_effective_topup_subscription as _load_effective_topup_subscription,
)
from .cycles import (
    calculate_self_managed_billing_cycle_end as _calculate_self_managed_billing_cycle_end,
)
from .cycles import (
    calculate_self_managed_billing_cycle_end_after_boundary as _calculate_self_managed_billing_cycle_end_after_boundary,
)
from .dtos import (
    BillingCheckoutResultDTO,
)
from .models import (
    BillingOrder,
    BillingProduct,
    BillingProductProviderPrice,
    BillingSubscription,
)
from .order_expiry import (
    SUBSCRIPTION_CHECKOUT_ORDER_TYPES,
    expire_pending_billing_order_if_due,
    hydrate_legacy_billing_order_expires_at,
    is_billing_order_expired,
    is_subscription_checkout_order,
    mark_billing_order_invalidated,
    resolve_billing_order_expires_at,
)
from .order_sync import sync_billing_order
from .paid_side_effects import (
    BillingPaidOrderSideEffects,
)
from .paid_side_effects import (
    dispatch_billing_paid_order_side_effects as _dispatch_billing_paid_order_side_effects,
)
from .paid_side_effects import (
    stage_billing_paid_order_side_effects as _stage_billing_paid_order_side_effects,
)
from .payment_policy import (
    MANUAL_PROVIDER,
    STRIPE_PROVIDER,
    is_legacy_pingxx_provider,
    is_manual_payment_provider,
    manual_payments_are_compatible,
)
from .plan_grant_schedule import has_overdue_plan_grant, has_reserved_operator_plan
from .preorders import (
    CHECKOUT_ACTION_PREORDER,
    CHECKOUT_ACTION_UPGRADE_IMMEDIATE,
    PREORDER_CHECKOUT_TYPE,
)
from .preorders import (
    build_preorder_order_metadata as _build_preorder_order_metadata,
)
from .preorders import (
    load_active_preorder_order as _load_active_preorder_order,
)
from .preorders import (
    normalize_checkout_action as _normalize_checkout_action,
)
from .preorders import (
    resolve_plan_tier as _resolve_plan_tier,
)
from .primitives import normalize_bid as _normalize_bid
from .primitives import normalize_json_object as _normalize_json_object
from .provider_checkout import (
    ProviderCheckoutRequest,
    build_checkout_response_payload,
    build_manual_payment_payload,
    build_provider_checkout_request,
    run_provider_checkout,
)
from .queries import (
    load_billing_order_by_bid,
    load_creator_billing_order,
    load_subscription_by_bid,
)
from .queries import (
    load_billing_product_by_bid as _load_billing_product_by_bid,
)
from .queries import (
    load_primary_active_subscription as _load_primary_active_subscription,
)
from .queries import normalize_payment_provider_hint as _normalize_payment_provider_hint
from .serializers import (
    resolve_billing_order_payment_mode as _resolve_billing_order_payment_mode,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask import Flask


def _is_same_subscription_checkout_target(
    order: BillingOrder,
    *,
    product_bid: str,
    order_type: int,
    payment_provider: str,
    channel: str,
    currency: str,
    payable_amount: int,
    checkout_metadata: dict[str, object],
    provider_price_bid: str = "",
    campaign_bid: str = "",
    campaign_provider_discount_bid: str = "",
) -> bool:
    if _normalize_bid(order.product_bid) != _normalize_bid(product_bid) or int(
        order.order_type or 0
    ) != int(order_type or 0):
        return False
    if (
        _normalize_bid(order.payment_provider) != _normalize_bid(payment_provider)
        or _normalize_bid(order.channel) != _normalize_bid(channel)
        or order.currency != currency
        or int(order.payable_amount or 0) != payable_amount
    ):
        return False
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    for key in (
        BILLING_METADATA_CHECKOUT_TYPE_KEY,
        "preorder_order_bid",
        "prepaid_offset_amount",
        "current_product_bid",
        "target_product_bid",
        "preorder_effective_at",
        BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
        BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    ):
        if metadata.get(key) != checkout_metadata.get(key):
            return False
    if _normalize_bid(order.campaign_bid) != _normalize_bid(campaign_bid):
        return False
    if _normalize_bid(metadata.get("campaign_provider_discount_bid")) != _normalize_bid(
        campaign_provider_discount_bid
    ):
        return False
    normalized_provider_price_bid = _normalize_bid(provider_price_bid)
    if not normalized_provider_price_bid:
        return True
    return (
        _normalize_bid(metadata.get("provider_price_bid"))
        == normalized_provider_price_bid
    )


def _is_managed_pending_subscription_checkout_order(order: BillingOrder) -> bool:
    if int(order.status or 0) != BILLING_ORDER_STATUS_PENDING:
        return False
    if not is_subscription_checkout_order(order):
        return False
    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    return (
        str(metadata.get(BILLING_METADATA_CHECKOUT_TYPE_KEY) or "").strip()
        != PREORDER_CHECKOUT_TYPE
    )


def lock_subscription_checkout_account(creator_bid: str) -> bool:
    """Lock the account shared by plan grants and Stripe upgrade sessions."""
    account = (
        db.session.query(UserInfo.id)
        .filter(UserInfo.user_bid == creator_bid, UserInfo.deleted == 0)
        .with_for_update()
        .first()
    )
    return account is not None


def subscription_checkout_lock_key(app: Flask, creator_bid: str) -> str:
    """Serialize interactive checkout and operator grant requests per account."""
    prefix = str(app.config.get("REDIS_KEY_PREFIX", "ai-shifu") or "ai-shifu").rstrip(
        ":"
    )
    return f"{prefix}:billing:subscription-checkout:{creator_bid}"


@contextmanager
def _subscription_checkout_lock(app: Flask, creator_bid: str) -> Iterator[None]:
    """Serialize subscription checkout per creator to avoid duplicate pending orders without taking row locks on the pending-order query itself."""
    lock = cache_provider.cache.lock(
        subscription_checkout_lock_key(app, creator_bid),
        timeout=30,
        blocking_timeout=10,
    )
    acquired = bool(lock.acquire(blocking=True))
    if not acquired:
        raise_error("server.billing.subscriptionCheckoutBusy")
    try:
        yield
    finally:
        with suppress(Exception):
            lock.release()


def _load_active_pending_subscription_orders(
    creator_bid: str,
) -> list[BillingOrder]:
    orders = (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == creator_bid,
            BillingOrder.status.in_(
                (
                    BILLING_ORDER_STATUS_PENDING,
                    BILLING_ORDER_STATUS_TIMEOUT,
                    BILLING_ORDER_STATUS_FAILED,
                )
            ),
            BillingOrder.order_type.in_(SUBSCRIPTION_CHECKOUT_ORDER_TYPES),
        )
        .order_by(BillingOrder.id.desc())
        .all()
    )
    return [
        order
        for order in orders
        if _is_managed_pending_subscription_checkout_order(order)
        or (
            is_manual_payment_provider(order.payment_provider)
            and order.provider_reference_id
        )
    ]


def create_billing_subscription_checkout(
    app: Flask,
    creator_bid: str,
    payload: dict[str, object],
) -> BillingCheckoutResultDTO:
    """Create a subscription checkout order for the current creator."""
    # Prepare and commit, call the provider, finalize: nested, neither unit of
    # work would commit, so an outer rollback could orphan the charge.
    require_transaction_owner("billing subscription checkout")
    normalized_creator_bid = _normalize_bid(creator_bid)
    product_bid = _normalize_bid(payload.get("product_bid"))
    checkout_action = _normalize_checkout_action(payload.get("action"))
    payment_provider, channel = _resolve_billing_payment_channel(
        payload,
        default_channel="alipay_qr",
    )

    # The lock spans both steps: the order row is created and committed under
    # it, and only then is the provider called with no transaction open.
    with (
        app_context_scope(app),
        _subscription_checkout_lock(app, normalized_creator_bid),
    ):
        closed_order_bids: set[str] = set()
        while True:
            try:
                prepared = _prepare_subscription_checkout(
                    app,
                    normalized_creator_bid=normalized_creator_bid,
                    product_bid=product_bid,
                    checkout_action=checkout_action,
                    payment_provider=payment_provider,
                    channel=channel,
                )
                break
            except ManualPaymentNeedsClosureError as pending:
                if pending.bill_order_bid in closed_order_bids:
                    raise_error("server.order.orderStatusError")
                closed_order_bids.add(pending.bill_order_bid)
                close_manual_payment_before_replacement(
                    app,
                    normalized_creator_bid,
                    pending.bill_order_bid,
                )
        if isinstance(prepared, _ReopenExistingOrder):
            prepared = _prepare_existing_billing_order_checkout(
                app,
                creator_bid=normalized_creator_bid,
                bill_order_bid=prepared.bill_order_bid,
                product_bid=prepared.product_bid,
                requested_channel=prepared.requested_channel,
            )
        if isinstance(prepared, BillingCheckoutResultDTO):
            return prepared
        return run_provider_checkout(
            app,
            prepared,
            check_upgrade=_stripe_upgrade_grant_error,
            reconcile_session=reconcile_stored_stripe_checkout_before_replacement,
        )


@dataclass(frozen=True)
class _ReopenExistingOrder:
    """Hand the caller back to the reopen flow, which owns its own steps."""

    bill_order_bid: str
    product_bid: str
    requested_channel: str


def _prepare_subscription_checkout(
    app: Flask,
    *,
    normalized_creator_bid: str,
    product_bid: str,
    checkout_action: str,
    payment_provider: str,
    channel: str,
) -> BillingCheckoutResultDTO | ProviderCheckoutRequest | _ReopenExistingOrder:
    """Create the pending subscription order and describe the provider call."""
    with unit_of_work():
        product = _load_catalog_product(product_bid, BILLING_PRODUCT_TYPE_PLAN)
        provider_price_mapping: BillingProductProviderPrice | None = None
        if payment_provider == STRIPE_PROVIDER:
            channel = "checkout_session"
            provider_price_mapping = resolve_required_stripe_provider_price_mapping(
                app,
                product=product,
            )

        current_subscription = _load_primary_active_subscription(
            normalized_creator_bid,
            as_of=now_utc(),
            for_update=True,
        )
        if current_subscription is not None:
            current_subscription = _lock_subscription_for_checkout(current_subscription)

        # The period can end while checkout waits for the subscription lock.
        now = now_utc()
        if (
            current_subscription is None
            or current_subscription.current_period_end_at <= now
        ):
            # A worker may finish between the first read and the reservation
            # check. Look for its newly active period before opening a draft.
            overdue = has_overdue_plan_grant(normalized_creator_bid, as_of=now)
            current_subscription = _load_primary_active_subscription(
                normalized_creator_bid,
                as_of=now,
                for_update=True,
            )
            if current_subscription is None and overdue:
                raise_error("server.billing.subscriptionCheckoutBusy")

        prepaid_offset_amount = 0
        replaced_preorder_order = None
        if current_subscription is None:
            subscription = BillingSubscription(
                subscription_bid=generate_id(app),
                creator_bid=normalized_creator_bid,
                product_bid=product.product_bid,
                status=BILLING_SUBSCRIPTION_STATUS_DRAFT,
                billing_provider=payment_provider,
                provider_subscription_id="",
                provider_customer_id="",
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={"checkout_started": True},
            )
            order_type = BILLING_ORDER_TYPE_SUBSCRIPTION_START
            order_metadata = {
                BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_SUBSCRIPTION
            }
        else:
            subscription = current_subscription
            current_product = _load_billing_product_by_bid(subscription.product_bid)
            active_preorder_order = _load_active_preorder_order(
                subscription.subscription_bid
            )
            if checkout_action == CHECKOUT_ACTION_PREORDER:
                order_type = BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
                order_metadata = _prepare_subscription_preorder_checkout_metadata(
                    subscription=subscription,
                    current_product=current_product,
                    target_product=product,
                    active_preorder_order=active_preorder_order,
                    payment_provider=payment_provider,
                )
            elif checkout_action == CHECKOUT_ACTION_UPGRADE_IMMEDIATE:
                if (
                    current_product is not None
                    and manual_payments_are_compatible(
                        subscription.billing_provider, payment_provider
                    )
                    and current_product.currency != product.currency
                ):
                    raise_error(
                        "server.billing.subscriptionPreorderProviderUnsupported"
                    )
                paid_preorder_order = (
                    active_preorder_order
                    if active_preorder_order is not None
                    and int(active_preorder_order.status or 0)
                    == BILLING_ORDER_STATUS_PAID
                    else None
                )
                if paid_preorder_order is not None:
                    subscription_provider = (
                        str(subscription.billing_provider or "").strip().lower()
                    )
                    preorder_provider = (
                        str(paid_preorder_order.payment_provider or "").strip().lower()
                    )
                    if (
                        not manual_payments_are_compatible(
                            subscription_provider, payment_provider, preorder_provider
                        )
                        or paid_preorder_order.currency != product.currency
                        or paid_preorder_order.creator_bid != subscription.creator_bid
                        or paid_preorder_order.subscription_bid
                        != subscription.subscription_bid
                    ):
                        raise_error(
                            "server.billing.subscriptionPreorderProviderUnsupported"
                        )
                prepaid_offset_amount = _validate_immediate_upgrade_checkout(
                    current_product=current_product,
                    target_product=product,
                    active_preorder_order=paid_preorder_order,
                )
                if payment_provider == STRIPE_PROVIDER and has_reserved_operator_plan(
                    subscription.subscription_bid
                ):
                    raise_error("server.billing.stripeUpgradePendingGrant")
                replaced_preorder_order = paid_preorder_order
                subscription.metadata_json = _normalize_json_object(
                    {
                        **(
                            subscription.metadata_json
                            if isinstance(subscription.metadata_json, dict)
                            else {}
                        ),
                        "checkout_started": True,
                    }
                ).to_metadata_json()
                order_type = BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
                order_metadata = {
                    BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_SUBSCRIPTION,
                    "effective_mode": "immediate",
                    "current_product_bid": (
                        current_product.product_bid
                        if current_product is not None
                        else None
                    ),
                    "target_product_bid": product.product_bid,
                    "prepaid_offset_amount": prepaid_offset_amount,
                    "preorder_order_bid": (
                        replaced_preorder_order.bill_order_bid
                        if replaced_preorder_order is not None
                        else None
                    ),
                }
            else:
                raise_error("server.order.orderStatusError")
            subscription.updated_at = now_utc()

        is_preorder_renewal = (
            checkout_action == CHECKOUT_ACTION_PREORDER
            and order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        )
        resolved_campaign = (
            resolve_applied_billing_campaign(
                product,
                order_type=order_type,
            )
            if not is_preorder_renewal
            else None
        )
        applied_campaign = resolved_campaign
        campaign_provider_discount = resolve_stripe_campaign_provider_discount(
            applied_campaign=applied_campaign,
            product=product,
            provider_price_mapping=provider_price_mapping,
        )

        pending_orders = _load_active_pending_subscription_orders(
            normalized_creator_bid
        )
        expected_campaign_provider_discount_bid = (
            campaign_provider_discount.campaign_provider_discount_bid
            if campaign_provider_discount is not None
            else ""
        )
        payable_amount = resolve_checkout_payable_amount(
            product=product,
            applied_campaign=applied_campaign,
            provider_price_mapping=provider_price_mapping,
            campaign_provider_discount=campaign_provider_discount,
            prepaid_offset_amount=prepaid_offset_amount,
        )
        currency = (
            provider_price_mapping.currency.upper()
            if provider_price_mapping
            else product.currency
        )
        reusable_order: BillingOrder | None = None
        duplicate_reusable_orders: list[BillingOrder] = []
        conflicting_pending_orders: list[BillingOrder] = []
        for pending_order in pending_orders:
            if pending_order.status != BILLING_ORDER_STATUS_PENDING:
                prepare_pending_order_for_replacement(app, pending_order)
                continue
            if hydrate_legacy_billing_order_expires_at(pending_order):
                db.session.add(pending_order)
            if (
                is_billing_order_expired(pending_order, now=now)
                and is_manual_payment_provider(pending_order.payment_provider)
                and pending_order.provider_reference_id
            ):
                raise ManualPaymentNeedsClosureError(pending_order.bill_order_bid)
            if expire_pending_billing_order_if_due(pending_order, now=now):
                db.session.add(pending_order)
                continue
            if _is_same_subscription_checkout_target(
                pending_order,
                product_bid=product.product_bid,
                order_type=order_type,
                payment_provider=payment_provider,
                channel=channel,
                currency=currency,
                payable_amount=payable_amount,
                checkout_metadata=order_metadata,
                provider_price_bid=(
                    provider_price_mapping.provider_price_bid
                    if provider_price_mapping is not None
                    else ""
                ),
                campaign_bid=applied_campaign.campaign_bid if applied_campaign else "",
                campaign_provider_discount_bid=expected_campaign_provider_discount_bid,
            ):
                if reusable_order is None:
                    reusable_order = pending_order
                else:
                    duplicate_reusable_orders.append(pending_order)
                continue
            conflicting_pending_orders.append(pending_order)

        for duplicate_order in duplicate_reusable_orders:
            prepare_pending_order_for_replacement(app, duplicate_order)
            mark_billing_order_invalidated(
                duplicate_order,
                target_status=BILLING_ORDER_STATUS_CANCELED,
                reason="replaced_by_new_package",
                invalidated_at=now,
                replaced_by_bill_order_bid=reusable_order.bill_order_bid
                if reusable_order is not None
                else "",
            )
            db.session.add(duplicate_order)

        if reusable_order is not None:
            if current_subscription is None:
                original_subscription = load_subscription_by_bid(
                    reusable_order.subscription_bid
                )
                if (
                    original_subscription is None
                    or original_subscription.creator_bid != normalized_creator_bid
                ):
                    raise_error("server.order.orderStatusError")
                subscription = original_subscription
            for conflicting_order in conflicting_pending_orders:
                prepare_pending_order_for_replacement(app, conflicting_order)
                mark_billing_order_invalidated(
                    conflicting_order,
                    target_status=BILLING_ORDER_STATUS_CANCELED,
                    reason="replaced_by_new_package",
                    invalidated_at=now,
                    replaced_by_bill_order_bid=reusable_order.bill_order_bid,
                )
                db.session.add(conflicting_order)

            if subscription.status == BILLING_SUBSCRIPTION_STATUS_DRAFT:
                subscription.billing_provider = reusable_order.payment_provider
                subscription.updated_at = now

            db.session.add(subscription)
            db.session.flush()
            # The reopen flow owns its own units of work, so it has to run
            # after this one commits.
            return _ReopenExistingOrder(
                bill_order_bid=reusable_order.bill_order_bid,
                product_bid=product.product_bid,
                requested_channel=channel,
            )

        db.session.add(subscription)
        db.session.flush()

        order_metadata_payload = {**order_metadata}
        if provider_price_mapping is not None:
            order_metadata_payload.update(
                build_provider_price_order_metadata(provider_price_mapping)
            )
        if applied_campaign is not None:
            order_metadata_payload["campaign"] = (
                applied_campaign.to_catalog_payload() or None
            )
        if campaign_provider_discount is not None:
            order_metadata_payload.update(
                build_campaign_provider_discount_order_metadata(
                    campaign_provider_discount
                )
            )
        order_metadata = _normalize_json_object(
            order_metadata_payload
        ).to_metadata_json()

        order = BillingOrder(
            bill_order_bid=generate_id(app),
            creator_bid=normalized_creator_bid,
            order_type=order_type,
            product_bid=product.product_bid,
            subscription_bid=subscription.subscription_bid,
            currency=(
                provider_price_mapping.currency.upper()
                if provider_price_mapping is not None
                else product.currency
            ),
            payable_amount=payable_amount,
            paid_amount=0,
            payment_provider=payment_provider,
            channel=channel,
            provider_reference_id="",
            status=BILLING_ORDER_STATUS_PENDING,
            expires_at=resolve_billing_order_expires_at(now=now),
            metadata_json=order_metadata,
            campaign_bid=applied_campaign.campaign_bid if applied_campaign else "",
            campaign_benefit_type=(
                applied_campaign.benefit_type_code if applied_campaign else 0
            ),
            campaign_discount_amount=(
                applied_campaign.discount_amount if applied_campaign else 0
            ),
            campaign_bonus_credit_amount=(
                applied_campaign.bonus_credit_amount if applied_campaign else 0
            ),
        )
        for conflicting_order in conflicting_pending_orders:
            prepare_pending_order_for_replacement(app, conflicting_order)
            mark_billing_order_invalidated(
                conflicting_order,
                target_status=BILLING_ORDER_STATUS_CANCELED,
                reason="replaced_by_new_package",
                invalidated_at=now,
                replaced_by_bill_order_bid=order.bill_order_bid,
            )
            db.session.add(conflicting_order)
        db.session.add(order)
        db.session.flush()

        requires_stripe_subscription_checkout = bool(
            payment_provider == STRIPE_PROVIDER
            and campaign_provider_discount is not None
        )
        if payable_amount == 0 and not requires_stripe_subscription_checkout:
            checkout_result, paid_order_side_effects = (
                _complete_zero_amount_subscription_checkout(app, order)
            )
            # Paid-order side effects (credit notifications, SMS, Feishu)
            # dispatch only once this transaction is durable.
            uow.on_commit(
                lambda: _dispatch_billing_paid_order_side_effects(
                    app, paid_order_side_effects
                )
            )
            return checkout_result

        return build_provider_checkout_request(
            app,
            creator_bid=normalized_creator_bid,
            order=order,
            product=product,
            payment_provider=payment_provider,
            payment_mode="subscription",
            channel=channel,
            provider_price_mapping=provider_price_mapping,
        )


def create_billing_topup_checkout(
    app: Flask,
    creator_bid: str,
    payload: dict[str, object],
) -> BillingCheckoutResultDTO:
    """Create a one-time topup checkout order for the current creator."""
    require_transaction_owner("billing top-up checkout")
    normalized_creator_bid = _normalize_bid(creator_bid)
    product_bid = _normalize_bid(payload.get("product_bid"))
    payment_provider, channel = _resolve_billing_payment_channel(
        payload,
        default_channel="alipay_qr",
    )

    with app_context_scope(app):
        prepared = _prepare_topup_checkout(
            app,
            normalized_creator_bid=normalized_creator_bid,
            product_bid=product_bid,
            payment_provider=payment_provider,
            channel=channel,
        )
        return run_provider_checkout(
            app,
            prepared,
            check_upgrade=_stripe_upgrade_grant_error,
            reconcile_session=reconcile_stored_stripe_checkout_before_replacement,
        )


def _prepare_topup_checkout(
    app: Flask,
    *,
    normalized_creator_bid: str,
    product_bid: str,
    payment_provider: str,
    channel: str,
) -> ProviderCheckoutRequest:
    """Create the pending top-up order and describe the provider call."""
    with unit_of_work():
        product = _load_catalog_product(product_bid, BILLING_PRODUCT_TYPE_TOPUP)
        provider_price_mapping: BillingProductProviderPrice | None = None
        if payment_provider == STRIPE_PROVIDER:
            channel = "checkout_session"
            provider_price_mapping = resolve_required_stripe_provider_price_mapping(
                app,
                product=product,
            )
        if _load_effective_topup_subscription(normalized_creator_bid) is None:
            raise_error("server.billing.subscriptionInactive")
        resolved_campaign = resolve_applied_billing_campaign(
            product,
            order_type=BILLING_ORDER_TYPE_TOPUP,
        )
        applied_campaign = resolved_campaign
        campaign_provider_discount = resolve_stripe_campaign_provider_discount(
            applied_campaign=applied_campaign,
            product=product,
            provider_price_mapping=provider_price_mapping,
        )
        order_metadata_payload: dict[str, object] = {
            BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_TOPUP,
            "campaign": (
                applied_campaign.to_catalog_payload()
                if applied_campaign is not None
                else None
            ),
        }
        if provider_price_mapping is not None:
            order_metadata_payload.update(
                build_provider_price_order_metadata(provider_price_mapping)
            )
        if campaign_provider_discount is not None:
            order_metadata_payload.update(
                build_campaign_provider_discount_order_metadata(
                    campaign_provider_discount
                )
            )
        order = BillingOrder(
            bill_order_bid=generate_id(app),
            creator_bid=normalized_creator_bid,
            order_type=BILLING_ORDER_TYPE_TOPUP,
            product_bid=product.product_bid,
            subscription_bid="",
            currency=(
                provider_price_mapping.currency.upper()
                if provider_price_mapping is not None
                else product.currency
            ),
            payable_amount=resolve_checkout_payable_amount(
                product=product,
                applied_campaign=applied_campaign,
                provider_price_mapping=provider_price_mapping,
                campaign_provider_discount=campaign_provider_discount,
            ),
            paid_amount=0,
            payment_provider=payment_provider,
            channel=channel,
            provider_reference_id="",
            status=BILLING_ORDER_STATUS_PENDING,
            # The row is committed before the provider call, so it needs a
            # deadline: a provider failure would otherwise leave it pending
            # forever, with nothing to time it out.
            expires_at=resolve_billing_order_expires_at(),
            metadata_json=_normalize_json_object(
                order_metadata_payload
            ).to_metadata_json(),
            campaign_bid=applied_campaign.campaign_bid if applied_campaign else "",
            campaign_benefit_type=(
                applied_campaign.benefit_type_code if applied_campaign else 0
            ),
            campaign_discount_amount=(
                applied_campaign.discount_amount if applied_campaign else 0
            ),
            campaign_bonus_credit_amount=(
                applied_campaign.bonus_credit_amount if applied_campaign else 0
            ),
        )
        db.session.add(order)
        db.session.flush()

        return build_provider_checkout_request(
            app,
            creator_bid=normalized_creator_bid,
            order=order,
            product=product,
            payment_provider=payment_provider,
            payment_mode="one_time",
            channel=channel,
            provider_price_mapping=provider_price_mapping,
        )


def create_billing_order_checkout(
    app: Flask,
    creator_bid: str,
    bill_order_bid: str,
    payload: dict[str, object],
) -> BillingCheckoutResultDTO:
    """Reopen a pending billing payment while preserving each attempt's identity."""
    # An expiry detected below is committed in its own unit of work before the
    # error is raised; nested, that write would roll back with the caller.
    require_transaction_owner("billing order checkout", app)
    normalized_creator_bid = _normalize_bid(creator_bid)
    normalized_order_bid = _normalize_bid(bill_order_bid)
    requested_channel = _normalize_bid(payload.get("channel"))

    with (
        app_context_scope(app),
        _subscription_checkout_lock(app, normalized_creator_bid),
    ):
        now = now_utc()
        # Step 1 - load and validate; an expiry detected here must be durable
        # before the caller sees the error, so it gets its own unit of work.
        with unit_of_work():
            order = load_creator_billing_order(
                normalized_creator_bid, normalized_order_bid
            )
            if order is None:
                raise_error("server.order.orderNotFound")
            if hydrate_legacy_billing_order_expires_at(order):
                db.session.add(order)
            if order.status != BILLING_ORDER_STATUS_PENDING:
                raise_error("server.order.orderStatusError")
            expired = expire_pending_billing_order_if_due(order, now=now)
            if expired:
                db.session.add(order)
        if expired:
            raise_error("server.order.orderPayExpired")

        # Step 2 - reopen the provider checkout for the still-pending order;
        # the reopen flow owns its own units of work around the provider call.
        prepared = _prepare_existing_billing_order_checkout(
            app,
            creator_bid=normalized_creator_bid,
            bill_order_bid=order.bill_order_bid,
            product_bid=order.product_bid,
            requested_channel=requested_channel,
        )
        if isinstance(prepared, BillingCheckoutResultDTO):
            return prepared
        return run_provider_checkout(
            app,
            prepared,
            check_upgrade=_stripe_upgrade_grant_error,
            reconcile_session=reconcile_stored_stripe_checkout_before_replacement,
        )


def _stripe_upgrade_grant_error(order: BillingOrder) -> str | None:
    if (
        order.payment_provider != STRIPE_PROVIDER
        or order.order_type != BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    ):
        return None
    # Serialize with a grant even if it starts a different subscription
    # while the provider is creating the session.
    lock_subscription_checkout_account(order.creator_bid)
    subscription = load_subscription_by_bid(order.subscription_bid)
    if subscription is not None:
        _lock_subscription_for_checkout(subscription)
    if has_reserved_operator_plan(order.subscription_bid):
        return "server.billing.stripeUpgradePendingGrant"

    # Immediate grants leave no reservation and can even keep the same
    # product. Compare orders under the account lock so only checkouts
    # prepared before the intervening grant are superseded.
    newer_grants = (
        db.session.query(BillingOrder.metadata_json)
        .filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == order.creator_bid,
            BillingOrder.id > order.id,
            BillingOrder.payment_provider == MANUAL_PROVIDER,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
            BillingOrder.order_type.in_(
                (
                    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
                    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
                    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                )
            ),
        )
        .with_for_update()
        .all()
    )
    if any(
        isinstance(metadata, dict) and metadata.get("admin_manual_plan_grant") is True
        for (metadata,) in newer_grants
    ):
        return "server.order.orderPayExpired"
    return None


def _load_reopen_targets(
    bill_order_bid: str, product_bid: str
) -> tuple[BillingOrder, BillingProduct]:
    order = load_billing_order_by_bid(bill_order_bid)
    if order is None:
        raise_error("server.order.orderNotFound")
    # A webhook or a sync can settle the order between the two units of work
    # of the reopen flow; a settled order must not be reopened.
    if int(order.status or 0) != BILLING_ORDER_STATUS_PENDING:
        raise_error("server.order.orderStatusError")
    grant_error = _stripe_upgrade_grant_error(order)
    if grant_error:
        raise_error(grant_error)
    product = _load_billing_product_by_bid(product_bid)
    if product is None:
        raise_error("server.order.orderNotFound")
    return order, product


def _prepare_existing_billing_order_checkout(
    app: Flask,
    *,
    creator_bid: str,
    bill_order_bid: str,
    product_bid: str,
    requested_channel: str = "",
) -> BillingCheckoutResultDTO | ProviderCheckoutRequest:
    """Reopen a pending order: read, reconcile at the provider, build the request.

    Provider reconciliation runs between persistence steps. A saved native QR
    is reusable only while the provider confirms that its trade is payable.
    """
    pending_stripe_session_id = ""
    saved_manual_checkout: BillingCheckoutResultDTO | None = None
    manual_attempt_needs_replacement = False
    with unit_of_work():
        order, product = _load_reopen_targets(bill_order_bid, product_bid)
        if is_legacy_pingxx_provider(order.payment_provider):
            # Ping++ codes expire within 24 hours and Ping++ is retired.
            raise_error("server.order.orderPayExpired")
        if (
            is_manual_payment_provider(order.payment_provider)
            and order.provider_reference_id
        ):
            metadata = (
                order.metadata_json if isinstance(order.metadata_json, dict) else {}
            )
            extra = metadata.get("provider_extra") or {}
            if (not requested_channel or requested_channel == order.channel) and (
                extra.get("credential") or extra.get("jsapi_params")
            ):
                response = build_checkout_response_payload(
                    order,
                    payment_provider=order.payment_provider,
                    payment_mode=_resolve_billing_order_payment_mode(order),
                    status="pending",
                    reused_existing_order=True,
                )
                response["payment_payload"] = build_manual_payment_payload(
                    order.provider_reference_id,
                    metadata.get("checkout") or {},
                    extra,
                )
                saved_manual_checkout = BillingCheckoutResultDTO(**response)
            manual_attempt_needs_replacement = True
        if _normalize_bid(order.payment_provider) == STRIPE_PROVIDER:
            provider_price_mapping = resolve_required_stripe_provider_price_mapping(
                app,
                product=product,
            )
            order_metadata = (
                order.metadata_json if isinstance(order.metadata_json, dict) else {}
            )
            if not stored_provider_price_snapshot_matches_mapping(
                order,
                provider_price_mapping,
                metadata=order_metadata,
            ):
                raise_error("server.order.orderStatusError")
            stored_checkout_result = build_stored_stripe_checkout_result(app, order)
            if stored_checkout_result is not None:
                return stored_checkout_result
            pending_stripe_session_id = stored_stripe_checkout_session_id(order)

    if saved_manual_checkout is not None:
        sync_billing_order(app, creator_bid, bill_order_bid, {})
        with unit_of_work():
            order = load_billing_order_by_bid(bill_order_bid)
            if order is None or order.status == BILLING_ORDER_STATUS_PAID:
                raise_error("server.order.orderStatusError")
            metadata = (
                order.metadata_json if isinstance(order.metadata_json, dict) else {}
            )
            if (
                order.status == BILLING_ORDER_STATUS_PENDING
                and is_native_payment_payable(
                    order.payment_provider,
                    metadata.get("latest_provider_payload") or {},
                )
            ):
                return saved_manual_checkout

    if manual_attempt_needs_replacement:
        close_manual_payment_before_replacement(app, creator_bid, bill_order_bid)
        with unit_of_work():
            old_order = load_billing_order_by_bid(bill_order_bid)
            if old_order is None or old_order.status != BILLING_ORDER_STATUS_CANCELED:
                raise_error("server.order.orderStatusError")
            old_metadata = (
                old_order.metadata_json
                if isinstance(old_order.metadata_json, dict)
                else {}
            )
            metadata = dict(old_metadata)
            for key in (
                "checkout",
                "provider_extra",
                "latest_provider_payload",
                "latest_event_time",
                "latest_source",
                "latest_event_type",
                "invalidated_reason",
                "invalidated_at",
            ):
                metadata.pop(key, None)
            metadata["replaces_bill_order_bid"] = old_order.bill_order_bid
            replacement = BillingOrder(
                bill_order_bid=generate_id(app),
                creator_bid=old_order.creator_bid,
                order_type=old_order.order_type,
                product_bid=old_order.product_bid,
                subscription_bid=old_order.subscription_bid,
                currency=old_order.currency,
                payable_amount=old_order.payable_amount,
                paid_amount=0,
                payment_provider=old_order.payment_provider,
                channel=requested_channel or old_order.channel,
                provider_reference_id="",
                status=BILLING_ORDER_STATUS_PENDING,
                expires_at=resolve_billing_order_expires_at(now=now_utc()),
                metadata_json=metadata,
                campaign_bid=old_order.campaign_bid,
                campaign_benefit_type=old_order.campaign_benefit_type,
                campaign_discount_amount=old_order.campaign_discount_amount,
                campaign_bonus_credit_amount=old_order.campaign_bonus_credit_amount,
            )
            old_order.metadata_json = {
                **old_metadata,
                "replaced_by_bill_order_bid": replacement.bill_order_bid,
            }
            db.session.add(replacement)
            db.session.flush()
            bill_order_bid = replacement.bill_order_bid

    if pending_stripe_session_id:
        reconcile_stored_stripe_checkout_before_replacement(
            app,
            bill_order_bid=bill_order_bid,
            checkout_session_id=pending_stripe_session_id,
        )

    with unit_of_work():
        order, product = _load_reopen_targets(bill_order_bid, product_bid)
        provider_price_mapping = (
            resolve_required_stripe_provider_price_mapping(app, product=product)
            if _normalize_bid(order.payment_provider) == STRIPE_PROVIDER
            else None
        )
        order.channel = (
            requested_channel or _normalize_bid(order.channel) or "alipay_qr"
        )
        return build_provider_checkout_request(
            app,
            creator_bid=creator_bid,
            order=order,
            product=product,
            payment_provider=order.payment_provider,
            payment_mode=_resolve_billing_order_payment_mode(order),
            channel=order.channel,
            reused_existing_order=True,
            provider_price_mapping=provider_price_mapping,
        )


def _resolve_billing_payment_channel(
    payload: dict[str, object],
    *,
    default_channel: str,
) -> tuple[str, str]:
    return resolve_payment_channel(
        payment_channel_hint=_normalize_payment_provider_hint(
            payload.get("payment_provider")
        )
        or None,
        channel_hint=_normalize_bid(payload.get("channel")) or None,
        stored_channel=None,
        default_channel=default_channel,
    )


def _lock_subscription_for_checkout(
    subscription: BillingSubscription,
) -> BillingSubscription:
    normalized_subscription_bid = _normalize_bid(subscription.subscription_bid)
    if not normalized_subscription_bid:
        return subscription
    locked_subscription = (
        BillingSubscription.query.filter(
            BillingSubscription.deleted == 0,
            BillingSubscription.subscription_bid == normalized_subscription_bid,
        )
        .with_for_update()
        .order_by(BillingSubscription.id.desc())
        .first()
    )
    return locked_subscription or subscription


def _validate_immediate_upgrade_checkout(
    *,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
    active_preorder_order: BillingOrder | None,
) -> int:
    current_tier = _resolve_plan_tier(current_product)
    target_tier = _resolve_plan_tier(target_product)
    if current_tier is None or target_tier is None:
        raise_error("server.order.orderStatusError")
    if target_tier <= current_tier:
        raise_error("server.billing.subscriptionUpgradeOnly")
    if active_preorder_order is None:
        return 0
    if int(active_preorder_order.status or 0) != BILLING_ORDER_STATUS_PAID:
        return 0
    prepaid_amount = int(active_preorder_order.paid_amount or 0)
    if prepaid_amount <= 0:
        return 0
    if int(target_product.price_amount or 0) <= prepaid_amount:
        raise_error("server.billing.subscriptionUpgradeAmountInvalid")
    return prepaid_amount


def _assert_same_plan_preorder_within_single_cycle(
    *,
    subscription: BillingSubscription,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
) -> None:
    if current_product is None:
        return
    if _normalize_bid(current_product.product_bid) != _normalize_bid(
        target_product.product_bid
    ):
        return
    current_period_end_at = subscription.current_period_end_at
    if current_period_end_at is None:
        return

    max_single_prepaid_end = _calculate_self_managed_billing_cycle_end(
        target_product,
        cycle_start_at=now_utc(),
    )
    if (
        max_single_prepaid_end is not None
        and current_period_end_at > max_single_prepaid_end
    ):
        raise_error("server.billing.subscriptionPreorderAlreadyExists")


def _prepare_subscription_preorder_checkout_metadata(
    *,
    subscription: BillingSubscription,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
    active_preorder_order: BillingOrder | None,
    payment_provider: str,
) -> dict[str, object]:
    if payment_provider == STRIPE_PROVIDER:
        raise_error("server.billing.subscriptionPreorderProviderUnsupported")
    subscription_provider = str(subscription.billing_provider or "").strip().lower()
    if not manual_payments_are_compatible(subscription_provider, payment_provider) or (
        current_product is not None
        and current_product.currency != target_product.currency
    ):
        raise_error("server.billing.subscriptionPreorderProviderUnsupported")
    if active_preorder_order is not None:
        raise_error("server.billing.subscriptionPreorderAlreadyExists")
    if current_product is None or _is_trial_product(current_product):
        raise_error("server.billing.subscriptionPreorderUnavailable")
    _assert_same_plan_preorder_within_single_cycle(
        subscription=subscription,
        current_product=current_product,
        target_product=target_product,
    )

    current_tier = _resolve_plan_tier(current_product)
    target_tier = _resolve_plan_tier(target_product)
    if current_tier is None or target_tier is None:
        raise_error("server.order.orderStatusError")
    if target_tier > current_tier:
        raise_error("server.billing.subscriptionPreorderTargetInvalid")

    cycle_start_at = subscription.current_period_end_at
    if cycle_start_at is None:
        raise_error("server.order.orderStatusError")
    cycle_end_at = _calculate_self_managed_billing_cycle_end_after_boundary(
        target_product,
        cycle_boundary_at=cycle_start_at,
    )
    if cycle_end_at is None:
        raise_error("server.order.orderStatusError")

    return _build_preorder_order_metadata(
        subscription=subscription,
        current_product=current_product,
        target_product=target_product,
        effective_at=cycle_start_at,
        cycle_end_at=cycle_end_at,
    )


def _is_trial_product(product: BillingProduct) -> bool:
    metadata = product.metadata_json if isinstance(product.metadata_json, dict) else {}
    return str(
        product.product_code or ""
    ).strip() == BILLING_TRIAL_PRODUCT_CODE or bool(
        metadata.get(BILLING_TRIAL_PRODUCT_METADATA_PUBLIC_FLAG)
    )


def _load_catalog_product(product_bid: str, expected_type: int) -> BillingProduct:
    if not product_bid:
        raise_param_error("product_bid")
    product = (
        BillingProduct.query.filter(
            BillingProduct.deleted == 0,
            BillingProduct.product_bid == product_bid,
            BillingProduct.status == BILLING_PRODUCT_STATUS_ACTIVE,
        )
        .order_by(BillingProduct.id.desc())
        .first()
    )
    if product is None or product.product_type != expected_type:
        raise_error("server.order.orderNotFound")
    if _is_trial_product(product):
        raise_error("server.order.orderNotFound")
    return product


def _complete_zero_amount_subscription_checkout(
    app: Flask,
    order: BillingOrder,
) -> tuple[BillingCheckoutResultDTO, BillingPaidOrderSideEffects]:
    now = now_utc()
    previous_status = int(order.status or 0)
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    metadata.update(
        _normalize_json_object(
            {
                "provider": order.payment_provider,
                "payment_mode": "subscription",
                "zero_amount_offset": True,
                "checkout": {"status": "paid_without_provider_charge"},
            }
        )
    )
    order.status = BILLING_ORDER_STATUS_PAID
    order.paid_at = order.paid_at or now
    order.paid_amount = 0
    order.provider_reference_id = (
        order.provider_reference_id or f"zero_amount:{order.bill_order_bid}"
    )
    order.metadata_json = _normalize_json_object(metadata).to_metadata_json()
    order.updated_at = now
    db.session.add(order)
    side_effects = _stage_billing_paid_order_side_effects(
        app,
        order,
        previous_status=previous_status,
    )

    return (
        BillingCheckoutResultDTO(
            **build_checkout_response_payload(
                order,
                payment_provider=order.payment_provider,
                payment_mode="subscription",
                status="paid",
            )
        ),
        side_effects,
    )

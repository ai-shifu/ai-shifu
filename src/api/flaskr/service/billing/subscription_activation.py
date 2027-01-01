"""Apply a paid order to its subscription and move it to the paid cycle."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from flaskr.dao import db
from flaskr.util.datetime import NAIVE_DATETIME_MIN, now_utc, to_utc_iso
from flaskr.util.uuid import generate_id

from .consts import (
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    CREDIT_LEDGER_ENTRY_TYPE_EXPIRE,
)
from .credit_grant_windows import (
    resolve_credit_bucket_effective_from,
    resolve_credit_bucket_effective_to,
)
from .cycle_state_transitions import (
    apply_paid_subscription_cycle_state as _apply_paid_subscription_cycle_state,
)
from .models import (
    BillingOrder,
    BillingProduct,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)
from .payment_policy import STRIPE_PROVIDER, is_manual_payment_provider
from .plan_queue import (
    names_another_waiting_plan,
    rechain_queued_plan_orders,
    waits_behind_another_plan,
)
from .preorders import (
    PREORDER_STATE_PENDING_EFFECTIVE,
    discard_deferred_plan_change,
    orderless_plan_change,
)
from .preorders import (
    clear_subscription_preorder_metadata as _clear_subscription_preorder_metadata,
)
from .preorders import is_preorder_order as _is_preorder_order
from .preorders import (
    mark_preorder_effective_applied as _mark_preorder_effective_applied,
)
from .preorders import (
    mark_subscription_preorder_pending as _mark_subscription_preorder_pending,
)
from .preorders import preorder_state as _preorder_state
from .primitives import normalize_bid as _normalize_bid
from .primitives import normalize_json_object as _normalize_json_object
from .primitives import quantize_credit_amount as _quantize_credit_amount
from .primitives import to_decimal as _to_decimal
from .queries import extract_order_metadata_datetime as _extract_order_metadata_datetime
from .queries import load_billing_product_by_bid as _load_billing_product_by_bid
from .queries import load_ledger_entry_by_idempotency_key
from .queries import load_subscription_by_bid as _load_subscription_by_bid
from .reserved_renewal_activation import ReservedActivationTarget
from .reserved_renewal_activation import (
    activate_reserved_renewal_grants_for_cycle as _activate_reserved_renewal_grants_for_cycle,
)
from .reserved_renewal_activation import (
    is_referral_invitation_renewal as _is_referral_invitation_renewal,
)
from .reserved_renewal_activation import (
    sync_activated_reserved_renewal_ledger_balances as _sync_activated_reserved_renewal_ledger_balances,
)
from .subscriptions import (
    calculate_subscription_cycle_end,
    is_deferred_compensation_bonus_renewal,
    is_self_managed_billing_provider,
    sync_subscription_lifecycle_events,
)
from .wallets import (
    load_or_create_credit_wallet,
    persist_credit_wallet_snapshot,
    refresh_credit_wallet_snapshot,
    resolve_bucket_source_type_for_category,
    sync_credit_bucket_status,
)

if TYPE_CHECKING:
    from flask import Flask


def ensure_manual_renewal_applied_cycle(
    order: BillingOrder,
    product: BillingProduct,
) -> None:
    """Record on a paid manual renewal order the cycle it applies to, if not recorded yet."""
    if (
        order.order_type != BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        or not is_manual_payment_provider(order.payment_provider)
        or order.paid_at is None
    ):
        return

    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    applied_cycle_start_at = _extract_order_metadata_datetime(
        metadata,
        "applied_cycle_start_at",
    )
    applied_cycle_end_at = _extract_order_metadata_datetime(
        metadata,
        "applied_cycle_end_at",
    )
    if applied_cycle_start_at is not None and applied_cycle_end_at is not None:
        return

    renewal_cycle_end_at = _extract_order_metadata_datetime(
        metadata,
        BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    )
    if renewal_cycle_end_at is None or order.paid_at < renewal_cycle_end_at:
        return

    shifted_cycle_start_at = order.paid_at
    shifted_cycle_end_at = calculate_subscription_cycle_end(
        product,
        cycle_start_at=shifted_cycle_start_at,
        payment_provider=order.payment_provider,
    )
    if shifted_cycle_end_at is None:
        return

    metadata.update(
        _normalize_json_object(
            {
                "applied_cycle_start_at": to_utc_iso(shifted_cycle_start_at),
                "applied_cycle_end_at": to_utc_iso(shifted_cycle_end_at),
            }
        )
    )
    order.metadata_json = metadata
    db.session.add(order)


def _should_defer_manual_renewal_activation(order: BillingOrder) -> bool:
    if (
        order.order_type != BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        or not is_manual_payment_provider(order.payment_provider)
        or order.paid_at is None
    ):
        return False

    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    if _extract_order_metadata_datetime(metadata, "applied_cycle_start_at") is not None:
        return False

    renewal_cycle_start_at = _extract_order_metadata_datetime(
        metadata,
        BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    )
    if renewal_cycle_start_at is None:
        return False
    return order.paid_at < renewal_cycle_start_at


def _should_defer_subscription_renewal_activation(
    order: BillingOrder,
    *,
    effective_from: datetime,
) -> bool:
    if (
        order.order_type != BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        or order.paid_at is None
    ):
        return False

    metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    if _extract_order_metadata_datetime(metadata, "applied_cycle_start_at") is not None:
        return False
    if effective_from <= now_utc():
        return False
    return (
        _should_defer_manual_renewal_activation(order)
        or _is_preorder_order(order)
        or _is_referral_invitation_renewal(order)
        or is_deferred_compensation_bonus_renewal(order)
    )


def is_stale_manual_cycle(
    order: BillingOrder,
    subscription: BillingSubscription,
    effective_from: datetime,
) -> bool:
    """Reject old payments while allowing repair of the current cycle order."""
    metadata = (
        subscription.metadata_json
        if isinstance(subscription.metadata_json, dict)
        else {}
    )
    # The order marker alone can survive a later provider-managed cycle.
    # Corroborate it with the provider and last activation timestamp so a
    # current-cycle replay can still repair a corrupted mutable period window.
    is_current_cycle_order = (
        metadata.get("active_cycle_order_bid") == order.bill_order_bid
        and _normalize_bid(subscription.billing_provider).lower()
        == _normalize_bid(order.payment_provider).lower()
        and subscription.last_renewed_at == effective_from
    )
    current_start = subscription.current_period_start_at
    if (
        not is_manual_payment_provider(order.payment_provider)
        or current_start is None
        or is_current_cycle_order
    ):
        return False
    if effective_from < current_start:
        return True
    if effective_from != current_start:
        return False
    # Stripe can take over without advancing the period boundary.
    if _normalize_bid(subscription.billing_provider).lower() == STRIPE_PROVIDER:
        return True

    active_order_bid = _normalize_bid(metadata.get("active_cycle_order_bid"))
    if not active_order_bid or active_order_bid == order.bill_order_bid:
        return False
    active_order = (
        BillingOrder.query.filter_by(
            bill_order_bid=active_order_bid,
            creator_bid=subscription.creator_bid,
            subscription_bid=subscription.subscription_bid,
            product_bid=subscription.product_bid,
            status=BILLING_ORDER_STATUS_PAID,
            deleted=0,
        )
        .populate_existing()
        .first()
    )
    if (
        active_order is None
        or _normalize_bid(active_order.payment_provider).lower()
        != _normalize_bid(subscription.billing_provider).lower()
        or resolve_credit_bucket_effective_from(
            order=active_order,
            default_effective_from=active_order.paid_at or now_utc(),
        )
        != effective_from
    ):
        return False
    # Paid time orders same-boundary payments. Creation time and the database
    # row ID break ties without rejecting a legitimate later payment.
    return (
        active_order.paid_at or NAIVE_DATETIME_MIN,
        active_order.created_at or NAIVE_DATETIME_MIN,
        active_order.id or 0,
    ) > (
        order.paid_at or NAIVE_DATETIME_MIN,
        order.created_at or NAIVE_DATETIME_MIN,
        order.id or 0,
    )


def activate_subscription_for_paid_order(
    app: Flask,
    order: BillingOrder,
    *,
    subscription: BillingSubscription | None = None,
    force: bool = False,
) -> bool:
    """Move a subscription to the cycle its paid order bought; return whether it changed."""
    if not order.subscription_bid:
        return False

    if (
        _is_preorder_order(order)
        and _preorder_state(order) != PREORDER_STATE_PENDING_EFFECTIVE
    ):
        return False

    product = _load_billing_product_by_bid(order.product_bid)
    if product is None:
        return False
    ensure_manual_renewal_applied_cycle(order, product)

    subscription = subscription or _load_subscription_by_bid(order.subscription_bid)
    if subscription is None:
        return False

    effective_from = resolve_credit_bucket_effective_from(
        order=order,
        default_effective_from=order.paid_at or now_utc(),
    )
    effective_to = resolve_credit_bucket_effective_to(
        order=order,
        product=product,
        effective_from=effective_from,
    )

    if (
        order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        and not force
        and _should_defer_subscription_renewal_activation(
            order,
            effective_from=effective_from,
        )
    ):
        # The plan that already waits stays the next one; placing the queue
        # names its head once this order has joined it.
        if _is_preorder_order(order) and not names_another_waiting_plan(
            subscription, order
        ):
            _mark_subscription_preorder_pending(subscription, order)
        sync_subscription_lifecycle_events(app, subscription)
        db.session.add(subscription)
        return False

    if (
        order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        and not force
        and is_self_managed_billing_provider(subscription.billing_provider)
        and waits_behind_another_plan(subscription, order)
    ):
        # Plans start in the order they wait. When the period-end worker is
        # late, the stored start of a later plan can already have passed;
        # settling that plan again must not start it before the head.
        return False

    # A replay of an older paid order must not replace a newer effective cycle.
    if is_stale_manual_cycle(order, subscription, effective_from):
        return False

    activated_reserved_targets: tuple[ReservedActivationTarget, ...] = ()
    if order.order_type in {
        BILLING_ORDER_TYPE_SUBSCRIPTION_START,
        BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    }:
        if order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL:
            activated_reserved_targets = _activate_reserved_renewal_grants_for_cycle(
                app,
                order=order,
                effective_from=effective_from,
                effective_to=effective_to,
                expire_bucket_balance_for_transition=(
                    expire_credit_bucket_balance_for_transition
                ),
            )
        self_managed = is_self_managed_billing_provider(subscription.billing_provider)
        following_product = ""
        if self_managed and order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL:
            # A replay or a late payment can bypass the queue. A scheduled
            # change still belongs to the boundary after the paid cycle.
            following_product = orderless_plan_change(subscription)
        else:
            # Starting a new plan supersedes the old scheduled change even
            # when a waiting order currently occupies the next-plan slot.
            discard_deferred_plan_change(subscription)
        if self_managed:
            # The paid order decides the current product.
            subscription.next_product_bid = ""
        _apply_paid_subscription_cycle_state(
            subscription,
            creator_bid=order.creator_bid,
            order_type=order.order_type,
            order_product_bid=order.product_bid,
            effective_from=effective_from,
            effective_to=effective_to,
        )
        if is_manual_payment_provider(order.payment_provider):
            subscription.billing_provider = _normalize_bid(
                order.payment_provider
            ).lower()
            order_metadata = (
                order.metadata_json if isinstance(order.metadata_json, dict) else {}
            )
            subscription.metadata_json = {
                **(
                    subscription.metadata_json
                    if isinstance(subscription.metadata_json, dict)
                    else {}
                ),
                **{
                    key: order_metadata[key]
                    for key in (
                        "provider",
                        "latest_source",
                        "latest_event_type",
                        "latest_event_time",
                        "latest_provider_payload",
                    )
                    if key in order_metadata
                },
                "active_cycle_order_bid": order.bill_order_bid,
            }
        else:
            # A provider-managed paid cycle supersedes the manual repair marker.
            metadata = (
                dict(subscription.metadata_json)
                if isinstance(subscription.metadata_json, dict)
                else {}
            )
            metadata.pop("active_cycle_order_bid", None)
            subscription.metadata_json = metadata
        if order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL:
            wallet = load_or_create_credit_wallet(app, order.creator_bid)
            refresh_credit_wallet_snapshot(wallet, snapshot_at=effective_from)
            persist_credit_wallet_snapshot(
                wallet,
                available_credits=wallet.available_credits,
                reserved_credits=wallet.reserved_credits,
                updated_at=now_utc(),
            )
            _sync_activated_reserved_renewal_ledger_balances(
                targets=activated_reserved_targets,
                final_balance_after=wallet.available_credits,
            )
        if _is_preorder_order(order):
            _mark_preorder_effective_applied(order)
            _clear_subscription_preorder_metadata(subscription)
            db.session.add(order)
        if following_product:
            subscription.next_product_bid = following_product
    else:
        subscription.current_period_start_at = (
            subscription.current_period_start_at or effective_from
        )
        subscription.current_period_end_at = (
            subscription.current_period_end_at or effective_to
        )

    subscription.updated_at = now_utc()
    # The running period changed: move the plans that wait behind it and name
    # the next one before the boundary events are scheduled.
    rechain_queued_plan_orders(app, subscription, sync_events=False)
    sync_subscription_lifecycle_events(app, subscription)
    db.session.add(subscription)
    return True


def expire_credit_bucket_balance_for_transition(
    app: Flask,
    *,
    wallet: CreditWallet,
    bucket: CreditWalletBucket,
    order: BillingOrder,
    transition_at: datetime,
) -> Decimal:
    """Expire what is left in a bucket when its cycle ends; return the expired amount."""
    available = _to_decimal(bucket.available_credits)
    if available <= 0:
        return Decimal(0)

    idempotency_key = f"cycle_expire:{order.bill_order_bid}"
    existing_entry = load_ledger_entry_by_idempotency_key(
        order.creator_bid, idempotency_key
    )
    if existing_entry is not None:
        return Decimal(0)

    previous_effective_to = bucket.effective_to
    bucket.available_credits = Decimal(0)
    bucket.expired_credits = _quantize_credit_amount(
        _to_decimal(bucket.expired_credits) + available
    )
    sync_credit_bucket_status(bucket)
    db.session.add(bucket)

    refresh_credit_wallet_snapshot(
        wallet,
        snapshot_at=transition_at - timedelta(microseconds=1),
    )
    ledger_entry = CreditLedgerEntry(
        ledger_bid=generate_id(app),
        creator_bid=order.creator_bid,
        wallet_bid=wallet.wallet_bid,
        wallet_bucket_bid=bucket.wallet_bucket_bid,
        entry_type=CREDIT_LEDGER_ENTRY_TYPE_EXPIRE,
        source_type=resolve_bucket_source_type_for_category(bucket.bucket_category),
        source_bid=order.bill_order_bid,
        idempotency_key=idempotency_key,
        amount=-available,
        balance_after=_quantize_credit_amount(wallet.available_credits),
        expires_at=previous_effective_to,
        consumable_from=bucket.effective_from,
        metadata_json={
            "expired_bucket_bid": bucket.wallet_bucket_bid,
            "transition_order_bid": order.bill_order_bid,
            "transition_at": transition_at.isoformat(),
            "reason": "subscription_cycle_transition",
        },
    )
    db.session.add(ledger_entry)
    return available

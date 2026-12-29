"""Manual operator/admin billing plan grant helpers."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from flaskr.common.cache_provider import cache as redis
from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.user.models import UserInfo
from flaskr.util.datetime import now_utc, to_naive_utc, to_utc_iso
from flaskr.util.uuid import generate_id
from redis.exceptions import LockError

from .checkout import subscription_checkout_lock_key
from .checkout_replacement import (
    confirmed_expired_upgrade_sessions,
    has_pending_stripe_upgrade,
)
from .consts import (
    BILLING_CHECKOUT_TYPE_ADMIN_MANUAL_PLAN_GRANT,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
)
from .credit_notifications import (
    stage_credit_granted_notification_for_order,
)
from .cycles import (
    calculate_self_managed_billing_cycle_end as _calculate_self_managed_billing_cycle_end,
)
from .cycles import calculate_self_managed_billing_cycle_end_after_boundary
from .manual_records import build_manual_paid_order, build_manual_subscription
from .models import BillingOrder, BillingProduct
from .paid_order_grants import grant_paid_order_credits
from .payment_policy import MANUAL_PROVIDER
from .plan_grant_schedule import (
    has_overdue_plan_grant,
    is_operator_plan_renewal,
    next_plan_grant_start,
)
from .primitives import normalize_bid as _normalize_bid
from .primitives import quantize_credit_amount
from .queries import (
    extract_resolved_order_cycle_end_at,
    extract_resolved_order_cycle_start_at,
    load_plan_product_by_bid,
)
from .queries import (
    load_primary_active_subscription as _load_primary_active_subscription,
)
from .subscriptions import is_self_managed_billing_provider

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask

_NOTIFICATION_EXTENSION_KEY = "admin_manual_plan_grant"
_NOTIFICATION_STATUS_TEMPLATE_PENDING = "template_pending"


@dataclass(slots=True, frozen=True)
class ManualPlanGrantResult:
    """Resolved state for one manual plan grant request."""

    user_bid: str
    product_bid: str
    product_code: str
    subscription_bid: str
    bill_order_bid: str
    current_period_start_at: datetime | None
    current_period_end_at: datetime | None
    notification_status: str
    effective_mode: Literal["after_current", "immediate"]
    reused_existing_request: bool = False


def _load_existing_manual_grant_order(
    *,
    user_bid: str,
    request_id: str,
) -> BillingOrder | None:
    idempotency_reference = _build_manual_grant_provider_reference(request_id)
    return (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == user_bid,
            BillingOrder.payment_provider == MANUAL_PROVIDER,
            BillingOrder.provider_reference_id == idempotency_reference,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
        )
        .order_by(BillingOrder.id.desc())
        .first()
    )


def _build_manual_grant_provider_reference(request_id: str) -> str:
    return f"admin-plan-grant:{request_id}"


def _build_notification_extension_payload(
    *,
    requested_at: datetime,
    operator_user_bid: str,
    grant_channel: str,
) -> dict[str, object]:
    return {
        "status": _NOTIFICATION_STATUS_TEMPLATE_PENDING,
        "requested_at": requested_at.isoformat(),
        "updated_at": requested_at.isoformat(),
        "operator_user_bid": operator_user_bid,
        "grant_channel": grant_channel,
    }


def _ensure_notification_extension_metadata(
    order: BillingOrder,
    *,
    requested_at: datetime,
    operator_user_bid: str,
    grant_channel: str,
) -> str:
    metadata = (
        dict(order.metadata_json) if isinstance(order.metadata_json, dict) else {}
    )
    extensions = metadata.get("notification_extensions")
    if not isinstance(extensions, dict):
        extensions = {}
    if not isinstance(extensions.get(_NOTIFICATION_EXTENSION_KEY), dict):
        extensions[_NOTIFICATION_EXTENSION_KEY] = _build_notification_extension_payload(
            requested_at=requested_at,
            operator_user_bid=operator_user_bid,
            grant_channel=grant_channel,
        )
    metadata["notification_extensions"] = extensions
    order.metadata_json = metadata
    return str(
        extensions[_NOTIFICATION_EXTENSION_KEY].get("status")
        or _NOTIFICATION_STATUS_TEMPLATE_PENDING
    ).strip()


def _resolve_manual_plan_cycle_end(
    *,
    product: BillingProduct,
    start_at: datetime,
    deferred: bool,
) -> datetime:
    cycle_end_at = (
        calculate_self_managed_billing_cycle_end_after_boundary(
            product, cycle_boundary_at=start_at
        )
        if deferred
        else _calculate_self_managed_billing_cycle_end(product, cycle_start_at=start_at)
    )
    if cycle_end_at is None or cycle_end_at <= start_at:
        raise_error("server.billing.manualPlanGrantFailed")
    return cycle_end_at


def grant_manual_plan_to_user(
    app: Flask,
    *,
    user_bid: str,
    product_bid: str,
    operator_user_bid: str,
    request_id: str,
    note: str = "",
    effective_mode: Literal["after_current", "immediate"] = "after_current",
    verify_preview: bool = False,
    expected_deferred_start_at: datetime | None = None,
    grant_channel: str = "operator_user_management",
) -> ManualPlanGrantResult:
    """Grant one active billing plan to one user via a manual paid order."""
    with app_context_scope(app):
        normalized_user_bid = _normalize_bid(user_bid)
        normalized_product_bid = _normalize_bid(product_bid)
        normalized_operator_user_bid = _normalize_bid(operator_user_bid)
        normalized_request_id = _normalize_bid(request_id)
        normalized_note = str(note or "").strip()

        if not normalized_user_bid:
            raise_param_error("user_bid")
        if not normalized_product_bid:
            raise_param_error("product_bid")
        if not normalized_operator_user_bid:
            raise_param_error("operator_user_bid")
        if not normalized_request_id:
            raise_param_error("request_id")
        if len(normalized_note) > 255:
            raise_param_error("note")

        if effective_mode not in {"immediate", "after_current"}:
            raise_param_error("effective_mode")

        # Provider calls can outlast the checkout lease. Probe before acquiring
        # it and recheck the complete set of session IDs under the write lock.
        confirmed_expired = confirmed_expired_upgrade_sessions(app, normalized_user_bid)
        grant_lock = redis.lock(
            subscription_checkout_lock_key(app, normalized_user_bid),
            timeout=30,
            blocking_timeout=5,
        )
        if not grant_lock.acquire(blocking=True):
            raise_error("server.billing.manualPlanGrantBusy")

        try:
            with unit_of_work():
                # Serialize even first grants, when there is no subscription
                # row to lock. Check idempotency only after taking this lock.
                account = (
                    db.session.query(UserInfo.id)
                    .filter(
                        UserInfo.user_bid == normalized_user_bid, UserInfo.deleted == 0
                    )
                    .with_for_update()
                    .first()
                )
                if account is None:
                    raise_error("server.user.userNotFound")
                existing_order = _load_existing_manual_grant_order(
                    user_bid=normalized_user_bid,
                    request_id=normalized_request_id,
                )
                if existing_order is not None:
                    # Another grant may have changed the active period. Replaying
                    # the original order would also reactivate a past cycle.
                    metadata = existing_order.metadata_json or {}
                    extensions = metadata.get("notification_extensions") or {}
                    extension = extensions.get(_NOTIFICATION_EXTENSION_KEY) or {}
                    existing_product = load_plan_product_by_bid(
                        existing_order.product_bid
                    )
                    return ManualPlanGrantResult(
                        user_bid=normalized_user_bid,
                        product_bid=existing_order.product_bid,
                        product_code=existing_product.product_code
                        if existing_product
                        else "",
                        subscription_bid=existing_order.subscription_bid,
                        bill_order_bid=existing_order.bill_order_bid,
                        current_period_start_at=extract_resolved_order_cycle_start_at(
                            metadata
                        ),
                        current_period_end_at=extract_resolved_order_cycle_end_at(
                            metadata
                        ),
                        effective_mode="after_current"
                        if is_operator_plan_renewal(existing_order)
                        else "immediate",
                        notification_status=extension.get("status")
                        or _NOTIFICATION_STATUS_TEMPLATE_PENDING,
                        reused_existing_request=True,
                    )

                product = load_plan_product_by_bid(
                    normalized_product_bid, active_only=True
                )
                if product is None:
                    raise_param_error("product_bid")
                # Paid-order settlement cannot activate or reserve a plan
                # with no credits. Reject it before creating any billing rows.
                if quantize_credit_amount(product.credit_amount) <= 0:
                    raise_error("server.billing.manualPlanGrantFailed")

                existing_subscription = _load_primary_active_subscription(
                    normalized_user_bid, as_of=now_utc(), for_update=True
                )
                deferred_start_at = next_plan_grant_start(
                    existing_subscription, for_update=True
                )
                if verify_preview:
                    expected = (
                        to_naive_utc(expected_deferred_start_at)
                        if expected_deferred_start_at is not None
                        else None
                    )
                    if deferred_start_at != expected:
                        raise_error("server.billing.manualPlanGrantTimingChanged")
                granted_at = now_utc()
                order_type = BILLING_ORDER_TYPE_SUBSCRIPTION_START
                start_at = granted_at
                if existing_subscription is None:
                    if has_overdue_plan_grant(normalized_user_bid, as_of=granted_at):
                        raise_error("server.billing.manualPlanGrantBusy")
                else:
                    if not is_self_managed_billing_provider(
                        existing_subscription.billing_provider
                    ):
                        raise_error(
                            "server.billing.adminPlanGrantProviderManagedConflict"
                        )
                    # A payable upgrade could replace an immediate grant or
                    # transfer the subscription before a queued grant starts.
                    if has_pending_stripe_upgrade(
                        existing_subscription.subscription_bid,
                        as_of=granted_at,
                        confirmed_expired=confirmed_expired,
                    ):
                        raise_error("server.billing.subscriptionCheckoutBusy")
                    if effective_mode == "after_current":
                        if deferred_start_at is None or deferred_start_at <= granted_at:
                            raise_error("server.billing.manualPlanGrantBusy")
                        start_at = deferred_start_at
                        order_type = BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
                    else:
                        order_type = BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE

                deferred = order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
                cycle_end_at = _resolve_manual_plan_cycle_end(
                    product=product, start_at=start_at, deferred=deferred
                )

                subscription_metadata = {
                    "admin_manual_plan_grant": True,
                    "grant_channel": grant_channel,
                    "operator_user_bid": normalized_operator_user_bid,
                    "request_id": normalized_request_id,
                }
                if normalized_note:
                    subscription_metadata["note"] = normalized_note

                if existing_subscription is None:
                    subscription = build_manual_subscription(
                        subscription_bid=generate_id(app),
                        creator_bid=normalized_user_bid,
                        product_bid=product.product_bid,
                        period_start_at=granted_at,
                        period_end_at=cycle_end_at,
                        metadata_json=subscription_metadata,
                    )
                elif deferred:
                    subscription = existing_subscription
                else:
                    subscription = existing_subscription
                    subscription.metadata_json = {
                        **(
                            subscription.metadata_json
                            if isinstance(subscription.metadata_json, dict)
                            else {}
                        ),
                        **subscription_metadata,
                    }
                    subscription.updated_at = granted_at

                db.session.add(subscription)
                db.session.flush()

                cycle_prefix = "renewal" if deferred else "applied"
                order_metadata = {
                    BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_ADMIN_MANUAL_PLAN_GRANT,
                    "admin_manual_plan_grant": True,
                    "grant_channel": grant_channel,
                    "operator_user_bid": normalized_operator_user_bid,
                    "request_id": normalized_request_id,
                    f"{cycle_prefix}_cycle_start_at": to_utc_iso(start_at),
                    f"{cycle_prefix}_cycle_end_at": to_utc_iso(cycle_end_at),
                }
                if normalized_note:
                    order_metadata["note"] = normalized_note

                order = build_manual_paid_order(
                    bill_order_bid=generate_id(app),
                    creator_bid=normalized_user_bid,
                    order_type=order_type,
                    product_bid=product.product_bid,
                    subscription_bid=subscription.subscription_bid,
                    currency=product.currency,
                    provider_reference_id=_build_manual_grant_provider_reference(
                        normalized_request_id
                    ),
                    paid_at=granted_at,
                    metadata_json=order_metadata,
                )
                notification_status = _ensure_notification_extension_metadata(
                    order,
                    requested_at=granted_at,
                    operator_user_bid=normalized_operator_user_bid,
                    grant_channel=grant_channel,
                )

                db.session.add(order)
                db.session.flush()

                granted = grant_paid_order_credits(app, order)
                if not granted:
                    raise_error("server.billing.manualPlanGrantFailed")
                if not deferred:
                    stage_credit_granted_notification_for_order(
                        app,
                        creator_bid=order.creator_bid,
                        bill_order_bid=order.bill_order_bid,
                        commit=False,
                        enqueue=True,
                    )

                return ManualPlanGrantResult(
                    user_bid=normalized_user_bid,
                    product_bid=product.product_bid,
                    product_code=str(product.product_code or "").strip(),
                    subscription_bid=str(subscription.subscription_bid or "").strip(),
                    bill_order_bid=str(order.bill_order_bid or "").strip(),
                    current_period_start_at=start_at,
                    current_period_end_at=cycle_end_at,
                    effective_mode="after_current" if deferred else "immediate",
                    notification_status=notification_status,
                    reused_existing_request=False,
                )
        finally:
            with contextlib.suppress(LockError):
                grant_lock.release()

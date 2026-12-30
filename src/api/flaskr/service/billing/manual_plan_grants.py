"""Manual operator/admin billing plan grant helpers."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from flaskr.common.cache_provider import cache as redis
from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.util.datetime import now_utc, to_naive_utc, to_utc_iso
from flaskr.util.uuid import generate_id
from redis.exceptions import LockError

from .checkout import subscription_checkout_lock_key
from .consts import (
    BILLING_CHECKOUT_TYPE_ADMIN_MANUAL_PLAN_GRANT,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_ORDER_STATUS_INIT,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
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
    has_unsettled_plan_payment,
    lock_plan_grant_account,
    next_plan_grant_start,
    project_plan_grant,
    schedule_plan_grant,
)
from .primitives import normalize_bid as _normalize_bid
from .primitives import quantize_credit_amount
from .queries import (
    extract_order_metadata_datetime,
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
            BillingOrder.status.in_(
                (BILLING_ORDER_STATUS_INIT, BILLING_ORDER_STATUS_PAID)
            ),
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
        "requested_at": to_utc_iso(requested_at),
        "updated_at": to_utc_iso(requested_at),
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


def _existing_grant_result(order: BillingOrder) -> ManualPlanGrantResult:
    # Retry the same request without reactivating an old cycle. An unissued
    # plan's estimate follows any payment received since the original request.
    product = load_plan_product_by_bid(order.product_bid)
    metadata = order.metadata_json or {}
    start = extract_resolved_order_cycle_start_at(metadata)
    end = extract_resolved_order_cycle_end_at(metadata)
    if order.status == BILLING_ORDER_STATUS_INIT:
        current = _load_primary_active_subscription(
            order.creator_bid, as_of=now_utc(), for_update=True
        )
        start = next_plan_grant_start(current, before_order=order)
        if start is not None and product is not None:
            end = _resolve_manual_plan_cycle_end(
                product=product, start_at=start, deferred=True
            )
        else:
            start = extract_order_metadata_datetime(
                metadata, "scheduled_cycle_start_at"
            )
            end = extract_order_metadata_datetime(metadata, "scheduled_cycle_end_at")
    extensions = metadata.get("notification_extensions") or {}
    extension = extensions.get(_NOTIFICATION_EXTENSION_KEY) or {}
    return ManualPlanGrantResult(
        user_bid=order.creator_bid,
        product_bid=order.product_bid,
        product_code=product.product_code if product else "",
        subscription_bid=order.subscription_bid,
        bill_order_bid=order.bill_order_bid,
        current_period_start_at=start,
        current_period_end_at=end,
        effective_mode="after_current"
        if order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
        else "immediate",
        notification_status=extension.get("status")
        or _NOTIFICATION_STATUS_TEMPLATE_PENDING,
        reused_existing_request=True,
    )


def settle_manual_plan_order(app: Flask, order: BillingOrder) -> None:
    """Credit an issued plan and stage its notification in the caller's transaction."""
    if not grant_paid_order_credits(app, order):
        raise_error("server.billing.manualPlanGrantFailed")
    stage_credit_granted_notification_for_order(
        app,
        creator_bid=order.creator_bid,
        bill_order_bid=order.bill_order_bid,
        commit=False,
        enqueue=True,
    )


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
    """Issue a plan now or attach a gift to the next available renewal."""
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

        grant_lock = redis.lock(
            subscription_checkout_lock_key(app, normalized_user_bid),
            timeout=30,
            blocking_timeout=5,
        )
        if not grant_lock.acquire(blocking=True):
            raise_error("server.billing.manualPlanGrantBusy")

        try:
            with unit_of_work():
                # First grants also need a stable row to lock before replay checks.
                if not lock_plan_grant_account(normalized_user_bid):
                    raise_error("server.user.userNotFound")
                existing_order = _load_existing_manual_grant_order(
                    user_bid=normalized_user_bid,
                    request_id=normalized_request_id,
                )
                if existing_order is not None:
                    return _existing_grant_result(existing_order)

                product = load_plan_product_by_bid(
                    normalized_product_bid, active_only=True
                )
                if product is None:
                    raise_param_error("product_bid")
                if quantize_credit_amount(product.credit_amount) <= 0:
                    raise_error("server.billing.manualPlanGrantFailed")

                subscription = _load_primary_active_subscription(
                    normalized_user_bid, as_of=now_utc(), for_update=True
                )
                deferred_start_at, fixed_renewal = project_plan_grant(
                    subscription, for_update=True
                )
                if verify_preview and deferred_start_at != (
                    to_naive_utc(expected_deferred_start_at)
                    if expected_deferred_start_at
                    else None
                ):
                    raise_error("server.billing.manualPlanGrantTimingChanged")

                granted_at = now_utc()
                deferred = (
                    subscription is not None and effective_mode == "after_current"
                )
                if subscription is None:
                    if has_overdue_plan_grant(normalized_user_bid, as_of=granted_at):
                        raise_error("server.billing.manualPlanGrantBusy")
                    order_type = BILLING_ORDER_TYPE_SUBSCRIPTION_START
                else:
                    if not is_self_managed_billing_provider(
                        subscription.billing_provider
                    ):
                        raise_error(
                            "server.billing.adminPlanGrantProviderManagedConflict"
                        )
                    if subscription.current_period_end_at <= granted_at:
                        raise_error("server.billing.manualPlanGrantBusy")
                    if deferred and (
                        subscription.cancel_at_period_end
                        or subscription.status != BILLING_SUBSCRIPTION_STATUS_ACTIVE
                    ):
                        raise_error("server.billing.manualPlanGrantScheduleUnavailable")
                    order_type = (
                        BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
                        if deferred
                        else BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
                    )
                if not deferred and has_unsettled_plan_payment(
                    normalized_user_bid,
                    now=granted_at,
                    at_boundary=subscription is None,
                ):
                    raise_error("server.billing.subscriptionCheckoutBusy")
                start_at = deferred_start_at if deferred else granted_at
                cycle_end_at = _resolve_manual_plan_cycle_end(
                    product=product, start_at=start_at, deferred=deferred
                )
                if (
                    not deferred
                    and fixed_renewal
                    and cycle_end_at != subscription.current_period_end_at
                ):
                    raise_error("server.billing.manualPlanGrantRenewalConflict")

                subscription_metadata = {
                    "admin_manual_plan_grant": True,
                    "grant_channel": grant_channel,
                    "operator_user_bid": normalized_operator_user_bid,
                    "request_id": normalized_request_id,
                }
                if normalized_note:
                    subscription_metadata["note"] = normalized_note

                if subscription is None:
                    subscription = build_manual_subscription(
                        subscription_bid=generate_id(app),
                        creator_bid=normalized_user_bid,
                        product_bid=product.product_bid,
                        period_start_at=granted_at,
                        period_end_at=cycle_end_at,
                        metadata_json=subscription_metadata,
                    )
                elif not deferred:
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

                # A preview must never match a live renewal by cycle dates.
                cycle_prefix = "scheduled" if deferred else "applied"
                order_metadata = {
                    **subscription_metadata,
                    BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_ADMIN_MANUAL_PLAN_GRANT,
                    f"{cycle_prefix}_cycle_start_at": to_utc_iso(start_at),
                    f"{cycle_prefix}_cycle_end_at": to_utc_iso(cycle_end_at),
                }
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
                if deferred:
                    # The shared builder returns a transient zero-amount row.
                    # Only the renewal worker may mark a scheduled gift paid.
                    order.status = BILLING_ORDER_STATUS_INIT
                    order.paid_at = None
                notification_status = _ensure_notification_extension_metadata(
                    order,
                    requested_at=granted_at,
                    operator_user_bid=normalized_operator_user_bid,
                    grant_channel=grant_channel,
                )

                db.session.add(order)
                db.session.flush()

                if deferred:
                    schedule_plan_grant(app, subscription)
                else:
                    settle_manual_plan_order(app, order)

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

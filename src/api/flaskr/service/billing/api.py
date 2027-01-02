"""Expose the creator billing service API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.billing import primitives as billing_primitives
from flaskr.service.billing.admission import CreatorUsageAdmission, admit_creator_usage
from flaskr.service.billing.charges import (
    build_metric_charge,
    build_usage_metric_charges,
    resolve_credit_multiplier_label,
)
from flaskr.service.billing.credit_notifications import (
    assert_creator_debug_allowed,
    dry_run_credit_notifications,
    get_credit_notification_detail,
    get_operator_credit_notification_overview,
    list_credit_notification_email_templates,
    list_credit_notification_templates,
    list_credit_notifications,
    load_credit_notification_policy,
    load_credit_notification_policy_for_operator,
    requeue_credit_notification,
    resolve_creator_limit_state,
    save_credit_notification_email_template,
    save_credit_notification_policy,
    sync_credit_notification_template,
    update_credit_notification_email_template_status,
)
from flaskr.service.billing.customization import (
    build_provider_config_overrides,
    resolve_creator_public_integrations,
    resolve_creator_wechat_oauth_app_id,
    resolve_payment_integration_for_new_order,
    resolve_provider_credential_context,
)
from flaskr.service.billing.domains import (
    normalize_domain_host,
    resolve_checkout_creator_bid,
    resolve_checkout_domain,
    resolve_creator_bid_by_host,
    resolve_effective_custom_origin,
)
from flaskr.service.billing.manual_credit_grants import grant_manual_credits_to_user
from flaskr.service.billing.manual_plan_grants import (
    grant_manual_plan_to_user,
    load_manual_plan_grant_deferred_start,
    load_manual_plan_grant_options,
    void_manual_plan_preorders,
)
from flaskr.service.billing.operation_credits import (
    OperationCreditCaptureResult,
    OperationCreditReleaseResult,
    OperationCreditReservationResult,
    capture_reserved_operation_credits,
    release_reserved_operation_credits,
    reserve_operation_credits,
)
from flaskr.service.billing.ownership import resolve_shifu_creator_bid
from flaskr.service.billing.preorders import is_active_preorder_order
from flaskr.service.billing.queries import (
    load_primary_active_subscription,
    load_primary_active_subscription_end_map,
    load_renewing_subscriptions,
)
from flaskr.service.billing.read_models import (
    build_billing_catalog,
    build_operator_credit_orders_overview,
    build_operator_credit_orders_page,
    get_operator_credit_order_detail,
)
from flaskr.service.billing.referral_plan_rewards import (
    ReferralPlanRewardRequest,
    grant_referral_plan_reward,
)
from flaskr.service.billing.referral_reward_grants import (
    grant_referral_reward_credits_to_user,
    load_referral_reward_summary,
)
from flaskr.service.billing.subscriptions import (
    cancel_creator_subscription_renewals,
)
from flaskr.service.billing.trials import resolve_public_signup_trial
from flaskr.service.billing.wallets import (
    deduct_operator_credit_wallet_balance,
    persist_credit_wallet_snapshot,
    refresh_credit_wallet_snapshot,
    sync_credit_bucket_status,
)
from flaskr.service.common.models import raise_error

if TYPE_CHECKING:
    from decimal import Decimal

    from flask import Flask


def is_billing_enabled(*, default: bool = False) -> bool:
    """Return whether billing enabled."""
    try:
        return billing_primitives.is_billing_enabled(default=default)
    except TypeError:
        return billing_primitives.is_billing_enabled()


def quantize_credit_amount(value: object, *, precision: int | None = None) -> Decimal:
    """Quantize credit amount."""
    return billing_primitives.quantize_credit_amount(value, precision=precision)


def parse_credit_amount(
    value: object, *, field: str, max_places: int | None = None
) -> Decimal:
    """Validate a positive credit input before an operator action."""
    return billing_primitives.parse_credit_amount(
        value, field=field, max_places=max_places
    )


def credit_decimal_to_number(
    value: object, *, precision: int | None = None
) -> int | float:
    """Convert a credit Decimal to an API-safe number."""
    return billing_primitives.credit_decimal_to_number(value, precision=precision)


def to_decimal(value: object) -> Decimal:
    """Convert a value to the billing Decimal representation."""
    return billing_primitives.to_decimal(value)


def admit_creator_preview_usage(
    app: Flask,
    *,
    shifu_bid: str,
) -> CreatorUsageAdmission:
    """Admit preview usage against the course owner's debug limits and wallet."""
    creator_bid = str(resolve_shifu_creator_bid(app, shifu_bid) or "").strip()
    if not creator_bid:
        raise_error("server.shifu.shifuNotFound")
    assert_creator_debug_allowed(app, creator_bid)
    return admit_creator_usage(
        app,
        creator_bid=creator_bid,
        shifu_bid=shifu_bid,
    )


__all__ = [
    "CreatorUsageAdmission",
    "OperationCreditCaptureResult",
    "OperationCreditReleaseResult",
    "OperationCreditReservationResult",
    "ReferralPlanRewardRequest",
    "admit_creator_preview_usage",
    "admit_creator_usage",
    "assert_creator_debug_allowed",
    "build_billing_catalog",
    "build_metric_charge",
    "build_operator_credit_orders_overview",
    "build_operator_credit_orders_page",
    "build_provider_config_overrides",
    "build_usage_metric_charges",
    "cancel_creator_subscription_renewals",
    "capture_reserved_operation_credits",
    "credit_decimal_to_number",
    "deduct_operator_credit_wallet_balance",
    "dry_run_credit_notifications",
    "get_credit_notification_detail",
    "get_operator_credit_notification_overview",
    "get_operator_credit_order_detail",
    "grant_manual_credits_to_user",
    "grant_manual_plan_to_user",
    "grant_referral_plan_reward",
    "grant_referral_reward_credits_to_user",
    "is_active_preorder_order",
    "is_billing_enabled",
    "list_credit_notification_email_templates",
    "list_credit_notification_templates",
    "list_credit_notifications",
    "load_credit_notification_policy",
    "load_credit_notification_policy_for_operator",
    "load_manual_plan_grant_deferred_start",
    "load_manual_plan_grant_options",
    "load_primary_active_subscription",
    "load_primary_active_subscription_end_map",
    "load_referral_reward_summary",
    "load_renewing_subscriptions",
    "normalize_domain_host",
    "parse_credit_amount",
    "persist_credit_wallet_snapshot",
    "quantize_credit_amount",
    "refresh_credit_wallet_snapshot",
    "release_reserved_operation_credits",
    "requeue_credit_notification",
    "reserve_operation_credits",
    "resolve_checkout_creator_bid",
    "resolve_checkout_domain",
    "resolve_creator_bid_by_host",
    "resolve_creator_limit_state",
    "resolve_creator_public_integrations",
    "resolve_creator_wechat_oauth_app_id",
    "resolve_credit_multiplier_label",
    "resolve_effective_custom_origin",
    "resolve_payment_integration_for_new_order",
    "resolve_provider_credential_context",
    "resolve_public_signup_trial",
    "save_credit_notification_email_template",
    "save_credit_notification_policy",
    "sync_credit_bucket_status",
    "sync_credit_notification_template",
    "to_decimal",
    "update_credit_notification_email_template_status",
    "void_manual_plan_preorders",
]

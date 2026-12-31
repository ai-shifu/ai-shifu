"""Billing helper for referral invitation plan rewards."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.util.datetime import now_utc
from flaskr.util.uuid import generate_id

from .consts import (
    BILLING_CHECKOUT_TYPE_REFERRAL_INVITATION_REWARD,
    BILLING_METADATA_CHECKOUT_TYPE_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_PRODUCT_STATUS_ACTIVE,
    BILLING_PRODUCT_TYPE_PLAN,
    BILLING_TRIAL_PRODUCT_BID,
    BILLING_TRIAL_PRODUCT_CODE,
    BILLING_TRIAL_PRODUCT_METADATA_PUBLIC_FLAG,
)
from .manual_records import build_manual_paid_order, build_manual_subscription
from .models import (
    BillingOrder,
    BillingProduct,
    CreditLedgerEntry,
    CreditWalletBucket,
)
from .paid_order_grants import grant_paid_order_credits
from .payment_policy import MANUAL_PROVIDER
from .plan_placement import PlanCycleUnavailableError, place_reward_plan
from .queries import (
    load_primary_active_subscription,
)

if TYPE_CHECKING:
    from datetime import datetime

    from flask import Flask


@dataclass(slots=True, frozen=True)
class ReferralPlanRewardRequest:
    """Represent the request payload for referral plan reward."""

    reward_bid: str
    inviter_user_bid: str
    campaign_bid: str
    reward_rule_bid: str
    product_code: str
    cycle_count: int
    credit_amount: Decimal | None
    credit_validity_days: int | None
    timing_policy: str
    rule_snapshot: dict[str, Any]


@dataclass(slots=True, frozen=True)
class ReferralPlanRewardResult:
    """Capture the plan reward granted through a referral."""

    inviter_user_bid: str
    product_bid: str
    product_code: str
    subscription_bid: str
    bill_order_bid: str
    wallet_bucket_bid: str = ""
    ledger_bid: str = ""
    reused_existing_reward: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize this value as a dictionary."""
        return {
            "inviter_user_bid": self.inviter_user_bid,
            "product_bid": self.product_bid,
            "product_code": self.product_code,
            "subscription_bid": self.subscription_bid,
            "bill_order_bid": self.bill_order_bid,
            "wallet_bucket_bid": self.wallet_bucket_bid,
            "ledger_bid": self.ledger_bid,
            "reused_existing_reward": self.reused_existing_reward,
        }


def _provider_reference(reward_bid: str) -> str:
    return f"referral-reward:{reward_bid}"


def _normalize_bid(value: object) -> str:
    return str(value or "").strip()


def _load_reward_product(product_code: str) -> BillingProduct | None:
    return (
        BillingProduct.query.filter(
            BillingProduct.deleted == 0,
            BillingProduct.product_code == str(product_code or "").strip(),
            BillingProduct.product_type == BILLING_PRODUCT_TYPE_PLAN,
            BillingProduct.status == BILLING_PRODUCT_STATUS_ACTIVE,
        )
        .order_by(BillingProduct.id.desc())
        .first()
    )


def _load_product_by_bid(product_bid: str) -> BillingProduct | None:
    return (
        BillingProduct.query.filter(
            BillingProduct.deleted == 0,
            BillingProduct.product_bid == _normalize_bid(product_bid),
            BillingProduct.product_type == BILLING_PRODUCT_TYPE_PLAN,
        )
        .order_by(BillingProduct.id.desc())
        .first()
    )


def _is_trial_subscription_product(subscription: object, product: object) -> bool:
    product_bid = _normalize_bid(getattr(product, "product_bid", ""))
    product_code = str(getattr(product, "product_code", "") or "").strip()
    product_metadata = (
        product.metadata_json
        if product is not None and isinstance(product.metadata_json, dict)
        else {}
    )
    subscription_metadata = (
        subscription.metadata_json
        if subscription is not None and isinstance(subscription.metadata_json, dict)
        else {}
    )
    return (
        product_bid == BILLING_TRIAL_PRODUCT_BID
        or product_code == BILLING_TRIAL_PRODUCT_CODE
        or bool(product_metadata.get(BILLING_TRIAL_PRODUCT_METADATA_PUBLIC_FLAG))
        or bool(subscription_metadata.get("trial_bootstrap"))
    )


def _load_existing_order(
    *,
    inviter_user_bid: str,
    reward_bid: str,
) -> object | None:
    return (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == inviter_user_bid,
            BillingOrder.payment_provider == MANUAL_PROVIDER,
            BillingOrder.provider_reference_id == _provider_reference(reward_bid),
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
        )
        .order_by(BillingOrder.id.desc())
        .first()
    )


def _load_bucket_and_ledger(order: object) -> tuple[str, str]:
    bucket = (
        CreditWalletBucket.query.filter(
            CreditWalletBucket.deleted == 0,
            CreditWalletBucket.creator_bid == order.creator_bid,
            CreditWalletBucket.source_bid == order.bill_order_bid,
        )
        .order_by(CreditWalletBucket.id.desc())
        .first()
    )
    ledger = (
        CreditLedgerEntry.query.filter(
            CreditLedgerEntry.deleted == 0,
            CreditLedgerEntry.creator_bid == order.creator_bid,
            CreditLedgerEntry.source_bid == order.bill_order_bid,
        )
        .order_by(CreditLedgerEntry.id.desc())
        .first()
    )
    return (
        str(bucket.wallet_bucket_bid or "").strip() if bucket is not None else "",
        str(ledger.ledger_bid or "").strip() if ledger is not None else "",
    )


def _validate_reward_product(
    product: object,
    *,
    request: ReferralPlanRewardRequest,
) -> None:
    if request.credit_amount is not None:
        product_amount = Decimal(str(product.credit_amount or "0"))
        if product_amount != Decimal(str(request.credit_amount)):
            raise_error("server.billing.referralRewardProductMismatch")
    if int(request.cycle_count or 0) <= 0:
        raise_param_error("cycle_count")


def _classify_deferred_entitlement(
    active_subscription: object, current_product: object
) -> str:
    if _is_trial_subscription_product(active_subscription, current_product):
        return "trial"
    return "paid"


def _resolve_order_shape(
    *,
    request: ReferralPlanRewardRequest,
    product: object,
    now: datetime,
) -> tuple[object, int, datetime, datetime, dict[str, object]]:
    active_subscription = load_primary_active_subscription(
        request.inviter_user_bid,
        as_of=now,
    )
    metadata: dict[str, Any] = {
        BILLING_METADATA_CHECKOUT_TYPE_KEY: BILLING_CHECKOUT_TYPE_REFERRAL_INVITATION_REWARD,
        "referral_invitation_reward": True,
        "reward_bid": request.reward_bid,
        "campaign_bid": request.campaign_bid,
        "reward_rule_bid": request.reward_rule_bid,
        "rule_snapshot": request.rule_snapshot,
    }

    current_product = (
        _load_product_by_bid(_normalize_bid(active_subscription.product_bid))
        if active_subscription is not None
        else None
    )
    try:
        placement = place_reward_plan(
            active_subscription,
            current_product,
            product,
            now=now,
        )
    except PlanCycleUnavailableError:
        raise_error("server.common.systemError")
    cycle_start_at = placement.cycle_start_at
    cycle_end_at = placement.cycle_end_at

    if active_subscription is None:
        subscription = build_manual_subscription(
            subscription_bid=generate_id(None),
            creator_bid=request.inviter_user_bid,
            product_bid=product.product_bid,
            period_start_at=cycle_start_at,
            period_end_at=cycle_end_at,
            metadata_json={
                "referral_invitation_reward": True,
                "campaign_bid": request.campaign_bid,
                "reward_rule_bid": request.reward_rule_bid,
            },
        )
        metadata["applied_cycle_start_at"] = cycle_start_at.isoformat()
        metadata["applied_cycle_end_at"] = cycle_end_at.isoformat()
        return (
            subscription,
            placement.order_type,
            cycle_start_at,
            cycle_end_at,
            metadata,
        )

    metadata[BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY] = cycle_start_at.isoformat()
    metadata[BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY] = cycle_end_at.isoformat()
    metadata["deferred_after_entitlement"] = _classify_deferred_entitlement(
        active_subscription,
        current_product,
    )
    metadata["deferred_after_subscription_bid"] = active_subscription.subscription_bid
    if current_product is not None:
        metadata["deferred_after_product_bid"] = current_product.product_bid

    return (
        active_subscription,
        placement.order_type,
        cycle_start_at,
        cycle_end_at,
        metadata,
    )


def grant_referral_plan_reward(
    app: Flask,
    *,
    request: ReferralPlanRewardRequest,
) -> ReferralPlanRewardResult:
    """Grant one referral plan reward through billing order artifacts."""
    with app_context_scope(app), unit_of_work():
        normalized_reward_bid = _normalize_bid(request.reward_bid)
        normalized_inviter_user_bid = _normalize_bid(request.inviter_user_bid)
        if not normalized_reward_bid:
            raise_param_error("reward_bid")
        if not normalized_inviter_user_bid:
            raise_param_error("inviter_user_bid")

        product = _load_reward_product(request.product_code)
        if product is None:
            raise_param_error("product_code")
        _validate_reward_product(product, request=request)

        existing_order = _load_existing_order(
            inviter_user_bid=normalized_inviter_user_bid,
            reward_bid=normalized_reward_bid,
        )
        if existing_order is not None:
            grant_paid_order_credits(app, existing_order)

            bucket_bid, ledger_bid = _load_bucket_and_ledger(existing_order)
            return ReferralPlanRewardResult(
                inviter_user_bid=normalized_inviter_user_bid,
                product_bid=str(existing_order.product_bid or "").strip(),
                product_code=str(product.product_code or "").strip(),
                subscription_bid=str(existing_order.subscription_bid or "").strip(),
                bill_order_bid=str(existing_order.bill_order_bid or "").strip(),
                wallet_bucket_bid=bucket_bid,
                ledger_bid=ledger_bid,
                reused_existing_reward=True,
            )

        now = now_utc()
        safe_request = ReferralPlanRewardRequest(
            reward_bid=normalized_reward_bid,
            inviter_user_bid=normalized_inviter_user_bid,
            campaign_bid=_normalize_bid(request.campaign_bid),
            reward_rule_bid=_normalize_bid(request.reward_rule_bid),
            product_code=str(request.product_code or "").strip(),
            cycle_count=request.cycle_count,
            credit_amount=request.credit_amount,
            credit_validity_days=request.credit_validity_days,
            timing_policy=str(request.timing_policy or "").strip(),
            rule_snapshot=dict(request.rule_snapshot or {}),
        )
        subscription, order_type, _cycle_start_at, _cycle_end_at, metadata = (
            _resolve_order_shape(request=safe_request, product=product, now=now)
        )
        db.session.add(subscription)
        db.session.flush()

        order = build_manual_paid_order(
            bill_order_bid=generate_id(app),
            creator_bid=normalized_inviter_user_bid,
            order_type=order_type,
            product_bid=product.product_bid,
            subscription_bid=subscription.subscription_bid,
            currency=product.currency,
            provider_reference_id=_provider_reference(normalized_reward_bid),
            paid_at=now,
            metadata_json=metadata,
        )
        db.session.add(order)
        db.session.flush()

        grant_paid_order_credits(app, order)

        bucket_bid, ledger_bid = _load_bucket_and_ledger(order)
        return ReferralPlanRewardResult(
            inviter_user_bid=normalized_inviter_user_bid,
            product_bid=product.product_bid,
            product_code=str(product.product_code or "").strip(),
            subscription_bid=str(subscription.subscription_bid or "").strip(),
            bill_order_bid=str(order.bill_order_bid or "").strip(),
            wallet_bucket_bid=bucket_bid,
            ledger_bid=ledger_bid,
            reused_existing_reward=False,
        )

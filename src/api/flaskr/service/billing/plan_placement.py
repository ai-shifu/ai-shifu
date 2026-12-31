"""Decide how a plan joins what a creator already holds.

Every way of getting a plan while a creator may already hold one asks here: a
purchase, an operator or CLI grant and a referral reward. The answer is one
of two placements.

- Start now: the plan replaces the running one. The running period is never
  cut short, and the plans that wait move behind the new period end.
- Stack: the plan waits behind everything the creator already holds and
  starts when that has ended.

A creator without a subscription always starts now. The rules for a creator
who has one:

==========  ================================  ===============================
Who         Stack                             Start now
==========  ================================  ===============================
Purchase    Any tier. Paid with a native      A higher tier only. On a
            provider, in the currency of      self-managed subscription paid
            the running plan.                 natively, the plan must also
                                              reach the end of the running
                                              period.
Grant       Any tier.                         Any tier.
Reward      Always.                           Never.
==========  ================================  ===============================

Nothing is stacked on a subscription that its provider manages, that is
scheduled to cancel or that is not active, and the trial product is never the
plan that waits. A running trial takes a waiting plan like any other plan. A
reward is the exception: it is never refused, and on a provider-managed
subscription it waits behind the earlier rewards.

The trial asks nothing here: ``trials`` hands it out once, and only to a
creator who holds no plan. The queue of waiting plans lives in ``plan_queue``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from flaskr.service.common.models import raise_error
from flaskr.util.datetime import to_utc_iso

from .consts import (
    BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
    BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_TRIAL_PRODUCT_CODE,
    BILLING_TRIAL_PRODUCT_METADATA_PUBLIC_FLAG,
    LIVE_SUBSCRIPTION_STATUSES,
)
from .cycle_state_transitions import resolve_effective_subscription_cycle_window
from .cycles import (
    calculate_self_managed_billing_cycle_end,
    calculate_self_managed_billing_cycle_end_after_boundary,
)
from .models import BillingOrder
from .payment_policy import (
    MANUAL_PROVIDER,
    STRIPE_PROVIDER,
    is_manual_payment_provider,
    manual_payments_are_compatible,
)
from .plan_queue import (
    load_queued_plan_orders,
    resolve_plan_queue_tail,
    resolve_stacked_plan_window,
)
from .preorders import build_preorder_order_metadata, resolve_plan_tier
from .primitives import normalize_bid as _normalize_bid
from .queries import extract_order_metadata_datetime
from .reserved_renewal_activation import is_referral_invitation_renewal
from .subscriptions import is_self_managed_billing_provider

if TYPE_CHECKING:
    from datetime import datetime

    from .models import BillingProduct, BillingSubscription

PLAN_PLACEMENT_START_NOW = "start_now"
PLAN_PLACEMENT_STACK = "stack"

PlanPlacementKind = Literal["start_now", "stack"]
PlanStackRestriction = Literal["provider_managed", "immediate_only"]


class PlanCycleUnavailableError(Exception):
    """A granted plan has no cycle to place: no interval, or no time left."""


@dataclass(slots=True, frozen=True)
class PlanPlacement:
    """Where one plan goes, and the order that records it."""

    kind: PlanPlacementKind
    order_type: int
    # The plan the creator runs now, when there is one.
    current_product: BillingProduct | None
    target_product: BillingProduct
    # The cycle the plan gets. A purchase that starts now has none yet: its
    # cycle begins when the order is paid.
    cycle_start_at: datetime | None = None
    cycle_end_at: datetime | None = None

    @property
    def is_stacked(self) -> bool:
        """Tell whether the plan waits behind the ones already held."""
        return self.kind == PLAN_PLACEMENT_STACK

    def cycle_metadata(self) -> dict[str, object]:
        """Return the order metadata that pins the cycle of this placement."""
        if self.cycle_start_at is None or self.cycle_end_at is None:
            return {}
        if self.is_stacked:
            return {
                BILLING_METADATA_RENEWAL_CYCLE_START_AT_KEY: to_utc_iso(
                    self.cycle_start_at
                ),
                BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY: to_utc_iso(
                    self.cycle_end_at
                ),
            }
        return {
            "applied_cycle_start_at": to_utc_iso(self.cycle_start_at),
            "applied_cycle_end_at": to_utc_iso(self.cycle_end_at),
        }

    def preorder_metadata(
        self,
        subscription: BillingSubscription,
        *,
        checkout_started: bool,
    ) -> dict[str, object]:
        """Return the order metadata of a stacked plan a creator can see waiting."""
        if (
            not self.is_stacked
            or self.current_product is None
            or self.cycle_start_at is None
            or self.cycle_end_at is None
        ):
            raise_error("server.billing.subscriptionPreorderUnavailable")
        return build_preorder_order_metadata(
            subscription=subscription,
            current_product=self.current_product,
            target_product=self.target_product,
            effective_at=self.cycle_start_at,
            cycle_end_at=self.cycle_end_at,
            checkout_started=checkout_started,
        )


def is_trial_product(product: BillingProduct) -> bool:
    """Identify a trial by its catalog code or public offer flag."""
    metadata = product.metadata_json if isinstance(product.metadata_json, dict) else {}
    return str(
        product.product_code or ""
    ).strip() == BILLING_TRIAL_PRODUCT_CODE or bool(
        metadata.get(BILLING_TRIAL_PRODUCT_METADATA_PUBLIC_FLAG)
    )


def resolve_plan_stack_restriction(
    subscription: BillingSubscription | None,
    current_product: BillingProduct | None,
) -> PlanStackRestriction | None:
    """Tell why a subscription takes no stacked plan, or None when it does.

    ``provider_managed``: the payment provider owns the cycle, so the platform
    can neither stack on it nor start a granted plan on it. ``immediate_only``:
    the subscription ends with its running period, so a plan behind it would
    never start.
    """
    if subscription is None:
        return None
    if not is_self_managed_billing_provider(subscription.billing_provider):
        return "provider_managed"
    if (
        current_product is None
        or subscription.cancel_at_period_end
        or subscription.status != BILLING_SUBSCRIPTION_STATUS_ACTIVE
    ):
        return "immediate_only"
    return None


def keep_running_period_end(
    subscription: BillingSubscription | None,
    *,
    effective_from: datetime,
    effective_to: datetime,
) -> datetime:
    """Let a plan that starts now extend the running period, never cut it.

    The running plan keeps its credits until the later of the two period
    ends, so the new period ends there too. A provider-managed cycle follows
    its provider and is left as it is.
    """
    if (
        subscription is None
        or subscription.status not in LIVE_SUBSCRIPTION_STATUSES
        or not is_self_managed_billing_provider(subscription.billing_provider)
    ):
        return effective_to
    running_period = resolve_effective_subscription_cycle_window(
        subscription,
        as_of=effective_from,
    )
    if running_period is None:
        return effective_to
    return max(effective_to, running_period.end_at)


def _stack(
    subscription: BillingSubscription,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
) -> PlanPlacement:
    restriction = resolve_plan_stack_restriction(subscription, current_product)
    if restriction == "provider_managed":
        raise_error("server.billing.subscriptionPreorderProviderUnsupported")
    if (
        restriction is not None
        # A trial is handed out once and never waits behind another plan.
        or is_trial_product(target_product)
    ):
        raise_error("server.billing.subscriptionPreorderUnavailable")
    window = resolve_stacked_plan_window(subscription, target_product)
    if window is None:
        raise_error("server.billing.subscriptionPreorderUnavailable")
    return PlanPlacement(
        kind=PLAN_PLACEMENT_STACK,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        current_product=current_product,
        target_product=target_product,
        cycle_start_at=window[0],
        cycle_end_at=window[1],
    )


def _check_upgrade(
    subscription: BillingSubscription,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
    *,
    payment_provider: str,
    now: datetime,
) -> None:
    self_managed = is_self_managed_billing_provider(subscription.billing_provider)
    if (
        self_managed
        and payment_provider == STRIPE_PROVIDER
        and load_queued_plan_orders(subscription)
    ):
        # Stripe would take over the cycle, and the plans that wait behind
        # the running one could never start on a provider-managed cycle.
        raise_error("server.billing.subscriptionPreorderProviderUnsupported")
    current_tier = resolve_plan_tier(current_product)
    target_tier = resolve_plan_tier(target_product)
    if current_tier is None or target_tier is None:
        raise_error("server.order.orderStatusError")
    if target_tier <= current_tier:
        raise_error("server.billing.subscriptionUpgradeOnly")

    if (
        not self_managed
        or payment_provider == STRIPE_PROVIDER
        or current_product is None
        # What is left of a trial is never worth keeping a paid plan away.
        or is_trial_product(current_product)
    ):
        return
    running_period_end_at = subscription.current_period_end_at
    # One full cycle counted from today, so a plan of the same length as the
    # running one always qualifies, whichever day it is bought on.
    own_period_end_at = calculate_self_managed_billing_cycle_end_after_boundary(
        target_product,
        cycle_boundary_at=now,
    )
    if (
        running_period_end_at is not None
        and own_period_end_at is not None
        and own_period_end_at < running_period_end_at
    ):
        # The higher tier would otherwise run for the rest of a longer plan
        # at the price of a shorter one.
        raise_error("server.billing.subscriptionUpgradePeriodTooShort")


def place_purchased_plan(
    subscription: BillingSubscription | None,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
    *,
    kind: PlanPlacementKind,
    payment_provider: str,
    now: datetime,
) -> PlanPlacement:
    """Place a plan a creator pays for."""
    if subscription is None:
        return PlanPlacement(
            kind=PLAN_PLACEMENT_START_NOW,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_START,
            current_product=None,
            target_product=target_product,
        )

    same_currency = (
        current_product is None or current_product.currency == target_product.currency
    )
    if kind == PLAN_PLACEMENT_STACK:
        if not is_manual_payment_provider(payment_provider) or not same_currency:
            raise_error("server.billing.subscriptionPreorderProviderUnsupported")
        return _stack(subscription, current_product, target_product)

    if not same_currency and manual_payments_are_compatible(
        subscription.billing_provider, payment_provider
    ):
        raise_error("server.billing.subscriptionPreorderProviderUnsupported")
    _check_upgrade(
        subscription,
        current_product,
        target_product,
        payment_provider=payment_provider,
        now=now,
    )
    return PlanPlacement(
        kind=PLAN_PLACEMENT_START_NOW,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
        current_product=current_product,
        target_product=target_product,
    )


def _own_cycle_end(product: BillingProduct, cycle_start_at: datetime) -> datetime:
    cycle_end_at = calculate_self_managed_billing_cycle_end(
        product,
        cycle_start_at=cycle_start_at,
    )
    if cycle_end_at is None or cycle_end_at <= cycle_start_at:
        raise PlanCycleUnavailableError
    return cycle_end_at


def place_granted_plan(
    subscription: BillingSubscription | None,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
    *,
    kind: PlanPlacementKind,
    now: datetime,
    cycle_end_at: datetime | None = None,
) -> PlanPlacement:
    """Place a plan the platform hands out: an operator or a CLI grant.

    ``cycle_end_at`` replaces the plan's own cycle end when the plan starts
    now. A stacked plan always gets one cycle of its own.
    """
    if subscription is not None and not is_self_managed_billing_provider(
        subscription.billing_provider
    ):
        raise_error("server.billing.adminPlanGrantProviderManagedConflict")
    if subscription is not None and kind == PLAN_PLACEMENT_STACK:
        return _stack(subscription, current_product, target_product)
    if subscription is not None and is_trial_product(target_product):
        # Started on top of a plan, the trial would replace that plan for the
        # rest of its period.
        raise_error("server.billing.manualPlanGrantFailed")

    own_cycle_end_at = cycle_end_at or _own_cycle_end(target_product, now)
    if own_cycle_end_at <= now:
        raise PlanCycleUnavailableError
    return PlanPlacement(
        kind=PLAN_PLACEMENT_START_NOW,
        order_type=(
            BILLING_ORDER_TYPE_SUBSCRIPTION_START
            if subscription is None
            else BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
        ),
        current_product=current_product,
        target_product=target_product,
        cycle_start_at=now,
        cycle_end_at=keep_running_period_end(
            subscription,
            effective_from=now,
            effective_to=own_cycle_end_at,
        ),
    )


def _latest_reward_cycle_end_after(
    subscription: BillingSubscription,
    boundary_at: datetime,
) -> datetime | None:
    latest_cycle_end_at: datetime | None = None
    for order in (
        BillingOrder.query.filter(
            BillingOrder.deleted == 0,
            BillingOrder.creator_bid == _normalize_bid(subscription.creator_bid),
            BillingOrder.subscription_bid
            == _normalize_bid(subscription.subscription_bid),
            BillingOrder.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            BillingOrder.status == BILLING_ORDER_STATUS_PAID,
            BillingOrder.payment_provider == MANUAL_PROVIDER,
        )
        .order_by(BillingOrder.id.asc())
        .all()
    ):
        if not is_referral_invitation_renewal(order):
            continue
        metadata = order.metadata_json if isinstance(order.metadata_json, dict) else {}
        cycle_end_at = extract_order_metadata_datetime(
            metadata,
            BILLING_METADATA_RENEWAL_CYCLE_END_AT_KEY,
        )
        if cycle_end_at is None or cycle_end_at <= boundary_at:
            continue
        if latest_cycle_end_at is None or cycle_end_at > latest_cycle_end_at:
            latest_cycle_end_at = cycle_end_at
    return latest_cycle_end_at


def place_reward_plan(
    subscription: BillingSubscription | None,
    current_product: BillingProduct | None,
    target_product: BillingProduct,
    *,
    now: datetime,
) -> PlanPlacement:
    """Place a plan a creator earned. A reward is never refused.

    It starts now for a creator without a subscription and otherwise waits
    behind everything the creator holds, whatever state the subscription is
    in. A provider-managed subscription renews by its provider, so a reward
    only waits behind the earlier rewards there.
    """
    if subscription is None:
        return PlanPlacement(
            kind=PLAN_PLACEMENT_START_NOW,
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_START,
            current_product=None,
            target_product=target_product,
            cycle_start_at=now,
            cycle_end_at=_own_cycle_end(target_product, now),
        )

    if is_self_managed_billing_provider(subscription.billing_provider):
        cycle_start_at = resolve_plan_queue_tail(subscription) or now
    else:
        cycle_start_at = subscription.current_period_end_at or now
        cycle_start_at = (
            _latest_reward_cycle_end_after(subscription, cycle_start_at)
            or cycle_start_at
        )
    cycle_end_at = calculate_self_managed_billing_cycle_end_after_boundary(
        target_product,
        cycle_boundary_at=cycle_start_at,
    )
    if cycle_end_at is None or cycle_end_at <= cycle_start_at:
        raise PlanCycleUnavailableError
    return PlanPlacement(
        kind=PLAN_PLACEMENT_STACK,
        order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
        current_product=current_product,
        target_product=target_product,
        cycle_start_at=cycle_start_at,
        cycle_end_at=cycle_end_at,
    )

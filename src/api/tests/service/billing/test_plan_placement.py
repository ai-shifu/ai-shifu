"""Pin the one rule table that places a plan, for every way of getting one."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from flaskr.service.billing.consts import (
    BILLING_INTERVAL_MONTH,
    BILLING_INTERVAL_YEAR,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_START,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_SUBSCRIPTION_STATUS_PAST_DUE,
    BILLING_TRIAL_PRODUCT_CODE,
)
from flaskr.service.billing.models import BillingProduct, BillingSubscription
from flaskr.service.billing.plan_placement import (
    PlanCycleUnavailableError,
    place_granted_plan,
    place_purchased_plan,
    place_reward_plan,
    resolve_plan_stack_restriction,
)
from flaskr.service.common.models import ERROR_CODE, AppError

if TYPE_CHECKING:
    from flask import Flask

# 12:00 on March 10 in the self-managed billing time zone (UTC+8). Cycles end
# with the last second of a day there, which is 15:59:59 UTC.
NOW = datetime(2026, 3, 10, 4, 0, 0)
# A month that starts today runs 30 days and ends with April 8.
MONTH_STARTED_TODAY_END = datetime(2026, 4, 8, 15, 59, 59)
# One full month counted from today ends with April 9.
FULL_MONTH_FROM_TODAY_END = datetime(2026, 4, 9, 15, 59, 59)
# The running period ends with March 20; a month behind it ends with April 19.
PERIOD_END = datetime(2026, 3, 20, 15, 59, 59)
MONTH_AFTER_PERIOD_END = datetime(2026, 4, 19, 15, 59, 59)
LONG_PERIOD_END = datetime(2026, 9, 30, 15, 59, 59)


def _product(
    *,
    tier: int | None = 1,
    code: str = "paid",
    interval: int = BILLING_INTERVAL_MONTH,
    currency: str = "CNY",
) -> BillingProduct:
    return BillingProduct(
        product_bid=uuid4().hex,
        product_code=code,
        currency=currency,
        sort_order=tier,
        billing_interval=interval,
        billing_interval_count=1,
    )


def _subscription(
    *,
    provider: str = "alipay",
    period_end: datetime | None = PERIOD_END,
    status: int = BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    cancel_at_period_end: int = 0,
) -> BillingSubscription:
    return BillingSubscription(
        subscription_bid=uuid4().hex,
        creator_bid=uuid4().hex,
        billing_provider=provider,
        status=status,
        cancel_at_period_end=cancel_at_period_end,
        current_period_start_at=NOW - timedelta(days=20),
        current_period_end_at=period_end,
    )


def _error(exc_info: pytest.ExceptionInfo[AppError]) -> str:
    return next(key for key, code in ERROR_CODE.items() if code == exc_info.value.code)


# --- Without a subscription every plan starts now ---------------------------


@pytest.mark.parametrize("kind", ["start_now", "stack"])
def test_a_first_plan_starts_now_whatever_was_asked(kind: str, app: Flask) -> None:
    target = _product()
    with app.app_context():
        bought = place_purchased_plan(
            None, None, target, kind=kind, payment_provider="alipay", now=NOW
        )
        granted = place_granted_plan(None, None, target, kind=kind, now=NOW)
        earned = place_reward_plan(None, None, target, now=NOW)

    for placement in (bought, granted, earned):
        assert placement.kind == "start_now"
        assert placement.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_START
    # A purchase gets its cycle when it is paid.
    assert (bought.cycle_start_at, bought.cycle_end_at) == (None, None)
    assert bought.cycle_metadata() == {}
    for placement in (granted, earned):
        assert placement.cycle_start_at == NOW
        assert placement.cycle_end_at == MONTH_STARTED_TODAY_END
    assert granted.cycle_metadata() == {
        "applied_cycle_start_at": "2026-03-10T04:00:00Z",
        "applied_cycle_end_at": "2026-04-08T15:59:59Z",
    }


# --- Stack -------------------------------------------------------------------


@pytest.mark.parametrize(
    "gate",
    [
        "lower-tier",
        "same-tier",
        "higher-tier",
        "missing-tier",
        "trial-current",
        "platform-granted",
        "legacy-pingxx",
        "other-native-provider",
    ],
)
@pytest.mark.parametrize("who", ["purchase", "grant", "reward"])
def test_any_plan_is_stacked_behind_the_running_period(
    who: str, gate: str, app: Flask
) -> None:
    subscription = _subscription()
    current = _product(tier=2)
    target = _product(tier=1)
    if gate == "same-tier":
        target.sort_order = 2
    elif gate == "higher-tier":
        target.sort_order = 3
    elif gate == "missing-tier":
        current.sort_order = None
        target.sort_order = None
    elif gate == "trial-current":
        current.product_code = BILLING_TRIAL_PRODUCT_CODE
        subscription.billing_provider = "manual"
    elif gate == "platform-granted":
        subscription.billing_provider = "manual"
    elif gate == "legacy-pingxx":
        subscription.billing_provider = "pingxx"

    with app.app_context():
        if who == "purchase":
            placement = place_purchased_plan(
                subscription,
                current,
                target,
                kind="stack",
                payment_provider=(
                    "wechatpay" if gate == "other-native-provider" else "alipay"
                ),
                now=NOW,
            )
        elif who == "grant":
            placement = place_granted_plan(
                subscription, current, target, kind="stack", now=NOW
            )
        else:
            placement = place_reward_plan(subscription, current, target, now=NOW)

    assert placement.kind == "stack"
    assert placement.is_stacked
    assert placement.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
    assert placement.cycle_start_at == PERIOD_END
    assert placement.cycle_end_at == MONTH_AFTER_PERIOD_END
    assert placement.cycle_metadata() == {
        "renewal_cycle_start_at": "2026-03-20T15:59:59Z",
        "renewal_cycle_end_at": "2026-04-19T15:59:59Z",
    }
    if who != "reward":
        metadata = placement.preorder_metadata(subscription, checkout_started=True)
        assert metadata["checkout_type"] == "subscription_preorder"
        assert metadata["preorder_state"] == "pending_effective"
        assert metadata["current_product_bid"] == current.product_bid
        assert metadata["target_product_bid"] == target.product_bid
        assert metadata["renewal_cycle_start_at"] == "2026-03-20T15:59:59Z"
        assert metadata["renewal_cycle_end_at"] == "2026-04-19T15:59:59Z"


_STACK_REFUSALS = {
    "cancel-scheduled": "server.billing.subscriptionPreorderUnavailable",
    "inactive": "server.billing.subscriptionPreorderUnavailable",
    "missing-current": "server.billing.subscriptionPreorderUnavailable",
    "trial-target": "server.billing.subscriptionPreorderUnavailable",
    "trial-offer-target": "server.billing.subscriptionPreorderUnavailable",
    "missing-period": "server.billing.subscriptionPreorderUnavailable",
    "no-cycle": "server.billing.subscriptionPreorderUnavailable",
}


def _refused_stack_state(
    gate: str,
) -> tuple[BillingSubscription, BillingProduct | None, BillingProduct]:
    subscription = _subscription()
    current: BillingProduct | None = _product(tier=2)
    target = _product(tier=1)
    if gate == "cancel-scheduled":
        subscription.cancel_at_period_end = 1
    elif gate == "inactive":
        subscription.status = BILLING_SUBSCRIPTION_STATUS_PAST_DUE
    elif gate == "missing-current":
        current = None
    elif gate == "trial-target":
        target.product_code = BILLING_TRIAL_PRODUCT_CODE
    elif gate == "trial-offer-target":
        target.metadata_json = {"public_trial_offer": True}
    elif gate == "missing-period":
        subscription.current_period_end_at = None
    elif gate == "no-cycle":
        target.billing_interval_count = 0
    return subscription, current, target


@pytest.mark.parametrize("gate", sorted(_STACK_REFUSALS))
@pytest.mark.parametrize("who", ["purchase", "grant"])
def test_a_purchase_and_a_grant_share_one_set_of_stack_refusals(
    who: str, gate: str, app: Flask
) -> None:
    subscription, current, target = _refused_stack_state(gate)

    def place() -> object:
        if who == "purchase":
            return place_purchased_plan(
                subscription,
                current,
                target,
                kind="stack",
                payment_provider="alipay",
                now=NOW,
            )
        return place_granted_plan(subscription, current, target, kind="stack", now=NOW)

    with app.app_context(), pytest.raises(AppError) as exc_info:
        place()
    assert _error(exc_info) == _STACK_REFUSALS[gate]


@pytest.mark.parametrize(
    "gate", ["stripe-subscription", "stripe-payment", "currency-mismatch"]
)
def test_a_stacked_purchase_needs_a_native_payment_in_the_plan_currency(
    gate: str, app: Flask
) -> None:
    subscription = _subscription(
        provider="stripe" if gate == "stripe-subscription" else "alipay"
    )
    current = _product(tier=2)
    target = _product(tier=1, currency="USD" if gate == "currency-mismatch" else "CNY")

    with app.app_context(), pytest.raises(AppError) as exc_info:
        place_purchased_plan(
            subscription,
            current,
            target,
            kind="stack",
            payment_provider="stripe" if gate == "stripe-payment" else "alipay",
            now=NOW,
        )
    assert _error(exc_info) == "server.billing.subscriptionPreorderProviderUnsupported"


@pytest.mark.parametrize("gate", ["cancel-scheduled", "inactive", "missing-current"])
def test_a_reward_is_never_refused(gate: str, app: Flask) -> None:
    subscription, current, target = _refused_stack_state(gate)

    with app.app_context():
        placement = place_reward_plan(subscription, current, target, now=NOW)

    assert placement.is_stacked
    assert placement.cycle_start_at == PERIOD_END
    assert placement.cycle_end_at == MONTH_AFTER_PERIOD_END


def test_a_reward_waits_behind_the_period_of_a_provider_managed_subscription(
    app: Flask,
) -> None:
    subscription = _subscription(provider="stripe")
    with app.app_context():
        placement = place_reward_plan(
            subscription, _product(tier=2), _product(), now=NOW
        )

    assert placement.is_stacked
    assert placement.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
    assert placement.cycle_start_at == PERIOD_END
    assert placement.cycle_end_at == MONTH_AFTER_PERIOD_END


# --- Start now: a purchase ---------------------------------------------------


@pytest.mark.parametrize(
    ("subscription_provider", "payment_provider"),
    [
        ("pingxx", "alipay"),
        ("pingxx", "wechatpay"),
        ("alipay", "alipay"),
        ("alipay", "wechatpay"),
        ("wechatpay", "alipay"),
        ("wechatpay", "wechatpay"),
        ("manual", "alipay"),
        ("manual", "wechatpay"),
        ("stripe", "stripe"),
        ("stripe", "alipay"),
        ("alipay", "stripe"),
    ],
)
@pytest.mark.parametrize("target_tier", ["lower", "equal", "higher", "missing"])
def test_a_purchase_starts_now_only_as_a_move_to_a_higher_tier(
    target_tier: str, subscription_provider: str, payment_provider: str, app: Flask
) -> None:
    subscription = _subscription(provider=subscription_provider)
    current = _product(tier=2)
    target = _product(
        tier={"lower": 1, "equal": 2, "higher": 3, "missing": None}[target_tier]
    )

    def place() -> object:
        return place_purchased_plan(
            subscription,
            current,
            target,
            kind="start_now",
            payment_provider=payment_provider,
            now=NOW,
        )

    with app.app_context():
        if target_tier == "higher":
            placement = place()
            assert placement.kind == "start_now"
            assert placement.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
            # The cycle begins when the order is paid.
            assert placement.cycle_metadata() == {}
            return
        with pytest.raises(AppError) as exc_info:
            place()
    assert _error(exc_info) == (
        "server.order.orderStatusError"
        if target_tier == "missing"
        else "server.billing.subscriptionUpgradeOnly"
    )


@pytest.mark.parametrize(
    ("case", "refused"),
    [
        # A month bought on top of most of a year ends long before the year.
        pytest.param("month-on-a-long-period", True, id="month-on-a-long-period"),
        pytest.param("year-on-a-long-period", False, id="year-on-a-long-period"),
        # A plan as long as the running one qualifies on any day it is bought.
        pytest.param("month-ending-the-same-day", False, id="ends-the-same-day"),
        pytest.param("month-ending-a-day-early", True, id="ends-a-day-early"),
        pytest.param("trial-running", False, id="trial-running"),
        pytest.param("stripe-pays", False, id="stripe-pays"),
        pytest.param("stripe-runs", False, id="stripe-runs"),
    ],
)
def test_an_upgrade_must_reach_the_end_of_the_running_period(
    case: str, refused: bool, app: Flask
) -> None:
    period_end = {
        "month-ending-the-same-day": FULL_MONTH_FROM_TODAY_END,
        "month-ending-a-day-early": FULL_MONTH_FROM_TODAY_END + timedelta(days=1),
    }.get(case, LONG_PERIOD_END)
    subscription = _subscription(
        provider="stripe" if case == "stripe-runs" else "alipay",
        period_end=period_end,
    )
    current = _product(
        tier=2,
        code=BILLING_TRIAL_PRODUCT_CODE if case == "trial-running" else "paid",
    )
    target = _product(
        tier=3,
        code="target",
        interval=(
            BILLING_INTERVAL_YEAR
            if case == "year-on-a-long-period"
            else BILLING_INTERVAL_MONTH
        ),
    )

    def place() -> object:
        return place_purchased_plan(
            subscription,
            current,
            target,
            kind="start_now",
            payment_provider="stripe" if case == "stripe-pays" else "alipay",
            now=NOW,
        )

    with app.app_context():
        if not refused:
            assert place().order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
            return
        with pytest.raises(AppError) as exc_info:
            place()
    assert _error(exc_info) == "server.billing.subscriptionUpgradePeriodTooShort"


def test_an_upgrade_in_another_currency_is_refused_between_native_providers(
    app: Flask,
) -> None:
    with app.app_context(), pytest.raises(AppError) as exc_info:
        place_purchased_plan(
            _subscription(),
            _product(tier=2),
            _product(tier=3, currency="USD"),
            kind="start_now",
            payment_provider="wechatpay",
            now=NOW,
        )
    assert _error(exc_info) == "server.billing.subscriptionPreorderProviderUnsupported"


# --- Start now: a grant ------------------------------------------------------


@pytest.mark.parametrize("target_tier", [1, 2, 3, None])
@pytest.mark.parametrize(
    ("period_end", "expected_end"),
    [
        # The month the plan brings outlasts the running period.
        pytest.param(PERIOD_END, MONTH_STARTED_TODAY_END, id="extends"),
        # The running period outlasts the month and is never cut short.
        pytest.param(LONG_PERIOD_END, LONG_PERIOD_END, id="never-shortens"),
    ],
)
@pytest.mark.parametrize("gate", ["active", "cancel-scheduled", "inactive"])
def test_a_grant_starts_any_tier_now_and_never_shortens_the_period(
    gate: str,
    period_end: datetime,
    expected_end: datetime,
    target_tier: int | None,
    app: Flask,
) -> None:
    subscription = _subscription(
        provider="manual",
        period_end=period_end,
        cancel_at_period_end=int(gate == "cancel-scheduled"),
        status=(
            BILLING_SUBSCRIPTION_STATUS_PAST_DUE
            if gate == "inactive"
            else BILLING_SUBSCRIPTION_STATUS_ACTIVE
        ),
    )
    with app.app_context():
        placement = place_granted_plan(
            subscription,
            _product(tier=2),
            _product(tier=target_tier),
            kind="start_now",
            now=NOW,
        )

    assert placement.kind == "start_now"
    assert placement.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    assert placement.cycle_start_at == NOW
    assert placement.cycle_end_at == expected_end


def test_a_trial_is_never_granted_on_top_of_a_plan(app: Flask) -> None:
    trial = _product(tier=1, code=BILLING_TRIAL_PRODUCT_CODE)

    with app.app_context(), pytest.raises(AppError) as exc_info:
        place_granted_plan(
            _subscription(), _product(tier=2), trial, kind="start_now", now=NOW
        )
    assert _error(exc_info) == "server.billing.manualPlanGrantFailed"

    # A creator who holds no plan can still be handed the trial.
    with app.app_context():
        placement = place_granted_plan(None, None, trial, kind="start_now", now=NOW)
    assert placement.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_START


@pytest.mark.parametrize("kind", ["start_now", "stack"])
def test_nothing_is_granted_on_a_provider_managed_subscription(
    kind: str, app: Flask
) -> None:
    with app.app_context(), pytest.raises(AppError) as exc_info:
        place_granted_plan(
            _subscription(provider="stripe"),
            _product(tier=2),
            _product(tier=3),
            kind=kind,
            now=NOW,
        )
    assert _error(exc_info) == "server.billing.adminPlanGrantProviderManagedConflict"


def test_a_grant_may_name_its_own_end_which_still_never_shortens(app: Flask) -> None:
    chosen_end = datetime(2026, 5, 1, 0, 0, 0)
    with app.app_context():
        first = place_granted_plan(
            None, None, _product(), kind="start_now", now=NOW, cycle_end_at=chosen_end
        )
        on_a_long_period = place_granted_plan(
            _subscription(provider="manual", period_end=LONG_PERIOD_END),
            _product(tier=2),
            _product(tier=3),
            kind="start_now",
            now=NOW,
            cycle_end_at=chosen_end,
        )

    assert first.cycle_end_at == chosen_end
    assert on_a_long_period.cycle_end_at == LONG_PERIOD_END


@pytest.mark.parametrize("gate", ["no-cycle", "end-in-the-past"])
def test_a_plan_without_a_cycle_cannot_be_granted_or_earned(
    gate: str, app: Flask
) -> None:
    target = _product()
    cycle_end_at = None
    if gate == "no-cycle":
        target.billing_interval_count = 0
    else:
        cycle_end_at = NOW - timedelta(seconds=1)

    with app.app_context():
        with pytest.raises(PlanCycleUnavailableError):
            place_granted_plan(
                None,
                None,
                target,
                kind="start_now",
                now=NOW,
                cycle_end_at=cycle_end_at,
            )
        if gate == "no-cycle":
            with pytest.raises(PlanCycleUnavailableError):
                place_reward_plan(None, None, target, now=NOW)
            with pytest.raises(PlanCycleUnavailableError):
                place_reward_plan(_subscription(), _product(tier=2), target, now=NOW)


# --- What the operator dialog is told ---------------------------------------


@pytest.mark.parametrize(
    ("gate", "restriction"),
    [
        ("active", None),
        ("platform-granted", None),
        ("trial-current", None),
        ("stripe", "provider_managed"),
        ("cancel-scheduled", "immediate_only"),
        ("inactive", "immediate_only"),
        ("missing-current", "immediate_only"),
    ],
)
def test_stack_restriction_names_why_a_subscription_takes_no_waiting_plan(
    gate: str, restriction: str | None
) -> None:
    subscription = _subscription(
        provider={"stripe": "stripe", "platform-granted": "manual"}.get(gate, "alipay"),
        cancel_at_period_end=int(gate == "cancel-scheduled"),
        status=(
            BILLING_SUBSCRIPTION_STATUS_PAST_DUE
            if gate == "inactive"
            else BILLING_SUBSCRIPTION_STATUS_ACTIVE
        ),
    )
    current = (
        None
        if gate == "missing-current"
        else _product(
            code=BILLING_TRIAL_PRODUCT_CODE if gate == "trial-current" else "paid"
        )
    )

    assert resolve_plan_stack_restriction(subscription, current) == restriction
    assert resolve_plan_stack_restriction(None, None) is None

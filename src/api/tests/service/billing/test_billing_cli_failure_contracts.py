"""Exercise billing maintenance commands through Click and real database writes."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from flaskr.dao import db
from flaskr.service.billing import checkout, cli
from flaskr.service.billing.consts import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_RENEWAL_EVENT_STATUS_PENDING,
    BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    BILLING_RENEWAL_EVENT_TYPE_EXPIRE,
    BILLING_RENEWAL_EVENT_TYPE_RENEWAL,
    BILLING_SUBSCRIPTION_STATUS_CANCELED,
    BILLING_TRIAL_PRODUCT_BID,
)
from flaskr.service.billing.manual_plan_grants import void_manual_plan_preorders
from flaskr.service.billing.models import (
    BillingOrder,
    BillingProduct,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
)
from flaskr.service.billing.queries import extract_order_metadata_datetime
from flaskr.service.billing.renewal import claim_billing_renewal_event
from flaskr.service.billing.subscriptions import sync_subscription_lifecycle_events
from flaskr.service.common.models import AppError, raise_error
from flaskr.service.user.repository import load_user_aggregate
from flaskr.util.datetime import now_utc

from tests.common.fixtures.bill_products import build_bill_products
from tests.common.fixtures.model_factories import make_billing_order
from tests.service.billing import test_billing_cli as cli_fixtures
from tests.service.billing.billing_write_routes_test_helpers import (
    add_trial_subscription_state,
)
from tests.service.billing.module_patches import patch_subscription_clock
from tests.service.billing.test_billing_cli import (
    _seed_billing_cli_course_auth,
    _seed_billing_cli_user,
)

if TYPE_CHECKING:
    from flask import Flask


# Share the isolated SQLite fixture without changing the common test configuration.
billing_cli_db_app = cli_fixtures.billing_cli_db_app


def _product_args() -> list[str]:
    return [
        "console",
        "billing",
        "upsert-product",
        "--product-bid",
        "product-test",
        "--product-code",
        "product-code",
        "--product-type",
        "plan",
        "--billing-mode",
        "recurring",
        "--billing-interval",
        "month",
        "--display-name-i18n-key",
        "module.billing.test.title",
        "--description-i18n-key",
        "module.billing.test.description",
        "--price-amount",
        "1000",
        "--credit-amount",
        "5",
        "--allocation-interval",
        "per_cycle",
    ]


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ("rebuild-wallets", "Pass --creator-bid, --wallet-bid, or --all"),
        ("audit-credit-state", "Pass --creator-bid or --all"),
        ("reconcile-order", "Pass --bill-order-bid or --provider-reference-id"),
        ("run-renewal-event", "Pass a renewal event, subscription, or creator target"),
        (
            "retry-renewal",
            "Pass a renewal event, subscription, creator, or bill order target",
        ),
        ("requeue-subscription-purchase-sms", "Pass --bill-order-bid"),
    ],
)
def test_maintenance_commands_reject_unscoped_mutations(
    command: str, message: str, billing_cli_db_app: Flask
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=["console", "billing", command]
    )
    assert result.exit_code == 1
    assert message in result.output
    assert BillingOrder.query.count() == 0
    assert CreditLedgerEntry.query.count() == 0


@pytest.mark.parametrize(
    "field",
    ["product-bid", "product-code", "display-name-i18n-key", "description-i18n-key"],
)
def test_product_command_rejects_whitespace_required_values(
    field: str, billing_cli_db_app: Flask
) -> None:
    args = _product_args()
    args[args.index(f"--{field}") + 1] = " "
    result = billing_cli_db_app.test_cli_runner().invoke(args=args)
    assert result.exit_code == 1
    assert f"--{field} is required" in result.output
    assert BillingProduct.query.count() == 0


@pytest.mark.parametrize("option", ["metadata-json", "entitlement-json"])
@pytest.mark.parametrize(
    ("value", "valid", "message"),
    [
        ("not-json", False, "must be valid JSON"),
        ("[]", False, "must decode to a JSON object"),
        ("null", True, ""),
        ('{"enabled":true}', True, ""),
    ],
)
def test_product_command_validates_optional_json_before_persisting(
    option: str, value: str, valid: bool, message: str, billing_cli_db_app: Flask
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[*_product_args(), f"--{option}", value]
    )
    assert result.exit_code == (0 if valid else 1), result.output
    if valid:
        product = BillingProduct.query.one()
        stored = (
            product.metadata_json
            if option == "metadata-json"
            else product.entitlement_payload
        )
        assert stored == json.loads(value)
    else:
        assert message in result.output
        assert BillingProduct.query.count() == 0


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ([], "Pass exactly one"),
        (["--identify", "one", "--user-bid", "two"], "Pass exactly one"),
        (["--user-bid", "absent"], "No user found for target"),
        (["--user-bid", "test", "--request-id", "x" * 101], "--request-id must be 100"),
        (["--user-bid", "test", "--name", "x" * 129], "--name must be 128"),
        (["--user-bid", "test", "--note", "x" * 256], "--note must be 255"),
    ],
)
def test_manual_credit_command_rejects_ambiguous_missing_and_oversized_inputs(
    extra: list[str], message: str, billing_cli_db_app: Flask
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "grant-credits",
            "--amount",
            "5",
            "--validity-value",
            "1",
            "--validity-unit",
            "day",
            *extra,
        ]
    )
    assert result.exit_code == 1
    assert message in result.output
    assert CreditLedgerEntry.query.count() == 0
    assert CreditWalletBucket.query.count() == 0


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--identify", " "], "--identify is required"),
        (["--identify", "teacher", "--note", "x" * 256], "--note must be 255"),
        (["--identify", "teacher"], "Pass exactly one"),
        (
            ["--identify", "teacher", "--product-bid", "one", "--product-code", "two"],
            "Pass exactly one",
        ),
        (
            ["--identify", "absent", "--product-bid", "one"],
            "No user found for identify",
        ),
    ],
)
def test_manual_plan_command_rejects_invalid_identity_and_product_selection(
    extra: list[str], message: str, billing_cli_db_app: Flask
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=["console", "billing", "grant-plan", *extra]
    )
    assert result.exit_code == 1
    assert message in result.output
    assert BillingSubscription.query.count() == 0
    assert BillingOrder.query.count() == 0


@pytest.mark.parametrize(
    ("effective_to", "message"),
    [
        ("invalid", "--effective-to must be a valid"),
        ("2000-01-01", "--effective-to must be later than now"),
    ],
)
def test_manual_plan_invalid_period_rolls_back_new_creator_role(
    effective_to: str, message: str, billing_cli_db_app: Flask
) -> None:
    _seed_billing_cli_user(
        billing_cli_db_app,
        user_bid="teacher-test",
        identify="teacher@example.test",
        email="teacher@example.test",
    )
    db.session.add_all(build_bill_products(product_bids=["bill-product-plan-monthly"]))
    db.session.commit()
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "teacher@example.test",
            "--product-bid",
            "bill-product-plan-monthly",
            "--effective-to",
            effective_to,
        ]
    )
    assert result.exit_code == 1
    assert message.lower() in result.output.lower()
    db.session.expire_all()
    assert load_user_aggregate("teacher-test").is_creator is False
    assert BillingOrder.query.count() == 0
    assert BillingSubscription.query.count() == 0


@pytest.mark.parametrize("failure", ["grant-rejected", "event-failure"])
def test_manual_plan_command_rolls_back_grant_and_role_and_does_not_send_sms(
    failure: str, billing_cli_db_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_billing_cli_user(
        billing_cli_db_app,
        user_bid="teacher-test",
        identify="teacher@example.test",
        email="teacher@example.test",
    )
    db.session.add_all(build_bill_products(product_bids=["bill-product-plan-monthly"]))
    db.session.commit()
    sender = Mock()
    monkeypatch.setattr(cli, "enqueue_subscription_purchase_sms", sender)
    if failure == "grant-rejected":
        original_grant = cli.grant_paid_order_credits

        def reject_after_grant(*args: object, **kwargs: object) -> bool:
            assert original_grant(*args, **kwargs)
            db.session.flush()
            assert CreditLedgerEntry.query.count() == 1
            return False

        monkeypatch.setattr(cli, "grant_paid_order_credits", reject_after_grant)
    else:
        monkeypatch.setattr(
            cli,
            "_enforce_manual_subscription_expire_event",
            Mock(side_effect=RuntimeError("event write failed")),
        )
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "teacher@example.test",
            "--product-bid",
            "bill-product-plan-monthly",
        ]
    )
    assert result.exit_code == 1
    if failure == "grant-rejected":
        assert "did not create a new credit grant" in result.output
    else:
        assert str(result.exception) == "event write failed"
    db.session.expire_all()
    assert load_user_aggregate("teacher-test").is_creator is False
    assert BillingOrder.query.count() == 0
    assert BillingSubscription.query.count() == 0
    assert CreditWalletBucket.query.count() == 0
    assert CreditLedgerEntry.query.count() == 0
    sender.assert_not_called()


@pytest.mark.parametrize("command", ["activate", "validate", "retire", "inspect"])
def test_provider_price_command_reports_missing_mapping_as_operator_error(
    command: str, billing_cli_db_app: Flask
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "provider-price",
            command,
            "--provider-price-bid",
            "absent",
        ]
    )
    assert result.exit_code == 1
    assert "Error:" in result.output
    assert "code" in result.output
    assert "mapping_not_found" in result.output


def test_provider_price_bind_missing_product_leaves_no_mapping(
    billing_cli_db_app: Flask,
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "provider-price",
            "bind",
            "--product-bid",
            "absent",
            "--provider-account-id",
            "acct_test",
            "--provider-product-id",
            "prod_test",
            "--provider-price-id",
            "price_test",
        ]
    )
    assert result.exit_code == 1
    assert "product_not_found" in result.output


def test_rebuild_all_empty_aggregates_reports_noop_without_writes(
    billing_cli_db_app: Flask,
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=["console", "billing", "rebuild-daily-aggregates", "--all"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {
        "status": "noop",
        "creator_bid": None,
        "shifu_bid": None,
        "date_from": None,
        "date_to": None,
        "day_count": 0,
    }


def test_run_renewal_command_reports_missing_target_without_creating_order(
    billing_cli_db_app: Flask,
) -> None:
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=["console", "billing", "run-renewal-event", "--creator-bid", "absent"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["status"] == "event_not_found"
    assert BillingOrder.query.count() == 0


@pytest.mark.parametrize(
    ("auth_type", "eligible"),
    [
        ("", False),
        ("null", False),
        ('"edit"', True),
        ('" "', False),
        ('{"edit":true}', False),
        ("read,publish", True),
    ],
)
def test_authoring_backfill_parses_legacy_auth_and_keeps_dry_run_read_only(
    auth_type: str, eligible: bool, billing_cli_db_app: Flask
) -> None:
    _seed_billing_cli_user(
        billing_cli_db_app, user_bid="teacher-test", identify="teacher-test"
    )
    _seed_billing_cli_course_auth(
        auth_bid="auth-test",
        user_bid="teacher-test",
        course_bid="course-test",
        auth_types=[],
    )
    from flaskr.service.shifu.models import AiCourseAuth

    AiCourseAuth.query.one().auth_type = auth_type
    db.session.commit()
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "backfill-authoring-permission-creators",
            "--course-bid",
            "course-test",
            "--user-bid",
            "teacher-test",
            "--dry-run",
        ]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["records"][0]["role_status"] == (
        "would_grant" if eligible else "skipped"
    )
    assert load_user_aggregate("teacher-test").is_creator is False
    assert BillingSubscription.query.count() == 0


def test_authoring_backfill_ignores_missing_users_and_limits_selected_auth_rows(
    billing_cli_db_app: Flask,
) -> None:
    _seed_billing_cli_course_auth(
        auth_bid="auth-missing",
        user_bid="missing",
        course_bid="course-test",
        auth_types=["edit"],
    )
    _seed_billing_cli_course_auth(
        auth_bid="auth-later",
        user_bid="later",
        course_bid="course-test",
        auth_types=["edit"],
    )
    db.session.commit()
    result = billing_cli_db_app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "backfill-authoring-permission-creators",
            "--all",
            "--limit",
            "1",
        ]
    )
    assert result.exit_code == 0, result.output
    records = json.loads(result.output)["records"]
    assert len(records) == 1
    assert records[0]["creator_bid"] == "missing"
    assert records[0]["role_reason"] == "user_not_found"


def _seed_running_yearly_plan(
    app: Flask, *, cancel_at_period_end: int = 0
) -> tuple[BillingSubscription, list[object]]:
    _seed_billing_cli_user(
        app,
        user_bid="teacher-test",
        identify="teacher@example.test",
        email="teacher@example.test",
        is_creator=True,
    )
    products = build_bill_products(
        product_bids=["bill-product-plan-monthly", "bill-product-plan-yearly"]
    )
    products[0].sort_order = 1
    products[1].sort_order = 2
    period_start = now_utc().replace(microsecond=0) - timedelta(days=100)
    subscription = BillingSubscription(
        subscription_bid="sub-active",
        creator_bid="teacher-test",
        product_bid=products[1].product_bid,
        billing_provider="manual",
        status=7202,
        cancel_at_period_end=cancel_at_period_end,
        current_period_start_at=period_start,
        current_period_end_at=period_start + timedelta(days=365),
    )
    db.session.add_all([*products, subscription])
    db.session.commit()
    return subscription, products


def _grant_plan(app: Flask, product_code: str, *extra: str) -> object:
    return app.test_cli_runner().invoke(
        args=[
            "console",
            "billing",
            "grant-plan",
            "--identify",
            "teacher@example.test",
            "--product-code",
            product_code,
            *extra,
        ]
    )


@pytest.mark.parametrize("suffix", ["monthly", "monthly-pro"])
@pytest.mark.parametrize(
    ("trial_days", "deferred", "claimed"),
    [(30, False, False), (30, False, True), (30, True, False), (15, False, False)],
    ids=["keep-expiry", "worker-claimed", "after-current", "extend-trial"],
)
def test_grant_plan_preserves_one_trial_expiry(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
    trial_days: int,
    deferred: bool,
    claimed: bool,
) -> None:
    app = billing_cli_db_app
    now = datetime(2027, 2, 2, 6)
    trial_start = now - timedelta(hours=1)
    trial_end = trial_start + timedelta(days=trial_days)
    # The grant counts today as day one and ends on day 30 in Shanghai.
    month_end = datetime(2027, 3, 3, 15, 59, 59)
    expected_end = trial_end if deferred else max(trial_end, month_end)
    patch_subscription_clock(monkeypatch, lambda: now)
    monkeypatch.setattr(cli, "now_utc", lambda: now)
    monkeypatch.setattr(checkout, "now_utc", lambda: now)
    monkeypatch.setattr(
        cli, "stage_subscription_purchase_sms_for_paid_order", Mock(return_value=False)
    )
    _seed_billing_cli_user(
        app,
        user_bid="teacher-test",
        identify="teacher@example.test",
        email="teacher@example.test",
        is_creator=True,
    )
    target_bid = f"bill-product-plan-{suffix}"
    db.session.add_all(
        build_bill_products(product_bids=[BILLING_TRIAL_PRODUCT_BID, target_bid])
    )
    db.session.commit()
    add_trial_subscription_state(
        app,
        creator_bid="teacher-test",
        current_period_start_at=trial_start,
        current_period_end_at=trial_end,
    )
    sync_subscription_lifecycle_events(app, BillingSubscription.query.one())
    db.session.commit()
    original = BillingRenewalEvent.query.one()
    assert original.event_type == BILLING_RENEWAL_EVENT_TYPE_EXPIRE
    assert original.scheduled_at == trial_end
    original_bid = original.renewal_event_bid
    if claimed:
        claim_billing_renewal_event(app, renewal_event_bid=original_bid)
    target = BillingProduct.query.filter_by(product_bid=target_bid).one()
    initial = CreditWallet.query.one().available_credits
    extra = ("--after-current",) if deferred else ()

    result = _grant_plan(app, target.product_code, *extra)

    assert result.exit_code == 0, (result.output, result.exception)
    db.session.expire_all()
    subscription = BillingSubscription.query.one()
    assert subscription.product_bid == (
        BILLING_TRIAL_PRODUCT_BID if deferred else target_bid
    )
    assert subscription.current_period_end_at == expected_end
    live_events = BillingRenewalEvent.query.filter(
        BillingRenewalEvent.status.in_(
            (
                BILLING_RENEWAL_EVENT_STATUS_PENDING,
                BILLING_RENEWAL_EVENT_STATUS_PROCESSING,
            )
        )
    ).all()
    # A queued gift keeps the trial expiry and adds one switch at that
    # boundary. An immediate gift only has the expiry of the new plan.
    expected_events = [BILLING_RENEWAL_EVENT_TYPE_EXPIRE]
    if deferred:
        expected_events.append(BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE)
    assert sorted(event.event_type for event in live_events) == sorted(expected_events)
    assert all(event.scheduled_at == expected_end for event in live_events)
    expiry = next(
        event
        for event in live_events
        if event.event_type == BILLING_RENEWAL_EVENT_TYPE_EXPIRE
    )
    assert expiry.scheduled_at == expected_end
    if expected_end == trial_end:
        assert expiry.renewal_event_bid == original_bid
    if claimed:
        assert expiry.status == BILLING_RENEWAL_EVENT_STATUS_PROCESSING
        assert expiry.attempt_count == 1
    else:
        assert expiry.status == BILLING_RENEWAL_EVENT_STATUS_PENDING
        assert expiry.processed_at is None
        assert expiry.payload_json.get("manual_grant", False) is (not deferred)
        assert expiry.payload_json["product_bid"] == subscription.product_bid
    assert BillingOrder.query.count() == 2
    wallet = CreditWallet.query.one()
    assert wallet.available_credits == initial + (
        0 if deferred else target.credit_amount
    )
    assert wallet.reserved_credits == (target.credit_amount if deferred else 0)


def test_grant_plan_starts_a_lower_tier_now_without_shortening_the_period(
    billing_cli_db_app: Flask,
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    period_end = subscription.current_period_end_at

    result = _grant_plan(billing_cli_db_app, products[0].product_code)

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "granted"
    assert payload["effective_mode"] == "immediate"
    db.session.expire_all()
    order = BillingOrder.query.one()
    assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
    assert subscription.product_bid == products[0].product_bid
    # A month is shorter than what is left of the year, which is kept.
    assert subscription.current_period_end_at == period_end


@pytest.mark.parametrize("target", ["lower-tier", "same-plan"])
def test_grant_plan_after_current_waits_behind_the_running_plan(
    billing_cli_db_app: Flask, target: str
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    period_end = subscription.current_period_end_at
    product = products[0 if target == "lower-tier" else 1]

    result = _grant_plan(billing_cli_db_app, product.product_code, "--after-current")

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    # The same plan is handed out again here; only an immediate repeat is a no-op.
    assert payload["status"] == "granted"
    assert payload["effective_mode"] == "after_current"
    db.session.expire_all()
    order = BillingOrder.query.one()
    assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
    assert order.product_bid == product.product_bid
    assert order.metadata_json["manual_grant_source"] == "cli"
    assert (
        extract_order_metadata_datetime(order.metadata_json, "renewal_cycle_start_at")
        == period_end
    )
    assert (
        extract_order_metadata_datetime(order.metadata_json, "renewal_cycle_end_at")
        > period_end
    )
    # The running plan is untouched and names the waiting one as its next.
    assert subscription.product_bid == products[1].product_bid
    assert subscription.current_period_end_at == period_end
    assert subscription.next_product_bid == product.product_bid
    grant = CreditLedgerEntry.query.filter_by(
        idempotency_key=f"grant:{order.bill_order_bid}"
    ).one()
    assert grant.metadata_json["bucket_credit_state"] == "reserved"
    assert grant.consumable_from == period_end


def test_grant_after_current_preserves_the_running_renewal_and_plan_switch(
    billing_cli_db_app: Flask,
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    subscription.billing_provider = "alipay"
    products[1].auto_renew_enabled = 1
    boundary = subscription.current_period_end_at
    sync_subscription_lifecycle_events(billing_cli_db_app, subscription)
    db.session.commit()
    reminder = BillingRenewalEvent.query.filter_by(
        event_type=BILLING_RENEWAL_EVENT_TYPE_RENEWAL
    ).one()
    reminder_bid = reminder.renewal_event_bid

    result = _grant_plan(
        billing_cli_db_app, products[0].product_code, "--after-current"
    )
    assert result.exit_code == 0, result.output
    db.session.expire_all()
    events = {
        event.event_type: event
        for event in BillingRenewalEvent.query.filter_by(
            subscription_bid=subscription.subscription_bid,
            status=BILLING_RENEWAL_EVENT_STATUS_PENDING,
        )
    }
    assert BILLING_RENEWAL_EVENT_TYPE_RENEWAL in events
    assert events[BILLING_RENEWAL_EVENT_TYPE_RENEWAL].renewal_event_bid == reminder_bid
    assert (
        events[BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE].scheduled_at == boundary
    )
    expiry = events[BILLING_RENEWAL_EVENT_TYPE_EXPIRE]
    assert expiry.scheduled_at == boundary
    assert not expiry.payload_json.get("manual_grant")


def test_a_waiting_plan_granted_from_the_command_line_is_voided_at_cancellation(
    billing_cli_db_app: Flask,
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    result = _grant_plan(
        billing_cli_db_app, products[0].product_code, "--after-current"
    )
    assert result.exit_code == 0, result.output
    db.session.expire_all()
    order = BillingOrder.query.one()
    wallet = CreditWallet.query.filter_by(creator_bid="teacher-test").one()
    assert wallet.reserved_credits > 0

    void_manual_plan_preorders(
        billing_cli_db_app, creator_bid="teacher-test", cancellation_bid="cancel-1"
    )
    db.session.commit()

    # A free plan from the platform does not outlive the account, whichever
    # tool handed it out: no order waits and no credits stay reserved.
    db.session.expire_all()
    assert order.status == BILLING_ORDER_STATUS_CANCELED
    assert order.metadata_json["cancellation_bid"] == "cancel-1"
    assert wallet.reserved_credits == 0
    assert subscription.next_product_bid == ""


@pytest.mark.parametrize("extra", [(), ("--after-current",)])
def test_grant_plan_is_refused_while_a_plan_waits_on_a_subscription_that_ended(
    billing_cli_db_app: Flask, extra: tuple[str, ...]
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    waiting = _grant_plan(
        billing_cli_db_app, products[0].product_code, "--after-current"
    )
    assert waiting.exit_code == 0, waiting.output
    # The subscription ended while the plan still waited behind it.
    subscription.status = BILLING_SUBSCRIPTION_STATUS_CANCELED
    db.session.add(subscription)
    db.session.commit()
    reserved = CreditWallet.query.filter_by(creator_bid="teacher-test").one()
    assert reserved.reserved_credits > 0
    reserved_credits = reserved.reserved_credits

    result = _grant_plan(billing_cli_db_app, products[0].product_code, *extra)

    # A second subscription would strand the plan that waits, so the operator
    # is sent to look at it first, as in the operator dialog.
    assert result.exit_code == 1
    # The message is the translated text once another test has loaded the
    # translations, and the bare key before that.
    with pytest.raises(AppError) as refusal:
        raise_error("server.billing.manualPlanGrantRenewalConflict")
    assert str(refusal.value.message) in result.output
    db.session.expire_all()
    assert BillingSubscription.query.count() == 1
    assert BillingOrder.query.count() == 1
    assert (
        CreditWallet.query.filter_by(creator_bid="teacher-test").one().reserved_credits
        == reserved_credits
    )


def test_grant_plan_refuses_an_explicit_end_before_the_running_period_ends(
    billing_cli_db_app: Flask,
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    period_end = subscription.current_period_end_at
    # The running period has about 265 days left.
    requested_end = (now_utc() + timedelta(days=30)).replace(microsecond=0)

    result = _grant_plan(
        billing_cli_db_app,
        products[0].product_code,
        "--effective-to",
        requested_end.isoformat(),
    )

    # The period is never cut short, and the command does not grant another
    # period than the one it was asked for.
    assert result.exit_code == 1
    assert "--effective-to cannot be earlier than the end of the running" in (
        result.output
    )
    db.session.expire_all()
    assert subscription.product_bid == products[1].product_bid
    assert subscription.current_period_end_at == period_end
    assert BillingOrder.query.count() == 0
    assert CreditLedgerEntry.query.count() == 0


def test_grant_plan_honours_an_explicit_end_after_the_running_period(
    billing_cli_db_app: Flask,
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    requested_end = (now_utc() + timedelta(days=400)).replace(microsecond=0)

    result = _grant_plan(
        billing_cli_db_app,
        products[0].product_code,
        "--effective-to",
        requested_end.isoformat(),
    )

    assert result.exit_code == 0, result.output
    db.session.expire_all()
    order = BillingOrder.query.one()
    # The order and the subscription record the same end.
    assert subscription.current_period_end_at == requested_end
    assert order.metadata_json["effective_to"] == requested_end.isoformat()
    assert subscription.metadata_json["manual_grant_effective_to"] == (
        requested_end.isoformat()
    )


@pytest.mark.parametrize("extra", [(), ("--after-current",)], ids=["now", "stacked"])
def test_grant_plan_starts_its_transaction_after_it_holds_the_lock(
    billing_cli_db_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    extra: tuple[str, ...],
) -> None:
    _subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    db.session.commit()
    open_transaction_at_lock: list[bool] = []

    class _Lock:
        def acquire(self, blocking: bool = True) -> bool:
            # A transaction that is already open may read a snapshot taken
            # before a checkout committed and released this lock.
            open_transaction_at_lock.append(db.session().in_transaction())
            return blocking

        def release(self) -> None:
            return None

    monkeypatch.setattr(
        cli.cache_provider.cache, "lock", lambda *_args, **_kwargs: _Lock()
    )

    result = _grant_plan(billing_cli_db_app, products[0].product_code, *extra)

    assert result.exit_code == 0, result.output
    assert open_transaction_at_lock == [False]


@pytest.mark.parametrize(
    ("provider", "channel"), [("stripe", "checkout_session"), ("alipay", "alipay_qr")]
)
@pytest.mark.parametrize("same_plan", [False, True], ids=["different", "same"])
@pytest.mark.parametrize("extra", [(), ("--after-current",)], ids=["now", "stacked"])
def test_open_checkout_blocks_only_grants_that_would_issue_a_plan(
    billing_cli_db_app: Flask,
    extra: tuple[str, ...],
    same_plan: bool,
    provider: str,
    channel: str,
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    opened_at = now_utc()
    db.session.add(
        make_billing_order(
            bill_order_bid="bill-open-checkout",
            creator_bid="teacher-test",
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
            product_bid=products[1].product_bid,
            subscription_bid=subscription.subscription_bid,
            payment_provider=provider,
            channel=channel,
            provider_reference_id="cs_open_checkout",
            status=BILLING_ORDER_STATUS_PENDING,
            metadata_json={"checkout_type": "subscription"},
            created_at=opened_at,
            updated_at=opened_at,
        )
    )
    db.session.commit()

    product = products[1 if same_plan else 0]
    result = _grant_plan(billing_cli_db_app, product.product_code, *extra)

    if same_plan and not extra:
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["status"] == "noop_active"
    else:
        assert result.exit_code == 1
    db.session.expire_all()
    assert subscription.product_bid == products[1].product_bid
    checkout_order = BillingOrder.query.one()
    assert checkout_order.bill_order_bid == "bill-open-checkout"
    assert checkout_order.status == BILLING_ORDER_STATUS_PENDING
    assert CreditLedgerEntry.query.count() == 0


@pytest.mark.parametrize("extra", [(), ("--after-current",)], ids=["now", "stacked"])
def test_grant_plan_is_refused_while_a_paid_plan_is_due_to_start(
    billing_cli_db_app: Flask, extra: tuple[str, ...]
) -> None:
    subscription, products = _seed_running_yearly_plan(billing_cli_db_app)
    # The period has ended and the renewal worker has not started the plan
    # that waits behind it yet.
    subscription.current_period_end_at = now_utc() - timedelta(minutes=1)
    subscription.next_product_bid = products[0].product_bid
    db.session.commit()

    result = _grant_plan(billing_cli_db_app, products[0].product_code, *extra)

    # A grant now would start a second subscription beside the due plan.
    assert result.exit_code == 1
    db.session.expire_all()
    assert BillingSubscription.query.count() == 1
    assert BillingOrder.query.count() == 0


@pytest.mark.parametrize(
    ("gate", "message"),
    [
        ("explicit-end", "--effective-to cannot be combined with --after-current."),
        ("cancel-scheduled", ""),
    ],
)
def test_grant_plan_after_current_is_refused_without_writing_anything(
    billing_cli_db_app: Flask, gate: str, message: str
) -> None:
    subscription, products = _seed_running_yearly_plan(
        billing_cli_db_app,
        cancel_at_period_end=int(gate == "cancel-scheduled"),
    )
    extra = ["--after-current"]
    if gate == "explicit-end":
        extra += ["--effective-to", "2099-01-01"]

    result = _grant_plan(billing_cli_db_app, products[0].product_code, *extra)

    assert result.exit_code == 1
    assert message in result.output
    db.session.expire_all()
    assert subscription.product_bid == products[1].product_bid
    assert subscription.next_product_bid in ("", None)
    assert BillingOrder.query.count() == 0

"""Verify billing write routes preorder behavior."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from flaskr.service.billing import (
    provider_checkout,
    subscription_activation,
)
from flaskr.service.order.payment_providers.base import (
    PaymentCancellationResult,
    PaymentNotificationResult,
)

from tests.service.billing import (
    billing_write_routes_test_helpers as write_route_helpers,
)
from tests.service.billing.billing_write_routes_test_helpers import (
    BILLING_ORDER_STATUS_CANCELED,
    BILLING_ORDER_STATUS_PAID,
    BILLING_ORDER_STATUS_PENDING,
    BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
    BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
    BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
    BILLING_SUBSCRIPTION_STATUS_ACTIVE,
    BILLING_TRIAL_PRODUCT_BID,
    CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
    CREDIT_BUCKET_STATUS_ACTIVE,
    CREDIT_LEDGER_ENTRY_TYPE_GRANT,
    CREDIT_SOURCE_TYPE_SUBSCRIPTION,
    ERROR_CODE,
    BillingOrder,
    BillingProduct,
    BillingRenewalEvent,
    BillingSubscription,
    CreditLedgerEntry,
    CreditWallet,
    CreditWalletBucket,
    Decimal,
    add_trial_subscription_state,
    billing_checkout_module,
    calculate_self_managed_billing_cycle_end,
    dao,
    datetime,
    grant_paid_order_credits,
    mark_preorder_effective_applied,
    normalize_mysql_datetime,
    now_utc,
    self_managed_cycle_end_after_boundary,
    timedelta,
    to_utc_iso,
)
from tests.service.billing.module_patches import (
    patch_order_payment_provider,
    patch_subscription_clock,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask.testing import FlaskClient


def test_mark_preorder_effective_applied_preserves_terminal_preorder_states() -> None:
    absorbed_order = BillingOrder(
        bill_order_bid="bill-preorder-absorbed-state",
        metadata_json={
            "checkout_type": "subscription_preorder",
            "preorder_state": "absorbed_by_upgrade",
        },
    )
    pending_order = BillingOrder(
        bill_order_bid="bill-preorder-pending-state",
        metadata_json={
            "checkout_type": "subscription_preorder",
            "preorder_state": "pending_effective",
        },
    )

    mark_preorder_effective_applied(absorbed_order)
    mark_preorder_effective_applied(pending_order)

    assert absorbed_order.metadata_json["preorder_state"] == "absorbed_by_upgrade"
    assert "effective_applied_at" not in absorbed_order.metadata_json
    assert pending_order.metadata_json["preorder_state"] == "effective_applied"
    assert pending_order.metadata_json["effective_applied_at"]


@pytest.fixture
def billing_write_client(monkeypatch: object) -> Iterator[dict[str, object]]:
    yield from write_route_helpers.billing_write_client(monkeypatch)


def _install_unpaid_alipay_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_checkout.get_payment_provider("alipay")
    closed_references: set[str] = set()

    def sync_reference(
        *, provider_reference: str, **_kwargs: object
    ) -> PaymentNotificationResult:
        return PaymentNotificationResult(
            order_bid=provider_reference,
            status="manual_sync",
            charge_id="",
            provider_payload={
                "trade": {
                    "out_trade_no": provider_reference,
                    "trade_status": (
                        "TRADE_CLOSED"
                        if provider_reference in closed_references
                        else "WAIT_BUYER_PAY"
                    ),
                }
            },
        )

    def cancel_payment(
        *, provider_reference: str, **_kwargs: object
    ) -> PaymentCancellationResult:
        closed_references.add(provider_reference)
        return PaymentCancellationResult(
            provider_reference=provider_reference, raw_response={}, status="cancelled"
        )

    patch_order_payment_provider(
        monkeypatch,
        lambda _: SimpleNamespace(
            create_payment=provider.create_payment,
            sync_reference=sync_reference,
            cancel_payment=cancel_payment,
        ),
    )


def _add_subscription(
    subscription_bid: str,
    *,
    period_start: datetime,
    period_end: datetime,
    product_bid: str = "bill-product-plan-monthly-pro",
    billing_provider: str = "pingxx",
) -> None:
    dao.db.session.add(
        BillingSubscription(
            subscription_bid=subscription_bid,
            creator_bid="creator-1",
            product_bid=product_bid,
            status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
            billing_provider=billing_provider,
            provider_subscription_id=(
                f"provider-{subscription_bid}" if billing_provider == "stripe" else ""
            ),
            provider_customer_id=(
                f"customer-{subscription_bid}" if billing_provider == "stripe" else ""
            ),
            current_period_start_at=period_start,
            current_period_end_at=period_end,
            cancel_at_period_end=0,
            next_product_bid="",
            metadata_json={},
            created_at=period_start,
            updated_at=period_start,
        )
    )


def _add_queued_preorder(
    bill_order_bid: str,
    *,
    subscription_bid: str,
    cycle_start: datetime,
    cycle_end: datetime,
    paid_at: datetime,
    product_bid: str = "bill-product-plan-monthly",
) -> None:
    """Seed a paid plan that waits behind the running period with reserved credits."""
    dao.db.session.add(
        BillingOrder(
            bill_order_bid=bill_order_bid,
            creator_bid="creator-1",
            order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            product_bid=product_bid,
            subscription_bid=subscription_bid,
            currency="CNY",
            payable_amount=990,
            paid_amount=990,
            payment_provider="alipay",
            channel="alipay_qr",
            provider_reference_id=f"ch-{bill_order_bid}",
            status=BILLING_ORDER_STATUS_PAID,
            paid_at=paid_at,
            metadata_json={
                "checkout_type": "subscription_preorder",
                "preorder_state": "pending_effective",
                "renewal_cycle_start_at": to_utc_iso(cycle_start),
                "renewal_cycle_end_at": to_utc_iso(cycle_end),
            },
            created_at=paid_at,
            updated_at=paid_at,
        )
    )
    dao.db.session.add(
        CreditLedgerEntry(
            ledger_bid=f"ledger-{bill_order_bid}",
            creator_bid="creator-1",
            wallet_bid=f"wallet-{bill_order_bid}",
            wallet_bucket_bid=f"bucket-{bill_order_bid}",
            entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
            source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
            source_bid=bill_order_bid,
            idempotency_key=f"grant:{bill_order_bid}",
            amount=Decimal("5.0000000000"),
            balance_after=Decimal("0"),
            expires_at=cycle_end,
            consumable_from=cycle_start,
            metadata_json={
                "bill_order_bid": bill_order_bid,
                "subscription_bid": subscription_bid,
                "product_bid": product_bid,
                "payment_provider": "alipay",
                "grant_reason": "subscription_renewal",
                "bucket_credit_state": "reserved",
                "reserved_until": to_utc_iso(cycle_start),
            },
            created_at=paid_at,
            updated_at=paid_at,
        )
    )


def _checkout(
    client: FlaskClient,
    product_bid: str,
    action: str,
    payment_provider: str = "alipay",
) -> dict[str, object]:
    return client.post(
        "/api/billing/subscriptions/checkout",
        json={
            "product_bid": product_bid,
            "payment_provider": payment_provider,
            "action": action,
        },
    ).get_json(force=True)


def _pay(client: FlaskClient, bill_order_bid: str) -> None:
    sync = client.post(f"/api/billing/orders/{bill_order_bid}/sync").get_json(
        force=True
    )
    assert sync["code"] == 0
    assert sync["data"]["status"] == "paid"


class TestBillingWriteRoutesPreorder:
    """Verify billing write routes preorder behavior."""

    def test_subscription_checkout_allows_cycle_end_preorder_while_active(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            dao.db.session.add(
                BillingSubscription(
                    subscription_bid="sub-preorder-active",
                    creator_bid="creator-1",
                    product_bid="bill-product-plan-monthly-pro",
                    status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                    billing_provider="pingxx",
                    provider_subscription_id="",
                    provider_customer_id="",
                    current_period_start_at=now - timedelta(days=5),
                    current_period_end_at=current_period_end,
                    cancel_at_period_end=0,
                    next_product_bid="",
                    metadata_json={},
                    created_at=now - timedelta(days=5),
                    updated_at=now - timedelta(days=5),
                )
            )
            dao.db.session.commit()

        response = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-monthly",
                "payment_provider": "alipay",
                "action": "preorder",
            },
        )
        payload = response.get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["checkout_type"] == "subscription_preorder"
        assert payload["data"]["effective_mode"] == "cycle_end"
        assert payload["data"]["current_product_bid"] == "bill-product-plan-monthly-pro"
        assert payload["data"]["target_product_bid"] == "bill-product-plan-monthly"
        assert payload["data"]["payable_amount"] == 990

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-active",
            ).one()
            order = BillingOrder.query.filter_by(
                bill_order_bid=payload["data"]["bill_order_bid"],
            ).one()

            assert subscription.next_product_bid == ""
            assert subscription.current_period_end_at == current_period_end
            assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
            assert order.status == BILLING_ORDER_STATUS_PENDING
            assert order.metadata_json["checkout_type"] == "subscription_preorder"
            assert order.metadata_json["preorder_state"] == "pending_effective"
            assert order.metadata_json["renewal_cycle_start_at"] == to_utc_iso(
                current_period_end
            )

    @pytest.mark.parametrize(
        ("subscription_provider", "payment_provider"),
        [
            ("stripe", "alipay"),
            ("alipay", "stripe"),
        ],
    )
    def test_subscription_checkout_rejects_preorder_when_stripe_runs_or_pays_it(
        self,
        billing_write_client: object,
        subscription_provider: str,
        payment_provider: str,
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()

        with app.app_context():
            _add_subscription(
                "sub-preorder-provider-guard",
                billing_provider=subscription_provider,
                period_start=now - timedelta(days=5),
                period_end=now + timedelta(days=25),
            )
            dao.db.session.commit()

        payload = _checkout(
            client, "bill-product-plan-monthly", "preorder", payment_provider
        )

        assert (
            payload["code"]
            == ERROR_CODE["server.billing.subscriptionPreorderProviderUnsupported"]
        )
        with app.app_context():
            assert (
                BillingOrder.query.filter_by(
                    subscription_bid="sub-preorder-provider-guard"
                ).count()
                == 0
            )

    @pytest.mark.parametrize("payment_provider", ["alipay", "wechatpay"])
    def test_subscription_checkout_stacks_paid_plan_on_platform_granted_subscription(
        self, billing_write_client: object, payment_provider: str
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            _add_subscription(
                "sub-preorder-platform-granted",
                billing_provider="manual",
                period_start=current_period_start,
                period_end=current_period_end,
            )
            dao.db.session.commit()

        payload = _checkout(
            client, "bill-product-plan-monthly", "preorder", payment_provider
        )

        assert payload["code"] == 0
        assert payload["data"]["checkout_type"] == "subscription_preorder"
        assert payload["data"]["effective_mode"] == "cycle_end"
        assert payload["data"]["payable_amount"] == 990
        bill_order_bid = payload["data"]["bill_order_bid"]
        _pay(client, bill_order_bid)

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-platform-granted",
            ).one()
            order = BillingOrder.query.filter_by(bill_order_bid=bill_order_bid).one()
            product = BillingProduct.query.filter_by(
                product_bid=order.product_bid
            ).one()
            grant_ledger = CreditLedgerEntry.query.filter_by(
                creator_bid="creator-1",
                idempotency_key=f"grant:{bill_order_bid}",
            ).one()
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            expected_cycle_end = self_managed_cycle_end_after_boundary(
                product,
                current_period_end,
            )

            assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
            assert order.payment_provider == payment_provider
            assert order.status == BILLING_ORDER_STATUS_PAID
            assert order.metadata_json["preorder_state"] == "pending_effective"
            assert order.metadata_json["renewal_cycle_start_at"] == to_utc_iso(
                current_period_end
            )
            assert order.metadata_json["renewal_cycle_end_at"] == to_utc_iso(
                expected_cycle_end
            )
            # The granted plan keeps running; the paid plan waits behind it.
            assert subscription.product_bid == "bill-product-plan-monthly-pro"
            assert subscription.current_period_start_at == current_period_start
            assert subscription.current_period_end_at == current_period_end
            assert subscription.next_product_bid == "bill-product-plan-monthly"
            assert subscription.metadata_json["preorder_order_bid"] == bill_order_bid
            assert grant_ledger.metadata_json["bucket_credit_state"] == "reserved"
            assert grant_ledger.consumable_from == current_period_end
            assert grant_ledger.expires_at == expected_cycle_end
            assert wallet.reserved_credits == Decimal("5.0000000000")

    def test_subscription_checkout_stacks_paid_plan_behind_trial(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        trial_start = now - timedelta(days=1)
        trial_end = now + timedelta(days=14)
        add_trial_subscription_state(
            app,
            subscription_bid="sub-preorder-behind-trial",
            current_period_start_at=trial_start,
            current_period_end_at=trial_end,
        )

        payload = _checkout(client, "bill-product-plan-monthly", "preorder")

        assert payload["code"] == 0
        assert payload["data"]["checkout_type"] == "subscription_preorder"
        assert payload["data"]["current_product_bid"] == BILLING_TRIAL_PRODUCT_BID
        assert payload["data"]["target_product_bid"] == "bill-product-plan-monthly"
        assert payload["data"]["payable_amount"] == 990
        bill_order_bid = payload["data"]["bill_order_bid"]
        _pay(client, bill_order_bid)

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-behind-trial",
            ).one()
            order = BillingOrder.query.filter_by(bill_order_bid=bill_order_bid).one()
            product = BillingProduct.query.filter_by(
                product_bid=order.product_bid
            ).one()
            grant_ledger = CreditLedgerEntry.query.filter_by(
                creator_bid="creator-1",
                idempotency_key=f"grant:{bill_order_bid}",
            ).one()
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()

            assert order.status == BILLING_ORDER_STATUS_PAID
            assert order.metadata_json["preorder_state"] == "pending_effective"
            assert order.metadata_json["renewal_cycle_start_at"] == to_utc_iso(
                trial_end
            )
            # The trial runs to its end with its credits; the paid plan follows.
            assert subscription.product_bid == BILLING_TRIAL_PRODUCT_BID
            assert subscription.current_period_end_at == trial_end
            assert subscription.next_product_bid == "bill-product-plan-monthly"
            assert subscription.metadata_json["preorder_order_bid"] == bill_order_bid
            assert grant_ledger.metadata_json["bucket_credit_state"] == "reserved"
            assert grant_ledger.consumable_from == trial_end
            assert grant_ledger.expires_at == self_managed_cycle_end_after_boundary(
                product,
                trial_end,
            )
            assert wallet.available_credits == Decimal("100.0000000000")
            assert wallet.reserved_credits == Decimal("5.0000000000")

    def test_subscription_checkout_stacks_each_preorder_behind_the_last_paid_one(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            _add_subscription(
                "sub-preorder-queue",
                period_start=current_period_start,
                period_end=current_period_end,
            )
            dao.db.session.commit()

        # A lower tier, a higher tier, then the first plan once more: each one
        # is accepted and starts where the plan before it ends.
        stacked: list[tuple[str, str, datetime, datetime]] = []
        expected_cycle_start = current_period_end
        for product_bid, price_amount in (
            ("bill-product-plan-monthly", 990),
            ("bill-product-plan-yearly-lite", 800000),
            ("bill-product-plan-monthly", 990),
        ):
            payload = _checkout(client, product_bid, "preorder")

            assert payload["code"] == 0
            assert payload["data"]["checkout_type"] == "subscription_preorder"
            assert payload["data"]["payable_amount"] == price_amount
            bill_order_bid = payload["data"]["bill_order_bid"]
            with app.app_context():
                product = BillingProduct.query.filter_by(product_bid=product_bid).one()
                order = BillingOrder.query.filter_by(
                    bill_order_bid=bill_order_bid
                ).one()
                expected_cycle_end = self_managed_cycle_end_after_boundary(
                    product,
                    expected_cycle_start,
                )
                assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL
                assert order.metadata_json["renewal_cycle_start_at"] == to_utc_iso(
                    expected_cycle_start
                )
                assert order.metadata_json["renewal_cycle_end_at"] == to_utc_iso(
                    expected_cycle_end
                )
            _pay(client, bill_order_bid)
            stacked.append(
                (bill_order_bid, product_bid, expected_cycle_start, expected_cycle_end)
            )
            expected_cycle_start = expected_cycle_end

        assert len({bill_order_bid for bill_order_bid, *_ in stacked}) == 3

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-queue",
            ).one()
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()

            # The running plan is untouched and names the head of the queue.
            assert subscription.product_bid == "bill-product-plan-monthly-pro"
            assert subscription.current_period_start_at == current_period_start
            assert subscription.current_period_end_at == current_period_end
            assert subscription.next_product_bid == stacked[0][1]
            assert subscription.metadata_json["preorder_order_bid"] == stacked[0][0]
            for bill_order_bid, product_bid, cycle_start, cycle_end in stacked:
                order = BillingOrder.query.filter_by(
                    bill_order_bid=bill_order_bid
                ).one()
                grant_ledger = CreditLedgerEntry.query.filter_by(
                    creator_bid="creator-1",
                    idempotency_key=f"grant:{bill_order_bid}",
                ).one()

                assert order.product_bid == product_bid
                assert order.status == BILLING_ORDER_STATUS_PAID
                assert order.metadata_json["preorder_state"] == "pending_effective"
                assert order.metadata_json["renewal_cycle_start_at"] == to_utc_iso(
                    cycle_start
                )
                assert order.metadata_json["renewal_cycle_end_at"] == to_utc_iso(
                    cycle_end
                )
                assert grant_ledger.metadata_json["bucket_credit_state"] == "reserved"
                assert grant_ledger.consumable_from == cycle_start
                assert grant_ledger.expires_at == cycle_end
            assert wallet.available_credits == Decimal("0")
            assert wallet.reserved_credits == Decimal("5010.0000000000")

    def test_subscription_checkout_ignores_unpaid_preorder_attempt(
        self, billing_write_client: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_unpaid_alipay_provider(monkeypatch)
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            dao.db.session.add(
                BillingSubscription(
                    subscription_bid="sub-preorder-unpaid-attempt",
                    creator_bid="creator-1",
                    product_bid="bill-product-plan-monthly-pro",
                    status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                    billing_provider="pingxx",
                    provider_subscription_id="",
                    provider_customer_id="",
                    current_period_start_at=now - timedelta(days=5),
                    current_period_end_at=current_period_end,
                    cancel_at_period_end=0,
                    next_product_bid="",
                    metadata_json={},
                    created_at=now - timedelta(days=5),
                    updated_at=now - timedelta(days=5),
                )
            )
            dao.db.session.add(
                BillingOrder(
                    bill_order_bid="bill-preorder-unpaid-attempt",
                    creator_bid="creator-1",
                    order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                    product_bid="bill-product-plan-monthly",
                    subscription_bid="sub-preorder-unpaid-attempt",
                    currency="CNY",
                    payable_amount=990,
                    paid_amount=0,
                    payment_provider="alipay",
                    channel="alipay_qr",
                    provider_reference_id="ch_preorder_unpaid_attempt",
                    status=BILLING_ORDER_STATUS_PENDING,
                    metadata_json={
                        "checkout_type": "subscription_preorder",
                        "preorder_state": "pending_effective",
                        "renewal_cycle_start_at": to_utc_iso(current_period_end),
                    },
                    created_at=now - timedelta(minutes=5),
                    updated_at=now - timedelta(minutes=5),
                )
            )
            dao.db.session.commit()

        payload = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-monthly",
                "payment_provider": "alipay",
                "action": "preorder",
            },
        ).get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["checkout_type"] == "subscription_preorder"
        assert payload["data"]["effective_mode"] == "cycle_end"

        with app.app_context():
            old_order = BillingOrder.query.filter_by(
                bill_order_bid="bill-preorder-unpaid-attempt",
            ).one()
            new_order = BillingOrder.query.filter_by(
                bill_order_bid=payload["data"]["bill_order_bid"],
            ).one()

            assert old_order.status == BILLING_ORDER_STATUS_CANCELED
            assert old_order.metadata_json["preorder_state"] == "pending_effective"
            assert new_order.status == BILLING_ORDER_STATUS_PENDING
            assert new_order.metadata_json["checkout_type"] == "subscription_preorder"
            assert new_order.metadata_json["preorder_state"] == "pending_effective"

    def test_subscription_checkout_stacks_behind_preorder_paid_before_subscription_lock(
        self,
        billing_write_client: object,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            _add_subscription(
                "sub-preorder-lock-race",
                period_start=current_period_start,
                period_end=current_period_end,
            )
            dao.db.session.commit()
            product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly",
            ).one()
            concurrent_cycle_end = self_managed_cycle_end_after_boundary(
                product,
                current_period_end,
            )
            expected_cycle_end = self_managed_cycle_end_after_boundary(
                product,
                concurrent_cycle_end,
            )

        load_locked = billing_checkout_module.load_subscription_for_checkout

        def load_with_concurrent_preorder(creator_bid: str) -> BillingSubscription:
            subscription = load_locked(creator_bid)
            assert subscription is not None
            _add_queued_preorder(
                "bill-preorder-lock-race",
                subscription_bid=subscription.subscription_bid,
                cycle_start=current_period_end,
                cycle_end=concurrent_cycle_end,
                paid_at=now - timedelta(minutes=1),
            )
            dao.db.session.flush()
            return subscription

        monkeypatch.setattr(
            billing_checkout_module,
            "load_subscription_for_checkout",
            load_with_concurrent_preorder,
        )

        response = _checkout(client, "bill-product-plan-monthly", "preorder")

        assert response["code"] == 0
        assert response["data"]["checkout_type"] == "subscription_preorder"

        with app.app_context():
            concurrent_order = BillingOrder.query.filter_by(
                bill_order_bid="bill-preorder-lock-race",
            ).one()
            new_order = BillingOrder.query.filter_by(
                bill_order_bid=response["data"]["bill_order_bid"],
            ).one()

            # The queue is read under the lock, so the new plan waits behind
            # the one paid a moment earlier and does not share its cycle.
            assert new_order.status == BILLING_ORDER_STATUS_PENDING
            assert new_order.metadata_json["renewal_cycle_start_at"] == to_utc_iso(
                concurrent_cycle_end
            )
            assert new_order.metadata_json["renewal_cycle_end_at"] == to_utc_iso(
                expected_cycle_end
            )
            assert concurrent_order.status == BILLING_ORDER_STATUS_PAID
            assert concurrent_order.metadata_json["preorder_state"] == (
                "pending_effective"
            )
            assert concurrent_order.metadata_json[
                "renewal_cycle_start_at"
            ] == to_utc_iso(current_period_end)

    def test_paid_preorder_sync_reserves_credits_and_sets_next_product(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            wallet = CreditWallet(
                wallet_bid="wallet-preorder-sync",
                creator_bid="creator-1",
                available_credits=Decimal("3.0000000000"),
                reserved_credits=Decimal("0"),
                lifetime_granted_credits=Decimal("100.0000000000"),
                lifetime_consumed_credits=Decimal("97.0000000000"),
                last_settled_usage_id=0,
                version=0,
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            subscription = BillingSubscription(
                subscription_bid="sub-preorder-sync",
                creator_bid="creator-1",
                product_bid="bill-product-plan-monthly-pro",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="pingxx",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=current_period_start,
                current_period_end_at=current_period_end,
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            bucket = CreditWalletBucket(
                wallet_bucket_bid="bucket-preorder-sync",
                wallet_bid=wallet.wallet_bid,
                creator_bid="creator-1",
                bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                source_bid="bill-preorder-current-cycle",
                priority=20,
                original_credits=Decimal("100.0000000000"),
                available_credits=Decimal("3.0000000000"),
                reserved_credits=Decimal("0"),
                consumed_credits=Decimal("97.0000000000"),
                expired_credits=Decimal("0"),
                effective_from=current_period_start,
                effective_to=current_period_end,
                status=CREDIT_BUCKET_STATUS_ACTIVE,
                metadata_json={
                    "bill_order_bid": "bill-preorder-current-cycle",
                    "subscription_bid": "sub-preorder-sync",
                    "product_bid": "bill-product-plan-monthly-pro",
                    "payment_provider": "alipay",
                },
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            dao.db.session.add(wallet)
            dao.db.session.add(subscription)
            dao.db.session.add(bucket)
            dao.db.session.commit()

        checkout = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-monthly",
                "payment_provider": "alipay",
                "action": "preorder",
            },
        ).get_json(force=True)
        bill_order_bid = checkout["data"]["bill_order_bid"]
        assert checkout["code"] == 0

        sync = client.post(f"/api/billing/orders/{bill_order_bid}/sync").get_json(
            force=True
        )
        assert sync["code"] == 0
        assert sync["data"]["status"] == "paid"

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-sync",
            ).one()
            order = BillingOrder.query.filter_by(bill_order_bid=bill_order_bid).one()
            product = BillingProduct.query.filter_by(
                product_bid=order.product_bid
            ).one()
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-preorder-sync",
            ).one()
            grant_ledger = CreditLedgerEntry.query.filter_by(
                creator_bid="creator-1",
                source_bid=bill_order_bid,
            ).one()
            downgrade_event = BillingRenewalEvent.query.filter_by(
                subscription_bid="sub-preorder-sync",
                event_type=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
            ).one()

            assert order.status == BILLING_ORDER_STATUS_PAID
            assert order.metadata_json["preorder_state"] == "pending_effective"
            assert subscription.product_bid == "bill-product-plan-monthly-pro"
            assert subscription.next_product_bid == "bill-product-plan-monthly"
            assert subscription.metadata_json["preorder_order_bid"] == bill_order_bid
            assert subscription.current_period_start_at == current_period_start
            assert subscription.current_period_end_at == current_period_end
            assert bucket.source_bid == bill_order_bid
            assert bucket.available_credits == Decimal("3.0000000000")
            assert bucket.reserved_credits == Decimal("5.0000000000")
            assert bucket.effective_from == current_period_start
            assert bucket.effective_to == current_period_end
            assert wallet.available_credits == Decimal("3.0000000000")
            assert wallet.reserved_credits == Decimal("5.0000000000")
            assert grant_ledger.metadata_json["bucket_credit_state"] == "reserved"
            assert grant_ledger.consumable_from == current_period_end
            assert grant_ledger.expires_at == self_managed_cycle_end_after_boundary(
                product,
                current_period_end,
            )
            assert downgrade_event.scheduled_at == normalize_mysql_datetime(
                current_period_end
            )

        replayed_sync = client.post(
            f"/api/billing/orders/{bill_order_bid}/sync"
        ).get_json(force=True)
        assert replayed_sync["code"] == 0
        assert replayed_sync["data"]["status"] == "paid"

        with app.app_context():
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-preorder-sync",
            ).one()

            assert bucket.available_credits == Decimal("3.0000000000")
            assert bucket.reserved_credits == Decimal("5.0000000000")
            assert bucket.effective_from == current_period_start
            assert bucket.effective_to == current_period_end
            assert wallet.available_credits == Decimal("3.0000000000")
            assert wallet.reserved_credits == Decimal("5.0000000000")

    def test_paid_preorder_replay_repairs_future_dated_shared_bucket(
        self,
        billing_write_client: object,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app = billing_write_client["app"]
        current_period_start = datetime(2026, 6, 24, 7, 35, 58)
        current_period_end = datetime(2026, 7, 23, 15, 59, 59)
        next_period_end = datetime(2026, 8, 22, 15, 59, 59)
        replayed_at = datetime(2026, 7, 20, 0, 0, 0)
        patch_subscription_clock(monkeypatch, lambda: replayed_at)

        with app.app_context():
            wallet = CreditWallet(
                wallet_bid="wallet-preorder-damaged-replay",
                creator_bid="creator-1",
                available_credits=Decimal("234.7800000000"),
                reserved_credits=Decimal("2050.0000000000"),
                lifetime_granted_credits=Decimal("4050.0000000000"),
                lifetime_consumed_credits=Decimal("315.2400000000"),
                last_settled_usage_id=0,
                version=0,
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            subscription = BillingSubscription(
                subscription_bid="sub-preorder-damaged-replay",
                creator_bid="creator-1",
                product_bid="bill-product-plan-monthly-pro",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="pingxx",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=current_period_start,
                current_period_end_at=current_period_end,
                cancel_at_period_end=0,
                next_product_bid="bill-product-plan-monthly",
                metadata_json={
                    "preorder_order_bid": "bill-preorder-damaged-replay",
                },
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            order = BillingOrder(
                bill_order_bid="bill-preorder-damaged-replay",
                creator_bid="creator-1",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                product_bid="bill-product-plan-monthly",
                subscription_bid=subscription.subscription_bid,
                currency="CNY",
                payable_amount=990,
                paid_amount=990,
                payment_provider="alipay",
                channel="alipay_qr",
                provider_reference_id="ch_preorder_damaged_replay",
                status=BILLING_ORDER_STATUS_PAID,
                paid_at=current_period_end - timedelta(days=5),
                metadata_json={
                    "checkout_type": "subscription_preorder",
                    "preorder_state": "pending_effective",
                    "renewal_cycle_start_at": to_utc_iso(current_period_end),
                    "renewal_cycle_end_at": to_utc_iso(next_period_end),
                },
            )
            bucket = CreditWalletBucket(
                wallet_bucket_bid="bucket-preorder-damaged-replay",
                wallet_bid=wallet.wallet_bid,
                creator_bid="creator-1",
                bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                source_bid=order.bill_order_bid,
                priority=20,
                original_credits=Decimal("4050.0000000000"),
                available_credits=Decimal("1684.7600000000"),
                reserved_credits=Decimal("2050.0000000000"),
                consumed_credits=Decimal("315.2400000000"),
                expired_credits=Decimal("0"),
                effective_from=current_period_end,
                effective_to=next_period_end,
                status=CREDIT_BUCKET_STATUS_ACTIVE,
                metadata_json={
                    "bill_order_bid": order.bill_order_bid,
                    "subscription_bid": subscription.subscription_bid,
                    "product_bid": order.product_bid,
                    "payment_provider": "alipay",
                },
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            grant_ledger = CreditLedgerEntry(
                ledger_bid="ledger-preorder-damaged-replay",
                creator_bid="creator-1",
                wallet_bid=wallet.wallet_bid,
                wallet_bucket_bid=bucket.wallet_bucket_bid,
                entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
                source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                source_bid=order.bill_order_bid,
                idempotency_key=f"grant:{order.bill_order_bid}",
                amount=Decimal("50.0000000000"),
                balance_after=Decimal("1684.7600000000"),
                expires_at=next_period_end,
                consumable_from=current_period_end,
                metadata_json={
                    "bill_order_bid": order.bill_order_bid,
                    "subscription_bid": subscription.subscription_bid,
                    "product_bid": order.product_bid,
                    "payment_provider": "alipay",
                    "grant_reason": "subscription",
                    "bucket_credit_state": "reserved",
                    "reserved_until": to_utc_iso(current_period_end),
                },
                created_at=current_period_end - timedelta(days=5),
                updated_at=current_period_end - timedelta(days=5),
            )
            dao.db.session.add(wallet)
            dao.db.session.add(subscription)
            dao.db.session.add(order)
            dao.db.session.add(bucket)
            dao.db.session.add(grant_ledger)
            dao.db.session.flush()

            granted = grant_paid_order_credits(app, order)
            dao.db.session.commit()

            bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-preorder-damaged-replay",
            ).one()
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()

            assert granted is False
            assert bucket.available_credits == Decimal("1684.7600000000")
            assert bucket.reserved_credits == Decimal("2050.0000000000")
            assert bucket.effective_from == current_period_start
            assert bucket.effective_to == current_period_end
            assert wallet.available_credits == Decimal("1684.7600000000")
            assert wallet.reserved_credits == Decimal("2050.0000000000")

    def test_paid_same_plan_preorder_sync_reserves_until_cycle_boundary(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            wallet = CreditWallet(
                wallet_bid="wallet-preorder-same-plan-sync",
                creator_bid="creator-1",
                available_credits=Decimal("105.0000000000"),
                reserved_credits=Decimal("0"),
                lifetime_granted_credits=Decimal("105.0000000000"),
                lifetime_consumed_credits=Decimal("0"),
                last_settled_usage_id=0,
                version=0,
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            subscription = BillingSubscription(
                subscription_bid="sub-preorder-same-plan-sync",
                creator_bid="creator-1",
                product_bid="bill-product-plan-monthly",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="pingxx",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=current_period_start,
                current_period_end_at=current_period_end,
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            bucket = CreditWalletBucket(
                wallet_bucket_bid="bucket-preorder-same-plan-sync",
                wallet_bid=wallet.wallet_bid,
                creator_bid="creator-1",
                bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                source_bid="bill-preorder-same-plan-current",
                priority=20,
                original_credits=Decimal("105.0000000000"),
                available_credits=Decimal("105.0000000000"),
                reserved_credits=Decimal("0"),
                consumed_credits=Decimal("0"),
                expired_credits=Decimal("0"),
                effective_from=current_period_start,
                effective_to=current_period_end,
                status=CREDIT_BUCKET_STATUS_ACTIVE,
                metadata_json={
                    "bill_order_bid": "bill-preorder-same-plan-current",
                    "subscription_bid": "sub-preorder-same-plan-sync",
                    "product_bid": "bill-product-plan-monthly",
                    "payment_provider": "alipay",
                },
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            dao.db.session.add(wallet)
            dao.db.session.add(subscription)
            dao.db.session.add(bucket)
            dao.db.session.commit()

        checkout = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-monthly",
                "payment_provider": "alipay",
                "action": "preorder",
            },
        ).get_json(force=True)
        bill_order_bid = checkout["data"]["bill_order_bid"]
        assert checkout["code"] == 0
        assert checkout["data"]["checkout_type"] == "subscription_preorder"

        sync = client.post(f"/api/billing/orders/{bill_order_bid}/sync").get_json(
            force=True
        )
        assert sync["code"] == 0
        assert sync["data"]["status"] == "paid"

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-same-plan-sync",
            ).one()
            order = BillingOrder.query.filter_by(bill_order_bid=bill_order_bid).one()
            product = BillingProduct.query.filter_by(
                product_bid=order.product_bid,
            ).one()
            wallet = CreditWallet.query.filter_by(creator_bid="creator-1").one()
            bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-preorder-same-plan-sync",
            ).one()
            grant_ledger = CreditLedgerEntry.query.filter_by(
                creator_bid="creator-1",
                source_bid=bill_order_bid,
            ).one()
            downgrade_event = BillingRenewalEvent.query.filter_by(
                subscription_bid="sub-preorder-same-plan-sync",
                event_type=BILLING_RENEWAL_EVENT_TYPE_DOWNGRADE_EFFECTIVE,
            ).first()
            expected_cycle_end = self_managed_cycle_end_after_boundary(
                product,
                current_period_end,
            )

            assert order.status == BILLING_ORDER_STATUS_PAID
            assert order.metadata_json["preorder_state"] == "pending_effective"
            assert subscription.product_bid == "bill-product-plan-monthly"
            assert subscription.next_product_bid == "bill-product-plan-monthly"
            assert subscription.metadata_json["preorder_order_bid"] == bill_order_bid
            assert subscription.current_period_start_at == current_period_start
            assert subscription.current_period_end_at == current_period_end
            assert bucket.source_bid == bill_order_bid
            assert bucket.available_credits == Decimal("105.0000000000")
            assert bucket.reserved_credits == Decimal("5.0000000000")
            assert bucket.effective_from == current_period_start
            assert bucket.effective_to == current_period_end
            assert wallet.available_credits == Decimal("105.0000000000")
            assert wallet.reserved_credits == Decimal("5.0000000000")
            assert wallet.lifetime_granted_credits == Decimal("110.0000000000")
            assert grant_ledger.metadata_json["bucket_credit_state"] == "reserved"
            assert grant_ledger.consumable_from == current_period_end
            assert grant_ledger.expires_at == expected_cycle_end
            assert downgrade_event is not None
            assert downgrade_event.scheduled_at == normalize_mysql_datetime(
                current_period_end
            )

        upgrade_checkout = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-monthly-pro",
                "payment_provider": "alipay",
                "action": "upgrade_immediate",
            },
        ).get_json(force=True)
        assert upgrade_checkout["code"] == 0
        assert upgrade_checkout["data"]["status"] == "pending"
        # A paid preorder is not offset against a later immediate upgrade.
        assert upgrade_checkout["data"]["prepaid_offset_amount"] == 0
        assert upgrade_checkout["data"]["payable_amount"] == 19900
        assert upgrade_checkout["data"]["preorder_order_bid"] is None

    def test_subscription_checkout_allows_trial_upgrade_when_plan_tier_uses_sort_order(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=1)
        current_period_end = now + timedelta(days=14)

        with app.app_context():
            for product_bid in [
                BILLING_TRIAL_PRODUCT_BID,
                "bill-product-plan-monthly",
            ]:
                product = BillingProduct.query.filter_by(
                    product_bid=product_bid,
                ).one()
                metadata = (
                    dict(product.metadata_json)
                    if isinstance(product.metadata_json, dict)
                    else {}
                )
                metadata.pop("plan_tier", None)
                product.metadata_json = metadata
            subscription = BillingSubscription(
                subscription_bid="sub-trial-upgrade-sort-order",
                creator_bid="creator-1",
                product_bid=BILLING_TRIAL_PRODUCT_BID,
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="manual",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=current_period_start,
                current_period_end_at=current_period_end,
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            dao.db.session.add(subscription)
            dao.db.session.commit()

        response = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-monthly",
                "payment_provider": "alipay",
                "action": "upgrade_immediate",
            },
        ).get_json(force=True)

        assert response["code"] == 0
        assert response["data"]["status"] == "pending"
        assert response["data"]["checkout_type"] == "subscription"
        assert response["data"]["effective_mode"] == "immediate"
        assert response["data"]["current_product_bid"] == BILLING_TRIAL_PRODUCT_BID
        assert response["data"]["target_product_bid"] == "bill-product-plan-monthly"
        assert response["data"]["payable_amount"] == 990

        with app.app_context():
            order = BillingOrder.query.filter_by(
                bill_order_bid=response["data"]["bill_order_bid"],
            ).one()
            assert order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
            assert order.payment_provider == "alipay"
            assert order.metadata_json["current_product_bid"] == (
                BILLING_TRIAL_PRODUCT_BID
            )

    def test_subscription_checkout_preorder_uses_sort_order_when_plan_tier_missing(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            target_product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly",
            ).one()
            target_metadata = (
                dict(target_product.metadata_json)
                if isinstance(target_product.metadata_json, dict)
                else {}
            )
            target_metadata.pop("plan_tier", None)
            target_product.metadata_json = target_metadata
            subscription = BillingSubscription(
                subscription_bid="sub-preorder-missing-target-tier",
                creator_bid="creator-1",
                product_bid="bill-product-plan-monthly-pro",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="pingxx",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=current_period_start,
                current_period_end_at=current_period_end,
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            dao.db.session.add(subscription)
            dao.db.session.commit()

        response = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-monthly",
                "payment_provider": "alipay",
                "action": "preorder",
            },
        ).get_json(force=True)

        assert response["code"] == 0
        assert response["data"]["status"] == "pending"
        assert response["data"]["checkout_type"] == "subscription_preorder"
        assert response["data"]["current_product_bid"] == (
            "bill-product-plan-monthly-pro"
        )
        assert response["data"]["target_product_bid"] == "bill-product-plan-monthly"

    def test_subscription_checkout_stacks_same_plan_preorder_beyond_one_cycle(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)

        with app.app_context():
            product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly",
            ).one()
            one_cycle_from_now = calculate_self_managed_billing_cycle_end(
                product,
                cycle_start_at=now,
            )
            assert one_cycle_from_now is not None
            # The running period already reaches past one full cycle of the plan.
            current_period_end = one_cycle_from_now + timedelta(days=30)
            _add_subscription(
                "sub-preorder-stacked-same-plan",
                product_bid=product.product_bid,
                period_start=current_period_start,
                period_end=current_period_end,
            )
            dao.db.session.commit()

        payload = _checkout(client, "bill-product-plan-monthly", "preorder")

        assert payload["code"] == 0
        assert payload["data"]["checkout_type"] == "subscription_preorder"
        assert payload["data"]["current_product_bid"] == "bill-product-plan-monthly"
        assert payload["data"]["target_product_bid"] == "bill-product-plan-monthly"
        assert payload["data"]["payable_amount"] == 990

        with app.app_context():
            product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly",
            ).one()
            renewal_order = BillingOrder.query.filter_by(
                subscription_bid="sub-preorder-stacked-same-plan",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
            ).one()

            assert renewal_order.bill_order_bid == payload["data"]["bill_order_bid"]
            assert renewal_order.status == BILLING_ORDER_STATUS_PENDING
            assert renewal_order.metadata_json["renewal_cycle_start_at"] == to_utc_iso(
                current_period_end
            )
            assert renewal_order.metadata_json["renewal_cycle_end_at"] == to_utc_iso(
                self_managed_cycle_end_after_boundary(product, current_period_end)
            )

    def test_immediate_upgrade_pays_full_price_and_keeps_paid_preorder_queued(
        self, billing_write_client: object
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            preorder_product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly",
            ).one()
            preorder_cycle_end = self_managed_cycle_end_after_boundary(
                preorder_product,
                current_period_end,
            )
            wallet = CreditWallet(
                wallet_bid="wallet-preorder-upgrade",
                creator_bid="creator-1",
                available_credits=Decimal("3.0000000000"),
                reserved_credits=Decimal("5.0000000000"),
                lifetime_granted_credits=Decimal("105.0000000000"),
                lifetime_consumed_credits=Decimal("97.0000000000"),
                last_settled_usage_id=0,
                version=0,
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            dao.db.session.add(
                BillingSubscription(
                    subscription_bid="sub-preorder-upgrade",
                    creator_bid="creator-1",
                    product_bid="bill-product-plan-monthly-pro",
                    status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                    billing_provider="pingxx",
                    provider_subscription_id="",
                    provider_customer_id="",
                    current_period_start_at=current_period_start,
                    current_period_end_at=current_period_end,
                    cancel_at_period_end=0,
                    next_product_bid="bill-product-plan-monthly",
                    metadata_json={"preorder_order_bid": "bill-preorder-paid"},
                    created_at=current_period_start,
                    updated_at=current_period_start,
                )
            )
            dao.db.session.add(
                BillingOrder(
                    bill_order_bid="bill-preorder-paid",
                    creator_bid="creator-1",
                    order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                    product_bid="bill-product-plan-monthly",
                    subscription_bid="sub-preorder-upgrade",
                    currency="CNY",
                    payable_amount=990,
                    paid_amount=990,
                    payment_provider="alipay",
                    channel="alipay_qr",
                    provider_reference_id="ch_preorder_paid",
                    status=BILLING_ORDER_STATUS_PAID,
                    paid_at=now - timedelta(minutes=5),
                    metadata_json={
                        "checkout_type": "subscription_preorder",
                        "preorder_state": "pending_effective",
                        "renewal_cycle_start_at": to_utc_iso(current_period_end),
                        "renewal_cycle_end_at": to_utc_iso(preorder_cycle_end),
                    },
                    created_at=now - timedelta(minutes=5),
                    updated_at=now - timedelta(minutes=5),
                )
            )
            dao.db.session.add(wallet)
            dao.db.session.add(
                CreditWalletBucket(
                    wallet_bucket_bid="bucket-preorder-upgrade",
                    wallet_bid=wallet.wallet_bid,
                    creator_bid="creator-1",
                    bucket_category=CREDIT_BUCKET_CATEGORY_SUBSCRIPTION,
                    source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                    source_bid="bill-preorder-paid",
                    priority=20,
                    original_credits=Decimal("105.0000000000"),
                    available_credits=Decimal("3.0000000000"),
                    reserved_credits=Decimal("5.0000000000"),
                    consumed_credits=Decimal("97.0000000000"),
                    expired_credits=Decimal("0"),
                    effective_from=current_period_start,
                    effective_to=current_period_end,
                    status=CREDIT_BUCKET_STATUS_ACTIVE,
                    metadata_json={"bill_order_bid": "bill-preorder-paid"},
                    created_at=current_period_start,
                    updated_at=current_period_start,
                )
            )
            dao.db.session.add(
                CreditLedgerEntry(
                    ledger_bid="ledger-preorder-upgrade",
                    creator_bid="creator-1",
                    wallet_bid=wallet.wallet_bid,
                    wallet_bucket_bid="bucket-preorder-upgrade",
                    entry_type=CREDIT_LEDGER_ENTRY_TYPE_GRANT,
                    source_type=CREDIT_SOURCE_TYPE_SUBSCRIPTION,
                    source_bid="bill-preorder-paid",
                    idempotency_key="grant:bill-preorder-paid",
                    amount=Decimal("5.0000000000"),
                    balance_after=Decimal("3.0000000000"),
                    expires_at=preorder_cycle_end,
                    consumable_from=current_period_end,
                    metadata_json={
                        "bill_order_bid": "bill-preorder-paid",
                        "subscription_bid": "sub-preorder-upgrade",
                        "product_bid": "bill-product-plan-monthly",
                        "payment_provider": "alipay",
                        "grant_reason": "subscription_renewal",
                        "bucket_credit_state": "reserved",
                        "reserved_until": to_utc_iso(current_period_end),
                    },
                    created_at=now - timedelta(minutes=5),
                    updated_at=now - timedelta(minutes=5),
                )
            )
            dao.db.session.commit()

        payload = _checkout(
            client, "bill-product-plan-yearly-lite", "upgrade_immediate"
        )

        # The waiting plan is not a discount: the new plan costs its full price.
        assert payload["code"] == 0
        assert payload["data"]["status"] == "pending"
        assert payload["data"]["prepaid_offset_amount"] == 0
        assert payload["data"]["preorder_order_bid"] is None
        assert payload["data"]["payable_amount"] == 800000

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-upgrade",
            ).one()
            preorder_order = BillingOrder.query.filter_by(
                bill_order_bid="bill-preorder-paid",
            ).one()
            upgrade_order = BillingOrder.query.filter_by(
                bill_order_bid=payload["data"]["bill_order_bid"],
            ).one()
            wallet = CreditWallet.query.filter_by(
                wallet_bid="wallet-preorder-upgrade",
            ).one()
            bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-preorder-upgrade",
            ).one()
            preorder_ledger = CreditLedgerEntry.query.filter_by(
                ledger_bid="ledger-preorder-upgrade",
            ).one()

            assert subscription.next_product_bid == "bill-product-plan-monthly"
            assert subscription.metadata_json["preorder_order_bid"] == (
                "bill-preorder-paid"
            )
            assert upgrade_order.order_type == BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE
            assert upgrade_order.payable_amount == 800000
            assert upgrade_order.metadata_json["prepaid_offset_amount"] == 0
            assert upgrade_order.metadata_json["preorder_order_bid"] is None
            assert preorder_order.status == BILLING_ORDER_STATUS_PAID
            assert preorder_order.metadata_json["preorder_state"] == (
                "pending_effective"
            )
            assert bucket.available_credits == Decimal("3.0000000000")
            assert bucket.reserved_credits == Decimal("5.0000000000")
            assert bucket.original_credits == Decimal("105.0000000000")
            assert wallet.available_credits == Decimal("3.0000000000")
            assert wallet.reserved_credits == Decimal("5.0000000000")
            assert wallet.lifetime_granted_credits == Decimal("105.0000000000")
            assert preorder_ledger.metadata_json["bucket_credit_state"] == "reserved"

        _pay(client, payload["data"]["bill_order_bid"])

        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-upgrade",
            ).one()
            preorder_order = BillingOrder.query.filter_by(
                bill_order_bid="bill-preorder-paid",
            ).one()
            upgrade_order = BillingOrder.query.filter_by(
                bill_order_bid=payload["data"]["bill_order_bid"],
            ).one()
            upgrade_product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-yearly-lite",
            ).one()
            preorder_product = BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly",
            ).one()
            wallet = CreditWallet.query.filter_by(
                wallet_bid="wallet-preorder-upgrade",
            ).one()
            bucket = CreditWalletBucket.query.filter_by(
                wallet_bucket_bid="bucket-preorder-upgrade",
            ).one()
            preorder_ledger = CreditLedgerEntry.query.filter_by(
                ledger_bid="ledger-preorder-upgrade",
            ).one()
            new_period_end = calculate_self_managed_billing_cycle_end(
                upgrade_product,
                cycle_start_at=upgrade_order.paid_at,
            )
            assert new_period_end is not None
            assert new_period_end > current_period_end
            moved_cycle_end = self_managed_cycle_end_after_boundary(
                preorder_product,
                new_period_end,
            )

            assert upgrade_order.paid_amount == 800000
            assert subscription.product_bid == "bill-product-plan-yearly-lite"
            assert subscription.current_period_end_at == new_period_end
            # The paid preorder is still owed: it waits behind the new period.
            assert subscription.next_product_bid == "bill-product-plan-monthly"
            assert subscription.metadata_json["preorder_order_bid"] == (
                "bill-preorder-paid"
            )
            assert preorder_order.status == BILLING_ORDER_STATUS_PAID
            assert preorder_order.metadata_json["preorder_state"] == (
                "pending_effective"
            )
            assert not preorder_order.metadata_json.get("absorbed_by_bill_order_bid")
            assert preorder_order.metadata_json["renewal_cycle_start_at"] == (
                to_utc_iso(new_period_end)
            )
            assert preorder_order.metadata_json["renewal_cycle_end_at"] == (
                to_utc_iso(moved_cycle_end)
            )
            assert preorder_ledger.metadata_json["bucket_credit_state"] == "reserved"
            assert not preorder_ledger.metadata_json.get("absorbed_by_bill_order_bid")
            assert preorder_ledger.consumable_from == new_period_end
            assert preorder_ledger.expires_at == moved_cycle_end
            # Credits of the replaced plan stay usable next to the new ones.
            assert bucket.available_credits == Decimal("5003.0000000000")
            assert bucket.reserved_credits == Decimal("5.0000000000")
            assert bucket.effective_to == new_period_end
            assert wallet.available_credits == Decimal("5003.0000000000")
            assert wallet.reserved_credits == Decimal("5.0000000000")
            assert wallet.lifetime_granted_credits == Decimal("5105.0000000000")

    @pytest.mark.parametrize("has_queued_plan", [True, False])
    def test_stripe_immediate_upgrade_is_refused_only_while_a_paid_plan_waits(
        self, billing_write_client: object, has_queued_plan: bool
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            _add_subscription(
                "sub-preorder-upgrade-stripe",
                period_start=current_period_start,
                period_end=current_period_end,
            )
            if has_queued_plan:
                _add_queued_preorder(
                    "bill-preorder-paid-stripe-upgrade",
                    subscription_bid="sub-preorder-upgrade-stripe",
                    cycle_start=current_period_end,
                    cycle_end=current_period_end + timedelta(days=30),
                    paid_at=now - timedelta(minutes=5),
                )
            dao.db.session.commit()

        payload = _checkout(
            client, "bill-product-plan-yearly-lite", "upgrade_immediate", "stripe"
        )

        with app.app_context():
            upgrade_order = BillingOrder.query.filter_by(
                subscription_bid="sub-preorder-upgrade-stripe",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
            ).first()
            if not has_queued_plan:
                assert payload["code"] == 0
                assert payload["data"]["payable_amount"] == 800000
                assert payload["data"]["prepaid_offset_amount"] == 0
                assert upgrade_order is not None
                assert upgrade_order.payment_provider == "stripe"
                return

            # Stripe would take over the cycle and strand the paid plan.
            assert (
                payload["code"]
                == ERROR_CODE["server.billing.subscriptionPreorderProviderUnsupported"]
            )
            assert upgrade_order is None
            preorder_order = BillingOrder.query.filter_by(
                bill_order_bid="bill-preorder-paid-stripe-upgrade",
            ).one()
            preorder_ledger = CreditLedgerEntry.query.filter_by(
                idempotency_key="grant:bill-preorder-paid-stripe-upgrade",
            ).one()
            assert preorder_order.metadata_json["preorder_state"] == (
                "pending_effective"
            )
            assert preorder_ledger.metadata_json["bucket_credit_state"] == "reserved"

    @pytest.mark.parametrize(
        ("days_left", "refused"),
        [
            pytest.param(200, True, id="running-period-outlasts-the-new-plan"),
            pytest.param(10, False, id="new-plan-outlasts-the-running-period"),
        ],
    )
    def test_immediate_upgrade_must_reach_the_end_of_the_running_period(
        self, billing_write_client: object, days_left: int, refused: bool
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_end = now + timedelta(days=days_left)

        with app.app_context():
            # A monthly plan that ranks above the yearly one the creator holds.
            BillingProduct.query.filter_by(
                product_bid="bill-product-plan-monthly-pro"
            ).one().metadata_json = {"plan_tier": 99}
            _add_subscription(
                "sub-upgrade-period",
                product_bid="bill-product-plan-yearly-lite",
                billing_provider="alipay",
                period_start=current_period_end - timedelta(days=365),
                period_end=current_period_end,
            )
            dao.db.session.commit()

        payload = _checkout(
            client, "bill-product-plan-monthly-pro", "upgrade_immediate"
        )

        if not refused:
            assert payload["code"] == 0
            assert payload["data"]["effective_mode"] == "immediate"
            assert payload["data"]["payable_amount"] == 19900
            return

        assert (
            payload["code"]
            == ERROR_CODE["server.billing.subscriptionUpgradePeriodTooShort"]
        )
        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-upgrade-period",
            ).one()
            assert subscription.product_bid == "bill-product-plan-yearly-lite"
            assert subscription.current_period_end_at == current_period_end
            assert (
                BillingOrder.query.filter_by(
                    subscription_bid="sub-upgrade-period"
                ).count()
                == 0
            )

        # The same plan can still be bought to start when the running one ends.
        stacked = _checkout(client, "bill-product-plan-monthly-pro", "preorder")
        assert stacked["code"] == 0
        assert stacked["data"]["effective_mode"] == "cycle_end"

    @pytest.mark.parametrize(
        ("subscription_provider", "payment_provider"),
        [
            ("stripe", "stripe"),
            ("stripe", "alipay"),
            ("alipay", "stripe"),
            ("alipay", "alipay"),
            ("manual", "wechatpay"),
            ("pingxx", "alipay"),
        ],
    )
    @pytest.mark.parametrize(
        "product_bid",
        ["bill-product-plan-monthly", "bill-product-plan-monthly-pro"],
    )
    def test_immediate_lower_or_same_tier_plan_is_refused_on_every_provider(
        self,
        billing_write_client: object,
        product_bid: str,
        subscription_provider: str,
        payment_provider: str,
    ) -> None:
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()

        with app.app_context():
            _add_subscription(
                "sub-immediate-tier-guard",
                billing_provider=subscription_provider,
                period_start=now - timedelta(days=5),
                period_end=now + timedelta(days=25),
            )
            dao.db.session.commit()

        payload = _checkout(client, product_bid, "upgrade_immediate", payment_provider)

        assert payload["code"] == ERROR_CODE["server.billing.subscriptionUpgradeOnly"]
        with app.app_context():
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-immediate-tier-guard",
            ).one()
            assert subscription.product_bid == "bill-product-plan-monthly-pro"
            assert (
                BillingOrder.query.filter_by(
                    subscription_bid="sub-immediate-tier-guard"
                ).count()
                == 0
            )

    def test_subscription_checkout_allows_immediate_upgrade_with_unpaid_preorder_attempt(
        self, billing_write_client: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_unpaid_alipay_provider(monkeypatch)
        client = billing_write_client["client"]
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)

        with app.app_context():
            dao.db.session.add(
                BillingSubscription(
                    subscription_bid="sub-preorder-pending-upgrade",
                    creator_bid="creator-1",
                    product_bid="bill-product-plan-monthly-pro",
                    status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                    billing_provider="pingxx",
                    provider_subscription_id="",
                    provider_customer_id="",
                    current_period_start_at=current_period_start,
                    current_period_end_at=current_period_end,
                    cancel_at_period_end=0,
                    next_product_bid="",
                    metadata_json={},
                    created_at=current_period_start,
                    updated_at=current_period_start,
                )
            )
            dao.db.session.add(
                BillingOrder(
                    bill_order_bid="bill-preorder-pending",
                    creator_bid="creator-1",
                    order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                    product_bid="bill-product-plan-monthly",
                    subscription_bid="sub-preorder-pending-upgrade",
                    currency="CNY",
                    payable_amount=990,
                    paid_amount=0,
                    payment_provider="alipay",
                    channel="alipay_qr",
                    provider_reference_id="ch_preorder_pending",
                    status=BILLING_ORDER_STATUS_PENDING,
                    metadata_json={
                        "checkout_type": "subscription_preorder",
                        "preorder_state": "pending_effective",
                        "renewal_cycle_start_at": to_utc_iso(current_period_end),
                    },
                    created_at=now - timedelta(minutes=5),
                    updated_at=now - timedelta(minutes=5),
                )
            )
            dao.db.session.commit()

        payload = client.post(
            "/api/billing/subscriptions/checkout",
            json={
                "product_bid": "bill-product-plan-yearly-lite",
                "payment_provider": "alipay",
                "action": "upgrade_immediate",
            },
        ).get_json(force=True)

        assert payload["code"] == 0
        assert payload["data"]["checkout_type"] == "subscription"
        assert payload["data"]["effective_mode"] == "immediate"
        assert payload["data"]["prepaid_offset_amount"] == 0

        with app.app_context():
            preorder_order = BillingOrder.query.filter_by(
                bill_order_bid="bill-preorder-pending",
            ).one()
            upgrade_order = BillingOrder.query.filter_by(
                subscription_bid="sub-preorder-pending-upgrade",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_UPGRADE,
            ).first()

            assert upgrade_order is not None
            assert upgrade_order.status == BILLING_ORDER_STATUS_PENDING
            assert upgrade_order.metadata_json["prepaid_offset_amount"] == 0
            assert preorder_order.status == BILLING_ORDER_STATUS_CANCELED
            assert preorder_order.metadata_json["preorder_state"] == (
                "pending_effective"
            )
            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-preorder-pending-upgrade",
            ).one()
            assert subscription.product_bid == "bill-product-plan-monthly-pro"
            assert subscription.next_product_bid == ""
            assert not preorder_order.metadata_json.get("absorbed_by_bill_order_bid")

    def test_terminal_preorder_order_cannot_reactivate_subscription(
        self, billing_write_client: object
    ) -> None:
        app = billing_write_client["app"]
        now = now_utc()
        current_period_start = now - timedelta(days=5)
        current_period_end = now + timedelta(days=25)
        renewal_cycle_end = current_period_end + timedelta(days=30)

        with app.app_context():
            subscription = BillingSubscription(
                subscription_bid="sub-absorbed-preorder-replay",
                creator_bid="creator-1",
                product_bid="bill-product-plan-monthly-pro",
                status=BILLING_SUBSCRIPTION_STATUS_ACTIVE,
                billing_provider="pingxx",
                provider_subscription_id="",
                provider_customer_id="",
                current_period_start_at=current_period_start,
                current_period_end_at=current_period_end,
                cancel_at_period_end=0,
                next_product_bid="",
                metadata_json={},
                created_at=current_period_start,
                updated_at=current_period_start,
            )
            order = BillingOrder(
                bill_order_bid="bill-preorder-absorbed-replay",
                creator_bid="creator-1",
                order_type=BILLING_ORDER_TYPE_SUBSCRIPTION_RENEWAL,
                product_bid="bill-product-plan-monthly",
                subscription_bid="sub-absorbed-preorder-replay",
                currency="CNY",
                payable_amount=990,
                paid_amount=990,
                payment_provider="alipay",
                channel="alipay_qr",
                provider_reference_id="ch_preorder_absorbed_replay",
                status=BILLING_ORDER_STATUS_PAID,
                paid_at=now - timedelta(days=1),
                metadata_json={
                    "checkout_type": "subscription_preorder",
                    "preorder_state": "absorbed_by_upgrade",
                    "absorbed_by_bill_order_bid": "bill-upgrade-absorbed-replay",
                    "renewal_cycle_start_at": to_utc_iso(current_period_end),
                    "renewal_cycle_end_at": to_utc_iso(renewal_cycle_end),
                },
                created_at=now - timedelta(days=1),
                updated_at=now - timedelta(days=1),
            )
            dao.db.session.add(subscription)
            dao.db.session.add(order)
            dao.db.session.flush()

            activated = subscription_activation.activate_subscription_for_paid_order(
                app,
                order,
                subscription=subscription,
                force=True,
            )
            dao.db.session.commit()

            subscription = BillingSubscription.query.filter_by(
                subscription_bid="sub-absorbed-preorder-replay",
            ).one()
            order = BillingOrder.query.filter_by(
                bill_order_bid="bill-preorder-absorbed-replay",
            ).one()

            assert activated is False
            assert subscription.product_bid == "bill-product-plan-monthly-pro"
            assert subscription.next_product_bid == ""
            assert order.metadata_json["preorder_state"] == "absorbed_by_upgrade"

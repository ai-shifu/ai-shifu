"""Protect payment provider boundary contracts."""

from __future__ import annotations

from flaskr.service.billing import provider_checkout, subscriptions
from flaskr.service.order.payment_providers import (
    PaymentProvider,
    PaymentRequest,
    get_payment_provider,
)

from tests.service.billing.provider_patches import ORDER_PAYMENT_PROVIDER_MODULES


def test_billing_modules_reuse_shared_payment_provider_adapter() -> None:
    assert provider_checkout.PaymentRequest is PaymentRequest
    for module in ORDER_PAYMENT_PROVIDER_MODULES:
        assert module.get_payment_provider is get_payment_provider
    assert subscriptions.get_payment_provider is get_payment_provider


def test_shared_payment_provider_base_exposes_billing_required_hooks() -> None:
    assert "create_payment" in PaymentProvider.__abstractmethods__
    assert callable(PaymentProvider.create_subscription)
    assert callable(PaymentProvider.cancel_subscription)
    assert callable(PaymentProvider.resume_subscription)
    assert callable(PaymentProvider.verify_webhook)
    assert callable(PaymentProvider.sync_reference)

"""Patch the payment provider lookup of the billing order flows in tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.billing import (
    checkout_replacement,
    order_sync,
    provider_checkout,
    refunds,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

# Checkout, replacement of a pending order, sync and refund each look the
# provider up through the name bound in their own module.
ORDER_PAYMENT_PROVIDER_MODULES = (
    checkout_replacement,
    order_sync,
    provider_checkout,
    refunds,
)


def patch_order_payment_provider(
    monkeypatch: pytest.MonkeyPatch,
    factory: Callable[[str], object],
) -> None:
    """Make every billing order flow resolve its payment provider with ``factory``."""
    for module in ORDER_PAYMENT_PROVIDER_MODULES:
        monkeypatch.setattr(module, "get_payment_provider", factory)

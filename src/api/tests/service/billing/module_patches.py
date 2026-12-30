"""Patch a name in every billing module that binds it.

``checkout.py`` and ``subscriptions.py`` were each one module, and ``routes.py``
held the flows its handlers ran, so a test that patched a name there reached
every function of the flow. Those functions now live in several modules, and
each reads the name bound in its own module. The helpers here patch all of
them, so a test keeps its reach when a call moves from one of these modules to
another.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.billing import (
    admin_entitlement_grants,
    admin_ledger_adjustments,
    checkout,
    checkout_pricing,
    checkout_replacement,
    credit_grant_windows,
    order_expiry,
    order_sync,
    paid_order_grants,
    provider_checkout,
    provider_event_lookups,
    provider_snapshots,
    refunds,
    routes,
    subscription_activation,
    subscription_repairs,
    subscriptions,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    import pytest

# The modules that hold what checkout.py, subscriptions.py and routes.py held.
CHECKOUT_MODULES = (
    checkout,
    checkout_pricing,
    checkout_replacement,
    order_expiry,
    order_sync,
    provider_checkout,
    provider_event_lookups,
    provider_snapshots,
    refunds,
)
SUBSCRIPTION_MODULES = (
    credit_grant_windows,
    paid_order_grants,
    subscription_activation,
    subscription_repairs,
    subscriptions,
)

ROUTE_MODULES = (admin_entitlement_grants, admin_ledger_adjustments, routes)

# For each patched name, the modules of its group that bind it.
# test_module_patch_targets.py fails when one of these lists goes stale.
ORDER_PAYMENT_PROVIDER_MODULES = (
    checkout_replacement,
    order_sync,
    provider_checkout,
    refunds,
)
ORDER_SYNC_MODULES = (checkout, checkout_replacement, order_sync)
SUBSCRIPTION_CLOCK_MODULES = (
    paid_order_grants,
    subscription_activation,
    subscription_repairs,
    subscriptions,
)
SUBSCRIPTION_DATETIME_MODULES = (subscription_activation, subscriptions)
WALLET_SNAPSHOT_MODULES = (paid_order_grants, subscription_activation)
ADMIN_DRAFT_CLEAR_MODULES = (admin_entitlement_grants, routes)


def _patch(
    monkeypatch: pytest.MonkeyPatch,
    modules: tuple[ModuleType, ...],
    name: str,
    value: object,
) -> None:
    for module in modules:
        monkeypatch.setattr(module, name, value)


def patch_order_payment_provider(
    monkeypatch: pytest.MonkeyPatch,
    factory: Callable[[str], object],
) -> None:
    """Make every billing order flow resolve its payment provider with ``factory``."""
    _patch(monkeypatch, ORDER_PAYMENT_PROVIDER_MODULES, "get_payment_provider", factory)


def patch_order_sync(
    monkeypatch: pytest.MonkeyPatch,
    sync: Callable[..., object],
) -> None:
    """Replace ``sync_billing_order`` for every checkout module that calls it."""
    _patch(monkeypatch, ORDER_SYNC_MODULES, "sync_billing_order", sync)


def patch_subscription_clock(
    monkeypatch: pytest.MonkeyPatch,
    clock: Callable[[], object],
) -> None:
    """Replace ``now_utc`` for activation, credit grants, repairs and lifecycle."""
    _patch(monkeypatch, SUBSCRIPTION_CLOCK_MODULES, "now_utc", clock)


def patch_subscription_datetime(
    monkeypatch: pytest.MonkeyPatch,
    datetime_class: type,
) -> None:
    """Replace the ``datetime`` class for the subscription modules that bind it."""
    _patch(monkeypatch, SUBSCRIPTION_DATETIME_MODULES, "datetime", datetime_class)


def patch_wallet_snapshot_writer(
    monkeypatch: pytest.MonkeyPatch,
    writer: Callable[..., object],
) -> None:
    """Replace ``persist_credit_wallet_snapshot`` for activation and credit grants."""
    _patch(
        monkeypatch, WALLET_SNAPSHOT_MODULES, "persist_credit_wallet_snapshot", writer
    )


def patch_admin_draft_clear(
    monkeypatch: pytest.MonkeyPatch,
    clear: Callable[..., object],
) -> None:
    """Replace ``clear_admin_creator_customization_draft`` for every admin flow."""
    _patch(
        monkeypatch,
        ADMIN_DRAFT_CLEAR_MODULES,
        "clear_admin_creator_customization_draft",
        clear,
    )

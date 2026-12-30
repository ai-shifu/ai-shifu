"""Keep the patch helpers as wide as a patch of the unsplit module was."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.service.billing import module_patches

if TYPE_CHECKING:
    from types import ModuleType


@pytest.mark.parametrize(
    ("group", "name", "patched"),
    [
        (
            module_patches.CHECKOUT_MODULES,
            "get_payment_provider",
            module_patches.ORDER_PAYMENT_PROVIDER_MODULES,
        ),
        (
            module_patches.CHECKOUT_MODULES,
            "sync_billing_order",
            module_patches.ORDER_SYNC_MODULES,
        ),
        (
            module_patches.SUBSCRIPTION_MODULES,
            "now_utc",
            module_patches.SUBSCRIPTION_CLOCK_MODULES,
        ),
        (
            module_patches.SUBSCRIPTION_MODULES,
            "datetime",
            module_patches.SUBSCRIPTION_DATETIME_MODULES,
        ),
        (
            module_patches.SUBSCRIPTION_MODULES,
            "persist_credit_wallet_snapshot",
            module_patches.WALLET_SNAPSHOT_MODULES,
        ),
        (
            module_patches.ROUTE_MODULES,
            "clear_admin_creator_customization_draft",
            module_patches.ADMIN_DRAFT_CLEAR_MODULES,
        ),
    ],
)
def test_a_helper_patches_every_module_of_its_group_that_binds_the_name(
    group: tuple[ModuleType, ...],
    name: str,
    patched: tuple[ModuleType, ...],
) -> None:
    binding = {module.__name__ for module in group if hasattr(module, name)}

    assert {module.__name__ for module in patched} == binding


@pytest.mark.parametrize(
    ("helper", "name", "patched"),
    [
        (
            module_patches.patch_order_payment_provider,
            "get_payment_provider",
            module_patches.ORDER_PAYMENT_PROVIDER_MODULES,
        ),
        (
            module_patches.patch_order_sync,
            "sync_billing_order",
            module_patches.ORDER_SYNC_MODULES,
        ),
        (
            module_patches.patch_subscription_clock,
            "now_utc",
            module_patches.SUBSCRIPTION_CLOCK_MODULES,
        ),
        (
            module_patches.patch_subscription_datetime,
            "datetime",
            module_patches.SUBSCRIPTION_DATETIME_MODULES,
        ),
        (
            module_patches.patch_wallet_snapshot_writer,
            "persist_credit_wallet_snapshot",
            module_patches.WALLET_SNAPSHOT_MODULES,
        ),
        (
            module_patches.patch_admin_draft_clear,
            "clear_admin_creator_customization_draft",
            module_patches.ADMIN_DRAFT_CLEAR_MODULES,
        ),
    ],
)
def test_a_helper_replaces_the_name_in_each_listed_module(
    monkeypatch: pytest.MonkeyPatch,
    helper: object,
    name: str,
    patched: tuple[ModuleType, ...],
) -> None:
    replacement = object()

    helper(monkeypatch, replacement)

    assert all(getattr(module, name) is replacement for module in patched)

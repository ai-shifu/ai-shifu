"""Apply an operator's manual adjustment to a creator's credit ledger."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.common.models import raise_param_error

from .primitives import normalize_bid, parse_credit_amount
from .wallets import adjust_credit_wallet_balance

if TYPE_CHECKING:
    from flask import Flask

    from .dtos import BillingLedgerAdjustResultDTO


def adjust_admin_billing_ledger(
    app: Flask,
    *,
    operator_user_bid: str,
    payload: dict[str, object],
) -> BillingLedgerAdjustResultDTO:
    """Apply a manual admin ledger adjustment through wallet buckets."""
    normalized_creator_bid = normalize_bid(payload.get("creator_bid"))
    if not normalized_creator_bid:
        raise_param_error("creator_bid")

    normalized_amount = parse_credit_amount(
        payload.get("amount"),
        field="amount",
        signed=True,
    )

    note = str(payload.get("note") or payload.get("reason") or "").strip()
    if len(note) > 255:
        raise_param_error("note")

    return adjust_credit_wallet_balance(
        app,
        creator_bid=normalized_creator_bid,
        amount=normalized_amount,
        note=note,
        operator_user_bid=normalize_bid(operator_user_bid),
    )

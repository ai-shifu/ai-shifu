"""Read signed corrections without modifying the immutable usage ledger."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.sql import ColumnElement, FromClause
    from sqlalchemy.sql.selectable import ScalarSelect

from sqlalchemy import and_, func, select

from .consts import (
    CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
    CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
    CREDIT_SOURCE_TYPE_MANUAL,
    CREDIT_SOURCE_TYPE_USAGE,
)
from .models import CreditLedgerEntry

_ISSUE = "cn3603"
_SCOPE = "effective-origin-7411"
_TABLE = CreditLedgerEntry.__table__


def is_correction(row: CreditLedgerEntry) -> bool:
    """Distinguish signed repairs from unrelated operator grants."""
    metadata = getattr(row, "metadata_json", None) or {}
    return (
        row.entry_type == CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT
        and row.source_type == CREDIT_SOURCE_TYPE_MANUAL
        and isinstance(metadata, dict)
        and metadata.get("issue") == _ISSUE
        and metadata.get("scope") == _SCOPE
        and metadata.get("mode") in ("apply", "reverse")
        and metadata.get("kind") in ("debit", "adjustment")
    )


def correction_filter(table: FromClause = _TABLE) -> ColumnElement[bool]:
    """Match either direction of the scoped repair in ledger filters."""
    c = table.c

    def field(name: str) -> ColumnElement[str]:
        return func.coalesce(c.metadata[name].as_string(), "")

    return and_(
        c.entry_type == CREDIT_LEDGER_ENTRY_TYPE_ADJUSTMENT,
        c.source_type == CREDIT_SOURCE_TYPE_MANUAL,
        field("issue") == _ISSUE,
        field("scope") == _SCOPE,
        field("mode").in_(("apply", "reverse")),
        field("kind").in_(("debit", "adjustment")),
    )


def _linked(child: FromClause, parent: FromClause, mode: str) -> ColumnElement[bool]:
    c = child.c
    return and_(
        c.source_bid == parent.c.ledger_bid,
        c.creator_bid == parent.c.creator_bid,
        c.wallet_bid == parent.c.wallet_bid,
        c.deleted == 0,
        correction_filter(child),
        c.metadata["kind"].as_string() == "debit",
        c.metadata["mode"].as_string() == mode,
    )


def active_correction(field: str) -> ScalarSelect[Any]:
    """One live correction per debit. Probe the indexed source BID in each direction."""
    credit = _TABLE.alias("usage_credit")
    undo = _TABLE.alias("usage_undo")
    cancelled = (
        select(undo.c.id)
        .where(_linked(undo, credit, "reverse"), undo.c.amount == -credit.c.amount)
        .correlate(credit)
        .exists()
    )
    return (
        select(credit.c[field])
        .where(
            _TABLE.c.entry_type == CREDIT_LEDGER_ENTRY_TYPE_CONSUME,
            _TABLE.c.source_type == CREDIT_SOURCE_TYPE_USAGE,
            _linked(credit, _TABLE, "apply"),
            ~cancelled,
        )
        .correlate(_TABLE)
        .scalar_subquery()
    )


def net_ledger_amount() -> ColumnElement[Decimal]:
    """Return the original signed debit plus its active adjustment."""
    return CreditLedgerEntry.amount + func.coalesce(active_correction("amount"), 0)


def corrected_metrics(
    row: CreditLedgerEntry, correction: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Preserve units and metric identity. Never estimate individual metric prices."""
    parts = (row.metadata_json or {}).get("metric_breakdown") or []
    if not correction:
        return parts
    details = correction["details"]
    due = -Decimal(row.amount) - Decimal(correction["delta"]) / 100
    if len(parts) == 1:
        values = [due]
    else:
        values = [Decimal(str(x)) for x in details["net_metric_credits"]]
    if len(values) != len(parts) or any(x < 0 for x in values) or sum(values) != due:
        message = "Inconsistent corrected usage breakdown"
        raise ValueError(message)
    return [
        dict(item, consumed_credits=value)
        for item, value in zip(parts, values, strict=True)
    ]

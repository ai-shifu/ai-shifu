"""Retire the BILL_CREDIT_PRECISION setting.

Revision ID: c7e2a9d4b1f6
Revises: 90d978906df5
Create Date: 2027-01-02 06:20:00.000000

The credit ledger unit is a code constant now: wallets, buckets and ledger
entries hold amounts to two decimals. This revision changes no schema. It
refuses to continue when the deployment ran with another precision, because
its stored credit amounts are then at another scale and would be re-rounded,
and otherwise soft-deletes the setting so no dead value is left to edit.

The downgrade does nothing: the previous release reads a missing setting as 2.
Offline (``--sql``) runs cannot read the table and emit nothing.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c7e2a9d4b1f6"
down_revision = "90d978906df5"
branch_labels = None
depends_on = None

_KEY = "BILL_CREDIT_PRECISION"
_LEDGER_SCALE = 2

_configs = sa.table(
    "sys_configs",
    sa.column("id"),
    sa.column("key"),
    sa.column("value"),
    sa.column("is_encrypted"),
    sa.column("deleted"),
    sa.column("created_at"),
)


def _legacy_precision(value: object) -> int:
    """Resolve a stored value the way the removed runtime lookup did."""
    try:
        candidate = int(str(value).strip())
    except ValueError:
        return _LEDGER_SCALE
    return max(0, min(candidate, 10))


def upgrade():
    if op.get_context().as_sql:
        return
    bind = op.get_bind()
    if "sys_configs" not in sa.inspect(bind).get_table_names():
        return

    live_rows = sa.and_(_configs.c.key == _KEY, _configs.c.deleted == 0)
    current = bind.execute(
        sa.select(_configs.c.value, _configs.c.is_encrypted)
        .where(live_rows)
        .order_by(_configs.c.created_at.desc(), _configs.c.id.desc())
        .limit(1)
    ).first()
    if current is None:
        return

    if current.is_encrypted:
        problem = "is stored encrypted and cannot be checked"
    elif _legacy_precision(current.value) != _LEDGER_SCALE:
        problem = f"is {str(current.value)!r}"
    else:
        problem = ""
    if problem:
        raise RuntimeError(
            f"{_KEY} in sys_configs {problem}, but this release keeps credit "
            f"amounts to exactly {_LEDGER_SCALE} decimals and no longer reads "
            "the setting. Credit balances recorded at another precision must "
            "be reconciled before upgrading; do not just change the value. "
            "If billing never ran with it, soft-delete the row and run the "
            "upgrade again."
        )

    bind.execute(sa.update(_configs).where(live_rows).values(deleted=1))


def downgrade():
    pass

"""Index creator dashboard aggregates.

Revision ID: 13303dabc4dd
Revises: cd0e94cc68b1
Create Date: 2026-12-24 03:51:04.860085

MySQL commits each ALTER separately. When a later build fails, retry only
the missing steps and reject conflicting definitions in either direction.
"""

import sqlalchemy as sa
from alembic import op

revision = "13303dabc4dd"
down_revision = "cd0e94cc68b1"
branch_labels = None
depends_on = None

_INDEXES = (
    (
        "learn_generated_blocks",
        "ix_learn_generated_blocks_analytics",
        (
            "shifu_bid",
            "deleted",
            "status",
            "type",
            "created_at",
            "outline_item_bid",
            "user_bid",
            "role",
        ),
    ),
    (
        "learn_progress_records",
        "ix_learn_progress_records_analytics",
        (
            "shifu_bid",
            "deleted",
            "status",
            "created_at",
            "user_bid",
            "outline_item_bid",
        ),
    ),
    (
        "order_orders",
        "ix_order_orders_analytics",
        (
            "shifu_bid",
            "deleted",
            "status",
            "payment_channel",
            "created_at",
            "paid_price",
        ),
    ),
    (
        "var_variable_values",
        "ix_var_variable_values_analytics",
        ("deleted", "shifu_bid", "variable_bid", "user_bid"),
    ),
    (
        "credit_ledger_entries",
        "ix_credit_ledger_entries_usage_totals",
        ("source_type", "entry_type", "deleted", "source_bid", "amount"),
    ),
)


def _mysql_index_exists(table: str, name: str, columns: tuple[str, ...]) -> bool:
    """Recognize only complete, non-unique ascending indexes from this revision."""
    rows = (
        op.get_bind()
        .execute(
            sa.text(f"SHOW INDEX FROM `{table}` WHERE Key_name = :name"), {"name": name}
        )
        .mappings()
        .all()
    )
    if not rows:
        return False
    ordered = sorted(rows, key=lambda row: row["Seq_in_index"])
    if tuple(row["Column_name"] for row in ordered) != columns or any(
        not row["Non_unique"]
        or row["Sub_part"] is not None
        or row["Index_type"] != "BTREE"
        or row["Collation"] != "A"
        or row.get("Visible", "YES") != "YES"
        for row in ordered
    ):
        raise RuntimeError(f"Unexpected index definition for {table}.{name}")
    return True


def upgrade() -> None:
    """Cover the course reports and the ledger grouping by usage ID."""
    for table, name, columns in _INDEXES:
        if op.get_bind().dialect.name != "mysql":
            if table == "credit_ledger_entries":
                # The billing schema replay reads literal Alembic operations.
                op.create_index(
                    "ix_credit_ledger_entries_usage_totals",
                    "credit_ledger_entries",
                    ["source_type", "entry_type", "deleted", "source_bid", "amount"],
                )
            else:
                op.create_index(name, table, columns)
            continue

        if not op.get_context().as_sql and _mysql_index_exists(table, name, columns):
            continue
        keys = ", ".join(f"`{column}`" for column in columns)
        op.execute(
            f"ALTER TABLE `{table}` ADD INDEX `{name}` ({keys}), "
            "ALGORITHM=INPLACE, LOCK=NONE"
        )


def downgrade() -> None:
    """Drop only this revision's indexes, reversing the upgrade order."""
    for table, name, columns in reversed(_INDEXES):
        if op.get_bind().dialect.name != "mysql":
            op.drop_index(name, table_name=table)
        elif op.get_context().as_sql or _mysql_index_exists(table, name, columns):
            op.execute(
                f"ALTER TABLE `{table}` DROP INDEX `{name}`, "
                "ALGORITHM=INPLACE, LOCK=NONE"
            )

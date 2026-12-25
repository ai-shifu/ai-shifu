"""Index creator dashboard aggregates.

Revision ID: 90d978906df5
Revises: 0f4a71a8f317
Create Date: 2026-12-24 22:34:07.537409

MySQL commits each ALTER separately. On a live MySQL connection this revision
serializes concurrent migrators with a database-scoped advisory lock, bounds
metadata lock waits with a session ``lock_wait_timeout``, rejects conflicting
index definitions before changing any table, and skips completed steps on retry.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib

import sqlalchemy as sa
from alembic import op

revision = "90d978906df5"
down_revision = "0f4a71a8f317"
branch_labels = None
depends_on = None

_MYSQL_ADVISORY_LOCK_TIMEOUT_SECONDS = 300
_MYSQL_LOCK_WAIT_TIMEOUT_SECONDS = 10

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
            "created_at",
            "payment_channel",
            "paid_price",
        ),
    ),
    (
        "var_variable_values",
        "ix_var_variable_values_analytics",
        ("shifu_bid", "deleted", "variable_bid", "user_bid"),
    ),
)


def _is_live_mysql() -> bool:
    return op.get_bind().dialect.name == "mysql" and not op.get_context().as_sql


def _mysql_advisory_lock_name(bind: sa.Connection) -> str:
    """Scope the advisory lock to the target database within MySQL's 64-char limit."""
    db_name = str(bind.execute(sa.text("SELECT DATABASE()")).scalar() or "")
    digest = hashlib.sha256(db_name.encode("utf-8")).hexdigest()[:16]
    return f"alembic_{revision}_{digest}"


@contextmanager
def _mysql_ddl_guard() -> Iterator[None]:
    """Serialize live MySQL DDL runs and bound metadata lock wait time."""
    if not _is_live_mysql():
        yield
        return

    bind = op.get_bind()
    lock_name = _mysql_advisory_lock_name(bind)
    acquired = bind.execute(
        sa.text("SELECT GET_LOCK(:name, :timeout)"),
        {"name": lock_name, "timeout": int(_MYSQL_ADVISORY_LOCK_TIMEOUT_SECONDS)},
    ).scalar()
    if acquired != 1:
        raise RuntimeError(
            f"Could not acquire MySQL migration lock {lock_name!r} "
            f"within {_MYSQL_ADVISORY_LOCK_TIMEOUT_SECONDS}s"
        )

    previous_timeout: int | None = None
    updated_timeout = False
    try:
        raw_timeout = bind.execute(
            sa.text("SELECT @@SESSION.lock_wait_timeout")
        ).scalar()
        if raw_timeout is not None:
            previous_timeout = int(raw_timeout)
        effective_timeout = int(_MYSQL_LOCK_WAIT_TIMEOUT_SECONDS)
        if previous_timeout is not None:
            effective_timeout = min(previous_timeout, effective_timeout)
        if previous_timeout is None or effective_timeout < previous_timeout:
            bind.execute(
                sa.text(f"SET SESSION lock_wait_timeout = {effective_timeout}")
            )
            updated_timeout = True
        yield
    finally:
        try:
            if updated_timeout and previous_timeout is not None:
                bind.execute(
                    sa.text(f"SET SESSION lock_wait_timeout = {previous_timeout}")
                )
        finally:
            bind.execute(sa.text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name})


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


def _preflight_mysql_indexes() -> None:
    """Reject existing conflicts before MySQL commits any DDL in this run."""
    if not _is_live_mysql():
        return
    # Missing indexes are valid during recovery. Recheck each index at its
    # own ALTER as a long online build can separate the check from the change.
    for table, name, columns in _INDEXES:
        _mysql_index_exists(table, name, columns)


def upgrade() -> None:
    """Cover the creator dashboard and DSL course reports."""
    with _mysql_ddl_guard():
        _preflight_mysql_indexes()
        for table, name, columns in _INDEXES:
            if op.get_bind().dialect.name != "mysql":
                op.create_index(name, table, columns)
                continue

            if not op.get_context().as_sql and _mysql_index_exists(
                table, name, columns
            ):
                continue
            keys = ", ".join(f"`{column}`" for column in columns)
            op.execute(
                f"ALTER TABLE `{table}` ADD INDEX `{name}` ({keys}), "
                "ALGORITHM=INPLACE, LOCK=NONE"
            )


def downgrade() -> None:
    """Drop only this revision's indexes, reversing the upgrade order."""
    with _mysql_ddl_guard():
        _preflight_mysql_indexes()
        for table, name, columns in reversed(_INDEXES):
            if op.get_bind().dialect.name != "mysql":
                op.drop_index(name, table_name=table)
            elif op.get_context().as_sql or _mysql_index_exists(table, name, columns):
                op.execute(
                    f"ALTER TABLE `{table}` DROP INDEX `{name}`, "
                    "ALGORITHM=INPLACE, LOCK=NONE"
                )

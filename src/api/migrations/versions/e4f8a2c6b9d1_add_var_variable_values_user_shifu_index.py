"""Add composite (user_bid, shifu_bid) index on var_variable_values.

Revision ID: e4f8a2c6b9d1
Revises: a3c5e7f9b1d2
Create Date: 2026-12-11 07:05:00.000000

Additive only. Locking reads on course memory filter by ``user_bid`` and
``shifu_bid`` with ``ORDER BY id FOR UPDATE``. With only separate single-column
indexes on ``user_bid`` and ``shifu_bid``, MySQL can pick an
``index_merge`` intersection across both indexes, causing unrelated learners in
the same course to lock each other's primary-key rows and deadlock (Error 1213).

In InnoDB, secondary index leaf entries append the primary key ``id``, so a
composite index on ``(user_bid, shifu_bid)`` satisfies both the equality
predicates and ``ORDER BY id`` without ``index_merge`` or filesort. MySQL runs
the index change with ``ALGORITHM=INPLACE, LOCK=NONE`` to allow concurrent writes
during the index build. MySQL still needs exclusive metadata locks at the
start and end of the operation.
"""

from __future__ import annotations

from alembic import op

revision = "e4f8a2c6b9d1"
down_revision = "a3c5e7f9b1d2"
branch_labels = None
depends_on = None

_TABLE_NAME = "var_variable_values"
_INDEX_NAME = "ix_var_variable_values_user_bid_shifu_bid"


def _is_mysql() -> bool:
    return op.get_bind().dialect.name == "mysql"


def upgrade() -> None:
    """Create the composite (user_bid, shifu_bid) index."""
    if _is_mysql():
        op.execute(
            f"ALTER TABLE `{_TABLE_NAME}` "
            f"ADD INDEX `{_INDEX_NAME}` (`user_bid`, `shifu_bid`), "
            "ALGORITHM=INPLACE, LOCK=NONE"
        )
    else:
        with op.batch_alter_table(_TABLE_NAME, schema=None) as batch_op:
            batch_op.create_index(
                _INDEX_NAME,
                ["user_bid", "shifu_bid"],
                unique=False,
            )


def downgrade() -> None:
    """Drop the composite (user_bid, shifu_bid) index."""
    if _is_mysql():
        op.execute(
            f"ALTER TABLE `{_TABLE_NAME}` "
            f"DROP INDEX `{_INDEX_NAME}`, "
            "ALGORITHM=INPLACE, LOCK=NONE"
        )
    else:
        with op.batch_alter_table(_TABLE_NAME, schema=None) as batch_op:
            batch_op.drop_index(_INDEX_NAME)

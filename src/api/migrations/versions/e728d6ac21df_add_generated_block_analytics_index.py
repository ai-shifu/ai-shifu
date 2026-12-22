"""Cover creator analytics question counts on generated blocks.

Revision ID: e728d6ac21df
Revises: cd0e94cc68b1
Create Date: 2026-12-22 03:27:08.968896

Require online index changes on MySQL so the server cannot fall back to a
blocking table copy. Short metadata locks are still needed at both ends.
"""

from alembic import op

revision = "e728d6ac21df"
down_revision = "cd0e94cc68b1"
branch_labels = None
depends_on = None

_TABLE = "learn_generated_blocks"
_INDEX = "ix_learn_generated_blocks_analytics"
_COLUMNS = (
    "shifu_bid",
    "deleted",
    "status",
    "type",
    "created_at",
    "outline_item_bid",
    "user_bid",
    "role",
)


def upgrade() -> None:
    """Index the course, active block filters and time range for question counts."""
    if op.get_bind().dialect.name == "mysql":
        columns = ", ".join(f"`{name}`" for name in _COLUMNS)
        op.execute(
            f"ALTER TABLE `{_TABLE}` ADD INDEX `{_INDEX}` ({columns}), "
            "ALGORITHM=INPLACE, LOCK=NONE"
        )
    else:
        op.create_index(_INDEX, _TABLE, _COLUMNS, unique=False)


def downgrade() -> None:
    """Remove only the analytics index."""
    if op.get_bind().dialect.name == "mysql":
        op.execute(
            f"ALTER TABLE `{_TABLE}` DROP INDEX `{_INDEX}`, "
            "ALGORITHM=INPLACE, LOCK=NONE"
        )
    else:
        op.drop_index(_INDEX, table_name=_TABLE)

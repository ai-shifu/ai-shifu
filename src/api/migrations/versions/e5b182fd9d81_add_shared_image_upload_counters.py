"""Add shared image upload counters.

Revision ID: e5b182fd9d81
Revises: a3c5e7f9b1d2
Create Date: 2026-12-08 11:42:19.122986
"""

import sqlalchemy as sa
from alembic import op

revision = "e5b182fd9d81"
down_revision = "a3c5e7f9b1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the Redis-free image upload counter table."""
    op.create_table(
        "sys_image_upload_counters",
        sa.Column("user_bid", sa.String(length=36), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("window_hour", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_bid", "purpose"),
    )


def downgrade() -> None:
    """Remove the Redis-free image upload counter table."""
    op.drop_table("sys_image_upload_counters")

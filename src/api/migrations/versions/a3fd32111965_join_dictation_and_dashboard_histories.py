"""join course dictation and dashboard histories

Revision ID: a3fd32111965
Revises: 4d717f6a35dc, 90d978906df5
Create Date: 2026-12-26 03:15:04.729043

"""

# revision identifiers, used by Alembic.
revision = "a3fd32111965"
down_revision = ("4d717f6a35dc", "90d978906df5")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Merge the revision graph without changing schema."""


def downgrade() -> None:
    """Leave schema changes to the parent revisions."""

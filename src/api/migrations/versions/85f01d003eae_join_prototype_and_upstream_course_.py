"""join prototype and upstream course histories

Revision ID: 85f01d003eae
Revises: cd0e94cc68b1, 98954a1483d0
Create Date: 2026-12-22 03:47:50.914924

"""

# revision identifiers, used by Alembic.
revision = "85f01d003eae"
down_revision = ("cd0e94cc68b1", "98954a1483d0")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Merge the revision graph without changing schema."""


def downgrade() -> None:
    """Leave schema changes to the parent revisions."""

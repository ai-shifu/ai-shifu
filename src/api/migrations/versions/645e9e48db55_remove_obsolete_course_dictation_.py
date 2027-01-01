"""remove obsolete course dictation switches

Revision ID: 645e9e48db55
Revises: 57f101ad3509
Create Date: 2027-01-01 07:12:32.601473

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "645e9e48db55"
down_revision = "57f101ad3509"
branch_labels = None
depends_on = None


_TABLES = ("shifu_draft_shifus", "shifu_published_shifus")


def _needs_change(table: str, *, adding: bool) -> bool:
    # MySQL commits each ALTER separately. An interrupted upgrade can resume.
    if op.get_context().as_sql:
        return True
    columns = sa.inspect(op.get_bind()).get_columns(table)
    return any(column["name"] == "dictation_enabled" for column in columns) != adding


def upgrade() -> None:
    """Remove the prototype opt-in flags without rewriting previous revisions."""
    for table in _TABLES:
        if _needs_change(table, adding=False):
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_column("dictation_enabled")


def downgrade() -> None:
    """Restore the former default of disabled for all courses."""
    for table in reversed(_TABLES):
        if _needs_change(table, adding=True):
            with op.batch_alter_table(table) as batch_op:
                batch_op.add_column(
                    sa.Column(
                        "dictation_enabled",
                        sa.SmallInteger(),
                        server_default="0",
                        nullable=False,
                        comment="Course dictation activation",
                    )
                )

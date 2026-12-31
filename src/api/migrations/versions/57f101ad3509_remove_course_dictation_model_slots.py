"""remove course dictation model slots

Revision ID: 57f101ad3509
Revises: a3fd32111965
Create Date: 2026-12-31 23:10:29.783868

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "57f101ad3509"
down_revision = "a3fd32111965"
branch_labels = None
depends_on = None


_TABLES = ("shifu_draft_shifus", "shifu_published_shifus")


def _needs_change(table: str, *, adding: bool) -> bool:
    # MySQL commits each ALTER separately. Resume after interruption between tables.
    if op.get_context().as_sql:
        return True
    columns = sa.inspect(op.get_bind()).get_columns(table)
    return any(column["name"] == "dictation_model_slot" for column in columns) != adding


def upgrade() -> None:
    """Keep course activation and retire per-course model selection."""
    for table in _TABLES:
        if _needs_change(table, adding=False):
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_column("dictation_model_slot")


def downgrade() -> None:
    """Restore the former default slot without changing course activation."""
    for table in reversed(_TABLES):
        if _needs_change(table, adding=True):
            with op.batch_alter_table(table) as batch_op:
                batch_op.add_column(
                    sa.Column(
                        "dictation_model_slot",
                        sa.String(9),
                        server_default="1",
                        nullable=False,
                        comment="Saved dictation model slot",
                    )
                )

"""store course dictation settings

Revision ID: 4d717f6a35dc
Revises: 85f01d003eae
Create Date: 2026-12-22 03:47:58.925022

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "4d717f6a35dc"
down_revision = "85f01d003eae"
branch_labels = None
depends_on = None


_COURSE_TABLES = ("shifu_draft_shifus", "shifu_published_shifus")


def _columns(table: str) -> set[str]:
    # MySQL commits each ALTER. A retry must finish the remaining columns
    # without resetting settings written before the retry.
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """Default all existing courses to off and slot 1."""
    for table in _COURSE_TABLES:
        columns = {"dictation_model"} if op.get_context().as_sql else _columns(table)
        with op.batch_alter_table(table) as batch_op:
            if "dictation_enabled" not in columns:
                batch_op.add_column(
                    sa.Column(
                        "dictation_enabled",
                        sa.SmallInteger(),
                        server_default="0",
                        nullable=False,
                        comment="Course dictation activation",
                    )
                )
            if "dictation_model_slot" not in columns:
                batch_op.add_column(
                    sa.Column(
                        "dictation_model_slot",
                        sa.String(length=9),
                        server_default="1",
                        nullable=False,
                        comment="Saved dictation model slot",
                    )
                )
            if "dictation_model" in columns:
                batch_op.drop_column("dictation_model")


def downgrade() -> None:
    """Restore the prototype schema with its empty selection default."""
    for table in reversed(_COURSE_TABLES):
        columns = (
            {"dictation_enabled", "dictation_model_slot"}
            if op.get_context().as_sql
            else _columns(table)
        )
        with op.batch_alter_table(table) as batch_op:
            if "dictation_model" not in columns:
                batch_op.add_column(
                    sa.Column(
                        "dictation_model",
                        sa.String(length=64),
                        server_default="",
                        nullable=False,
                        comment="Speech recognition model ID, empty uses the deployment default",
                    )
                )
            if "dictation_model_slot" in columns:
                batch_op.drop_column("dictation_model_slot")
            if "dictation_enabled" in columns:
                batch_op.drop_column("dictation_enabled")

"""store course dictation model

Revision ID: 98954a1483d0
Revises: e4f8a2c6b9d1
Create Date: 2026-12-21 04:27:06.987152

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "98954a1483d0"
down_revision = "e4f8a2c6b9d1"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("shifu_draft_shifus", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "dictation_model",
                sa.String(length=64),
                server_default="",
                nullable=False,
                comment="Speech recognition model ID, empty uses the deployment default",
            )
        )
    with op.batch_alter_table("shifu_published_shifus", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "dictation_model",
                sa.String(length=64),
                server_default="",
                nullable=False,
                comment="Speech recognition model ID, empty uses the deployment default",
            )
        )


def downgrade():
    with op.batch_alter_table("shifu_published_shifus", schema=None) as batch_op:
        batch_op.drop_column("dictation_model")
    with op.batch_alter_table("shifu_draft_shifus", schema=None) as batch_op:
        batch_op.drop_column("dictation_model")

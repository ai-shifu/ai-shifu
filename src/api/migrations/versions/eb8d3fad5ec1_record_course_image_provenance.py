"""record course image provenance

Revision ID: eb8d3fad5ec1
Revises: e4f8a2c6b9d1
Create Date: 2026-12-15 09:12:43.946117

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "eb8d3fad5ec1"
down_revision = "e4f8a2c6b9d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("resource", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "image_origin",
                sa.String(length=64),
                nullable=True,
                comment="Course image origin SHA-256",
            )
        )
        batch_op.add_column(
            sa.Column(
                "image_sha256",
                sa.String(length=64),
                nullable=True,
                comment="Current image SHA-256",
            )
        )
        batch_op.add_column(
            sa.Column(
                "image_write_token",
                sa.String(length=32),
                nullable=True,
                comment="In-flight replacement",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("resource", schema=None) as batch_op:
        batch_op.drop_column("image_write_token")
        batch_op.drop_column("image_sha256")
        batch_op.drop_column("image_origin")

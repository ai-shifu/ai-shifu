"""snapshot the domain payment owner on learner orders

Revision ID: 0f4a71a8f317
Revises: cd0e94cc68b1
Create Date: 2026-12-24 06:27:49.112790

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0f4a71a8f317"
down_revision = "cd0e94cc68b1"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("order_orders", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "payment_creator_bid",
                sa.String(length=36),
                server_default="",
                nullable=False,
                comment="Domain account owning the payment integration",
            )
        )


def downgrade():
    with op.batch_alter_table("order_orders", schema=None) as batch_op:
        batch_op.drop_column("payment_creator_bid")

"""Remove the scene dimension from credit rates.

Revision ID: 66158b2ed659
Revises: 90d978906df5
Create Date: 2026-12-30 08:44:40 UTC

Run with readers and writers stopped and a backup of credit_usage_rates.
The shared catalog keeps every production window, including expired rows.
Downgrade restores the schema. Restore discarded prices from the backup.
"""

from alembic import op
import sqlalchemy as sa

revision = "66158b2ed659"
down_revision = "90d978906df5"
branch_labels = None
depends_on = None

_TABLE = "credit_usage_rates"
_INDEX = "ix_credit_usage_rates_lookup"
_UNIQUE = "uq_credit_usage_rates_lookup"
_SHARED = ("usage_type", "provider", "model", "billing_metric", "effective_from")
_LEGACY = (*_SHARED[:3], "usage_scene", *_SHARED[3:])
_COMMENT = "Usage scene: 1201=debug, 1202=preview, 1203=production"


def _mysql_layout_applied(columns: tuple[str, ...]) -> bool:
    """Handle a crash after MySQL commits the ALTER but before Alembic stamps it."""
    if op.get_context().as_sql:
        return False
    inspector = sa.inspect(op.get_bind())
    has_scene = any(c["name"] == "usage_scene" for c in inspector.get_columns(_TABLE))
    # Check the source as well: MySQL would commit the deletion before a
    # missing index could cause the following ALTER to fail.
    actual = _LEGACY if has_scene else _SHARED
    indexes = {idx["name"]: idx for idx in inspector.get_indexes(_TABLE)}
    for name in (_INDEX, _UNIQUE):
        index = indexes.get(name)
        if (
            not index
            or tuple(index["column_names"]) != actual
            or bool(index["unique"]) != (name == _UNIQUE)
        ):
            raise RuntimeError(f"Unexpected credit rate index: {name}")
    return actual == columns


def upgrade() -> None:
    """Keep only production prices before narrowing the versioned unique key."""
    mysql = op.get_bind().dialect.name == "mysql"
    if mysql and _mysql_layout_applied(_SHARED):
        return
    op.execute("DELETE FROM credit_usage_rates WHERE usage_scene <> 1203")
    if mysql:
        # MySQL commits DDL independently. Switch the column and both keys
        # together so an interrupted migration cannot leave half-built indexes.
        key = ", ".join(_SHARED)
        op.execute(
            f"ALTER TABLE {_TABLE} DROP INDEX {_INDEX}, DROP INDEX {_UNIQUE}, "
            f"DROP COLUMN usage_scene, ADD INDEX {_INDEX} ({key}), "
            f"ADD UNIQUE INDEX {_UNIQUE} ({key})"
        )
        return

    with op.batch_alter_table("credit_usage_rates") as batch_op:
        batch_op.drop_index("ix_credit_usage_rates_lookup")
        batch_op.drop_constraint("uq_credit_usage_rates_lookup", type_="unique")
        batch_op.drop_column("usage_scene")
        batch_op.create_index(
            "ix_credit_usage_rates_lookup",
            ["usage_type", "provider", "model", "billing_metric", "effective_from"],
            unique=False,
        )
        batch_op.create_unique_constraint(
            "uq_credit_usage_rates_lookup",
            ["usage_type", "provider", "model", "billing_metric", "effective_from"],
        )


def downgrade() -> None:
    """Restore the former keys and assign retained rows to production."""
    if op.get_bind().dialect.name == "mysql":
        if not _mysql_layout_applied(_LEGACY):
            key = ", ".join(_LEGACY)
            op.execute(
                f"ALTER TABLE {_TABLE} DROP INDEX {_INDEX}, DROP INDEX {_UNIQUE}, "
                f"ADD COLUMN usage_scene SMALLINT NOT NULL DEFAULT 1203 "
                f"COMMENT '{_COMMENT}' AFTER model, ADD INDEX {_INDEX} ({key}), "
                f"ADD UNIQUE INDEX {_UNIQUE} ({key})"
            )
        op.execute(f"ALTER TABLE {_TABLE} ALTER COLUMN usage_scene DROP DEFAULT")
        return

    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_index(_INDEX)
        batch.drop_constraint(_UNIQUE, type_="unique")
        batch.add_column(
            sa.Column(
                "usage_scene",
                sa.SmallInteger(),
                nullable=False,
                server_default=sa.text("1203"),
                comment=_COMMENT,
            )
        )
        batch.create_index(_INDEX, list(_LEGACY))
        batch.create_unique_constraint(_UNIQUE, list(_LEGACY))
    with op.batch_alter_table(_TABLE) as batch:
        batch.alter_column(
            "usage_scene", existing_type=sa.SmallInteger(), server_default=None
        )

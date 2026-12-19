"""Add an empty server default on outline llm_system_prompt for zero-downtime retirement.

Revision ID: 7b3c9e1a4f28
Revises: e4f8a2c6b9d1
Create Date: 2026-12-19 08:10:00.000000

Stage 1 of dropping ``llm_system_prompt`` from ``shifu_draft_outline_items`` and
``shifu_published_outline_items``.

This migration sets a MySQL 8.0 expression default ``DEFAULT ('')`` using
``ALGORITHM=INSTANT`` (metadata-only, no table rebuild) while removing the ORM
mappings in the same release:

- Older processes (including shared-database deployments such as ``sim``) still
  SELECT and INSERT ``llm_system_prompt`` safely because the column remains.
- Newer processes omit ``llm_system_prompt`` on INSERT and succeed even under
  ``STRICT_TRANS_TABLES`` because MySQL supplies ``''``.

Once every deployment sharing the database runs this release or later, Stage 2
can drop the column with ``ALGORITHM=INSTANT`` without mixed-version errors.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "7b3c9e1a4f28"
down_revision = "e4f8a2c6b9d1"
branch_labels = None
depends_on = None

_TABLES = ("shifu_draft_outline_items", "shifu_published_outline_items")


def upgrade() -> None:
    """Set an empty expression default on outline llm_system_prompt."""
    context = op.get_context()
    for table in _TABLES:
        if context.dialect.name == "mysql":
            op.execute(
                f"ALTER TABLE `{table}` "
                "MODIFY COLUMN `llm_system_prompt` TEXT NOT NULL DEFAULT ('') "
                "COMMENT 'LLM system prompt', ALGORITHM=INSTANT"
            )
        else:
            with op.batch_alter_table(table) as batch_op:
                batch_op.alter_column(
                    "llm_system_prompt",
                    existing_type=sa.Text(),
                    nullable=False,
                    server_default=sa.text("''"),
                )


def downgrade() -> None:
    """Remove the server default from outline llm_system_prompt."""
    context = op.get_context()
    for table in reversed(_TABLES):
        if context.dialect.name == "mysql":
            op.execute(
                f"ALTER TABLE `{table}` "
                "MODIFY COLUMN `llm_system_prompt` TEXT NOT NULL "
                "COMMENT 'LLM system prompt', ALGORITHM=INSTANT"
            )
        else:
            with op.batch_alter_table(table) as batch_op:
                batch_op.alter_column(
                    "llm_system_prompt",
                    existing_type=sa.Text(),
                    nullable=False,
                    server_default=None,
                )

"""Drop retired chapter and lesson teaching prompts.

Revision ID: cd0e94cc68b1
Revises: 7b3c9e1a4f28
Create Date: 2026-12-19 06:55:30.359241

Stage 2 of dropping ``llm_system_prompt`` from ``shifu_draft_outline_items`` and
``shifu_published_outline_items``.

Apply only after every deployment sharing the database (including ``sim``) runs
Stage 1 (revision ``7b3c9e1a4f28`` or later), which removed the ORM mappings and
added ``DEFAULT ('')`` on MySQL.

On MySQL 8.0.29+, both ``DROP COLUMN`` and the two-step ``downgrade()``
(``ADD COLUMN`` + ``MODIFY COLUMN ... DEFAULT ('')``) run with
``ALGORITHM=INSTANT`` (metadata-only, no table rebuild). MySQL commits each
ALTER independently, so retries skip completed tables while offline ``--sql``
exports emit every statement.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "cd0e94cc68b1"
down_revision = "7b3c9e1a4f28"
branch_labels = None
depends_on = None

_TABLES = ("shifu_draft_outline_items", "shifu_published_outline_items")


def _has_prompt(table: str) -> bool:
    columns = sa.inspect(op.get_bind()).get_columns(table)
    return any(column["name"] == "llm_system_prompt" for column in columns)


def upgrade() -> None:
    """Remove the teaching override while preserving follow-up context."""
    context = op.get_context()
    for table in _TABLES:
        if context.dialect.name == "mysql":
            if not context.as_sql and not _has_prompt(table):
                continue
            op.execute(
                f"ALTER TABLE `{table}` DROP COLUMN `llm_system_prompt`, "
                "ALGORITHM=INSTANT"
            )
        else:
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_column("llm_system_prompt")


def downgrade() -> None:
    """Restore required text columns with Stage 1 empty defaults."""
    context = op.get_context()
    for table in reversed(_TABLES):
        if context.dialect.name == "mysql":
            if context.as_sql or not _has_prompt(table):
                # MySQL 8.0 cannot combine ADD COLUMN with an expression default
                # under ALGORITHM=INSTANT; split into two instant metadata steps.
                op.execute(
                    f"ALTER TABLE `{table}` ADD COLUMN `llm_system_prompt` "
                    "TEXT NOT NULL COMMENT 'LLM system prompt', ALGORITHM=INSTANT"
                )
            op.execute(
                f"ALTER TABLE `{table}` MODIFY COLUMN `llm_system_prompt` "
                "TEXT NOT NULL DEFAULT ('') COMMENT 'LLM system prompt', "
                "ALGORITHM=INSTANT"
            )
        else:
            op.add_column(
                table,
                sa.Column(
                    "llm_system_prompt",
                    sa.Text(),
                    nullable=False,
                    server_default=sa.text("''"),
                    comment="LLM system prompt",
                ),
            )

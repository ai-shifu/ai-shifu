"""Drop retired chapter and lesson teaching prompts.

Revision ID: cd0e94cc68b1
Revises: 7b3c9e1a4f28
Create Date: 2026-12-19 06:55:30.359241

Stage 2 of dropping ``llm_system_prompt`` from ``shifu_draft_outline_items`` and
``shifu_published_outline_items``.

Apply only after every deployment sharing the database (including ``sim``) runs
Stage 1 (revision ``7b3c9e1a4f28`` or later), which removed the ORM mappings and
added ``DEFAULT ('')`` on MySQL.

On MySQL 8.0.29+, ``DROP COLUMN`` runs with ``ALGORITHM=INSTANT`` (metadata-only,
no table rebuild); older MySQL 8.0 servers (< 8.0.29) fall back to
``ALGORITHM=INPLACE, LOCK=NONE``. On downgrade, MySQL 8.0 cannot combine
``ADD COLUMN`` with an expression default under ``ALGORITHM=INSTANT``, so
MySQL 8.0.29+ splits downgrade into two millisecond instant metadata steps
(pause outline writes or immediately rerun ``downgrade`` if interrupted between
them so strict-mode inserts do not see a column without its default).

MySQL commits each ALTER independently, so retries skip completed tables while
offline ``--sql`` exports emit every statement.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "cd0e94cc68b1"
down_revision = "7b3c9e1a4f28"
branch_labels = None
depends_on = None

_TABLES = ("shifu_draft_outline_items", "shifu_published_outline_items")
_MYSQL_INSTANT_DROP_MIN_VERSION = (8, 0, 29)


def _has_prompt(table: str) -> bool:
    columns = sa.inspect(op.get_bind()).get_columns(table)
    return any(column["name"] == "llm_system_prompt" for column in columns)


def _mysql_supports_instant_drop(context: object) -> bool:
    if getattr(context, "as_sql", False):
        return True
    version_info = getattr(op.get_bind().dialect, "server_version_info", None)
    if not version_info:
        return True
    return tuple(version_info[:3]) >= _MYSQL_INSTANT_DROP_MIN_VERSION


def upgrade() -> None:
    """Remove the teaching override while preserving follow-up context."""
    context = op.get_context()
    for table in _TABLES:
        if context.dialect.name == "mysql":
            if not context.as_sql and not _has_prompt(table):
                continue
            algorithm = (
                "ALGORITHM=INSTANT"
                if _mysql_supports_instant_drop(context)
                else "ALGORITHM=INPLACE, LOCK=NONE"
            )
            op.execute(
                f"ALTER TABLE `{table}` DROP COLUMN `llm_system_prompt`, {algorithm}"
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

"""Drop retired chapter and lesson teaching prompts.

Revision ID: cd0e94cc68b1
Revises: 7b3c9e1a4f28
Create Date: 2026-12-19 06:55:30.359241

Stage 2 of dropping ``llm_system_prompt`` from ``shifu_draft_outline_items`` and
``shifu_published_outline_items``.

Apply only after every deployment sharing the database (including ``sim``) runs
Stage 1 (revision ``7b3c9e1a4f28`` or later), which removed the ORM mappings and
added ``DEFAULT ('')`` on MySQL.

On MySQL 8.0.29+ with instant DDL enabled, ``DROP COLUMN`` and downgrade
``ADD COLUMN`` run with ``ALGORITHM=INSTANT`` (metadata-only, no table rebuild).
On older MySQL 8.0 servers (< 8.0.29) or managed builds that disable instant
DDL (for example AliSQL with ``innodb_instant_ddl_enabled=OFF``), both fall
back to ``ALGORITHM=INPLACE, LOCK=NONE`` so concurrent reads and writes stay
unblocked without silently falling back to ``COPY``.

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


def _mysql_supports_instant_ddl(context: object) -> bool:
    if getattr(context, "as_sql", False):
        return True
    bind = op.get_bind()
    version_info = getattr(bind.dialect, "server_version_info", None)
    if version_info and tuple(version_info[:3]) < _MYSQL_INSTANT_DROP_MIN_VERSION:
        return False
    row = bind.execute(
        sa.text("SHOW VARIABLES LIKE 'innodb_instant_ddl_enabled'")
    ).first()
    return not (row is not None and str(row[1]).strip().upper() == "OFF")


def upgrade() -> None:
    """Remove the teaching override while preserving follow-up context."""
    context = op.get_context()
    for table in _TABLES:
        if context.dialect.name == "mysql":
            if not context.as_sql and not _has_prompt(table):
                continue
            algorithm = (
                "ALGORITHM=INSTANT"
                if _mysql_supports_instant_ddl(context)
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
                # under ALGORITHM=INSTANT; split into ADD + instant default.
                add_algorithm = (
                    "ALGORITHM=INSTANT"
                    if _mysql_supports_instant_ddl(context)
                    else "ALGORITHM=INPLACE, LOCK=NONE"
                )
                op.execute(
                    f"ALTER TABLE `{table}` ADD COLUMN `llm_system_prompt` "
                    f"TEXT NOT NULL COMMENT 'LLM system prompt', {add_algorithm}"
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

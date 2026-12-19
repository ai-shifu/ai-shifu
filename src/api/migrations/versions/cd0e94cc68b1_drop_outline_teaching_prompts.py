"""Drop retired chapter and lesson teaching prompts.

Revision ID: cd0e94cc68b1
Revises: e4f8a2c6b9d1
Create Date: 2026-12-19 06:55:30.359241

Drain older processes before upgrading. They still select these columns,
and the new ORM cannot insert into the old schema (no server defaults).
Downgrade restores empty columns. Recover old values from a database backup.

MySQL commits each ALTER independently. If the second ALTER fails before
Alembic records the revision, a retry must skip the completed table. Offline
SQL exports always emit both statements.
"""

import sqlalchemy as sa
from alembic import op

revision = "cd0e94cc68b1"
down_revision = "e4f8a2c6b9d1"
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
                "ALGORITHM=INPLACE, LOCK=NONE"
            )
        else:
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_column("llm_system_prompt")


def downgrade() -> None:
    """Restore required text columns with empty values for existing rows."""
    context = op.get_context()
    for table in reversed(_TABLES):
        if context.dialect.name == "mysql":
            if not context.as_sql and _has_prompt(table):
                continue
            # MySQL fills existing rows with the implicit empty string for TEXT.
            op.execute(
                f"ALTER TABLE `{table}` ADD COLUMN `llm_system_prompt` "
                "TEXT NOT NULL COMMENT 'LLM system prompt', ALGORITHM=INPLACE, LOCK=NONE"
            )
        else:
            op.add_column(
                table,
                sa.Column(
                    "llm_system_prompt",
                    sa.Text(),
                    nullable=False,
                    server_default="",
                    comment="LLM system prompt",
                ),
            )
            with op.batch_alter_table(table) as batch_op:
                batch_op.alter_column("llm_system_prompt", server_default=None)

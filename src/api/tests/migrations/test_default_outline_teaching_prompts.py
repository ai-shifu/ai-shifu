"""Exercise Stage 1 outline prompt default migration on SQLite and offline MySQL."""

from io import StringIO
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

_TABLES = ("shifu_draft_outline_items", "shifu_published_outline_items")


def _migration() -> object:
    scripts = ScriptDirectory(str(Path(__file__).parents[2] / "migrations"))
    return scripts.get_revision("7b3c9e1a4f28").module


def test_round_trip_adds_empty_default_and_preserves_existing_prompts() -> None:
    migration = _migration()
    engine = sa.create_engine("sqlite://")
    with (
        engine.begin() as connection,
        Operations.context(MigrationContext.configure(connection)),
    ):
        for name in _TABLES:
            table = sa.Table(
                name,
                sa.MetaData(),
                sa.Column("id", sa.Integer, primary_key=True),
                sa.Column("content", sa.Text, nullable=False),
                sa.Column("llm_system_prompt", sa.Text, nullable=False),
            )
            table.create(connection)
            connection.execute(
                table.insert().values(
                    id=1, content="Lesson", llm_system_prompt="Legacy"
                )
            )

        migration.upgrade()
        for name in _TABLES:
            table = sa.Table(name, sa.MetaData(), autoload_with=connection)
            assert not table.c.llm_system_prompt.nullable
            assert table.c.llm_system_prompt.server_default is not None
            connection.execute(table.insert().values(id=2, content="New lesson"))
            rows = connection.execute(
                sa.select(
                    table.c.id, table.c.content, table.c.llm_system_prompt
                ).order_by(table.c.id)
            ).all()
            assert rows == [(1, "Lesson", "Legacy"), (2, "New lesson", "")]

        migration.downgrade()
        for name in _TABLES:
            table = sa.Table(name, sa.MetaData(), autoload_with=connection)
            assert not table.c.llm_system_prompt.nullable
            assert table.c.llm_system_prompt.server_default is None
            rows = connection.execute(
                sa.select(
                    table.c.id, table.c.content, table.c.llm_system_prompt
                ).order_by(table.c.id)
            ).all()
            assert rows == [(1, "Lesson", "Legacy"), (2, "New lesson", "")]
    engine.dispose()


def test_offline_mysql_emits_instant_modify_in_each_direction() -> None:
    migration = _migration()
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="mysql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    sql = output.getvalue()
    assert sql.count("ALTER TABLE") == 4
    assert sql.count("ALGORITHM=INSTANT") == 4
    for table in _TABLES:
        assert (
            f"ALTER TABLE `{table}` MODIFY COLUMN `llm_system_prompt` "
            "TEXT NOT NULL DEFAULT ('') COMMENT 'LLM system prompt', ALGORITHM=INSTANT"
            in sql
        )
        assert (
            f"ALTER TABLE `{table}` MODIFY COLUMN `llm_system_prompt` "
            "TEXT NOT NULL COMMENT 'LLM system prompt', ALGORITHM=INSTANT" in sql
        )

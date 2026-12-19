"""Exercise outline prompt removal against populated draft and published tables."""

from io import StringIO
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

_TABLES = ("shifu_draft_outline_items", "shifu_published_outline_items")


def _migration() -> object:
    scripts = ScriptDirectory(str(Path(__file__).parents[2] / "migrations"))
    return scripts.get_revision("cd0e94cc68b1").module


def test_round_trip_preserves_content_and_restores_empty_prompts() -> None:
    migration = _migration()
    engine = sa.create_engine("sqlite://")
    retained = [
        (1, "", "", "Chapter summary", 5103),
        (2, "chapter", "Lesson script", "Lesson summary", 5101),
    ]
    with (
        engine.begin() as connection,
        Operations.context(MigrationContext.configure(connection)),
    ):
        for name in _TABLES:
            table = sa.Table(
                name,
                sa.MetaData(),
                sa.Column("id", sa.Integer, primary_key=True),
                sa.Column("parent_bid", sa.Text, nullable=False),
                sa.Column("content", sa.Text, nullable=False),
                sa.Column("ask_llm_system_prompt", sa.Text, nullable=False),
                sa.Column("ask_enabled_status", sa.Integer, nullable=False),
                sa.Column(
                    "llm_system_prompt",
                    sa.Text,
                    nullable=False,
                    server_default=sa.text("''"),
                ),
            )
            table.create(connection)
            connection.execute(
                table.insert().values([(*row, "Legacy") for row in retained])
            )

        migration.upgrade()
        for name in _TABLES:
            table = sa.Table(name, sa.MetaData(), autoload_with=connection)
            assert "llm_system_prompt" not in table.c
            assert (
                connection.execute(table.select().order_by(table.c.id)).all()
                == retained
            )

        migration.downgrade()
        for name in _TABLES:
            table = sa.Table(name, sa.MetaData(), autoload_with=connection)
            assert not table.c.llm_system_prompt.nullable
            assert table.c.llm_system_prompt.server_default is not None
            assert connection.execute(table.select().order_by(table.c.id)).all() == [
                (*row, "") for row in retained
            ]
    engine.dispose()


def test_offline_mysql_emits_instant_alters_in_each_direction() -> None:
    migration = _migration()
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="mysql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    sql = output.getvalue()
    assert sql.count("ALTER TABLE") == 6
    assert sql.count("ALGORITHM=INSTANT") == 6
    for table in _TABLES:
        assert (
            f"ALTER TABLE `{table}` DROP COLUMN `llm_system_prompt`, ALGORITHM=INSTANT"
            in sql
        )
        assert (
            f"ALTER TABLE `{table}` ADD COLUMN `llm_system_prompt` "
            "TEXT NOT NULL COMMENT 'LLM system prompt', ALGORITHM=INSTANT" in sql
        )
        assert (
            f"ALTER TABLE `{table}` MODIFY COLUMN `llm_system_prompt` "
            "TEXT NOT NULL DEFAULT ('') COMMENT 'LLM system prompt', ALGORITHM=INSTANT"
            in sql
        )


def test_mysql_pre_8029_falls_back_to_inplace_drop(monkeypatch: object) -> None:
    migration = _migration()
    executed: list[str] = []

    class _FakeResult:
        def first(self) -> None:
            return None

    class _FakeDialect:
        name = "mysql"
        server_version_info = (8, 0, 28)

    class _FakeBind:
        dialect = _FakeDialect()

        def execute(self, _stmt: object) -> _FakeResult:
            return _FakeResult()

    class _FakeContext:
        dialect = _FakeDialect()
        as_sql = False

    monkeypatch.setattr(migration.op, "get_context", _FakeContext)
    monkeypatch.setattr(migration.op, "get_bind", _FakeBind)
    monkeypatch.setattr(migration, "_has_prompt", lambda _table: True)
    monkeypatch.setattr(migration.op, "execute", executed.append)

    migration.upgrade()
    assert executed == [
        "ALTER TABLE `shifu_draft_outline_items` "
        "DROP COLUMN `llm_system_prompt`, ALGORITHM=INPLACE, LOCK=NONE",
        "ALTER TABLE `shifu_published_outline_items` "
        "DROP COLUMN `llm_system_prompt`, ALGORITHM=INPLACE, LOCK=NONE",
    ]


def test_mysql_disabled_instant_ddl_falls_back_to_inplace(
    monkeypatch: object,
) -> None:
    migration = _migration()
    executed: list[str] = []

    class _FakeResult:
        def first(self) -> tuple[str, str]:
            return ("innodb_instant_ddl_enabled", "OFF")

    class _FakeDialect:
        name = "mysql"
        server_version_info = (8, 0, 36)

    class _FakeBind:
        dialect = _FakeDialect()

        def execute(self, _stmt: object) -> _FakeResult:
            return _FakeResult()

    class _FakeContext:
        dialect = _FakeDialect()
        as_sql = False

    monkeypatch.setattr(migration.op, "get_context", _FakeContext)
    monkeypatch.setattr(migration.op, "get_bind", _FakeBind)
    monkeypatch.setattr(migration, "_has_prompt", lambda _table: True)
    monkeypatch.setattr(migration.op, "execute", executed.append)

    migration.upgrade()
    assert executed == [
        "ALTER TABLE `shifu_draft_outline_items` "
        "DROP COLUMN `llm_system_prompt`, ALGORITHM=INPLACE, LOCK=NONE",
        "ALTER TABLE `shifu_published_outline_items` "
        "DROP COLUMN `llm_system_prompt`, ALGORITHM=INPLACE, LOCK=NONE",
    ]

    executed.clear()
    monkeypatch.setattr(migration, "_has_prompt", lambda _table: False)
    migration.downgrade()
    assert executed == [
        "ALTER TABLE `shifu_published_outline_items` "
        "ADD COLUMN `llm_system_prompt` TEXT NOT NULL "
        "COMMENT 'LLM system prompt', ALGORITHM=INPLACE, LOCK=NONE",
        "ALTER TABLE `shifu_published_outline_items` "
        "MODIFY COLUMN `llm_system_prompt` TEXT NOT NULL DEFAULT ('') "
        "COMMENT 'LLM system prompt', ALGORITHM=INSTANT",
        "ALTER TABLE `shifu_draft_outline_items` "
        "ADD COLUMN `llm_system_prompt` TEXT NOT NULL "
        "COMMENT 'LLM system prompt', ALGORITHM=INPLACE, LOCK=NONE",
        "ALTER TABLE `shifu_draft_outline_items` "
        "MODIFY COLUMN `llm_system_prompt` TEXT NOT NULL DEFAULT ('') "
        "COMMENT 'LLM system prompt', ALGORITHM=INSTANT",
    ]

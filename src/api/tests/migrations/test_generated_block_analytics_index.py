"""Check the access path for per-lesson question and unique learner counts."""

from datetime import datetime
from io import StringIO
from pathlib import Path
from types import ModuleType

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from flaskr.service.creator_analytics.dsl import parse_dsl
from flaskr.service.creator_analytics.sql_builder import build_statement
from flaskr.service.learn.models import LearnGeneratedBlock
from sqlalchemy import create_engine, inspect, select

_INDEX = "ix_learn_generated_blocks_analytics"
_COLUMNS = (
    "shifu_bid",
    "deleted",
    "status",
    "type",
    "created_at",
    "outline_item_bid",
    "user_bid",
    "role",
)


def _migration() -> ModuleType:
    scripts = ScriptDirectory(str(Path(__file__).parents[2] / "migrations"))
    return scripts.get_revision("e728d6ac21df").module


def test_model_covers_lesson_counts_in_the_requested_date_range() -> None:
    table = LearnGeneratedBlock.__table__
    indexes = {index.name: index for index in table.indexes}
    assert _INDEX in indexes
    assert tuple(indexes[_INDEX].columns.keys()) == _COLUMNS
    assert not indexes[_INDEX].unique
    dsl = parse_dsl(
        {
            "shifu_bid": "course",
            "table": table.name,
            "select": ["outline_item_bid"],
            "where": [
                {"field": "type", "op": "=", "value": 321},
                {"field": "created_at", "op": ">=", "value": "2026-01-01"},
                {"field": "created_at", "op": "<=", "value": "2026-04-01"},
            ],
            "group_by": ["outline_item_bid"],
            "aggregate": [
                {"fn": "count", "alias": "asks"},
                {"fn": "count_distinct", "field": "user_bid", "alias": "askers"},
            ],
            "limit": 200,
        },
        limit_max=1000,
    )
    engine = create_engine("sqlite://")
    statement = build_statement(dsl, "sqlite")
    sql = statement.compile(
        dialect=engine.dialect, compile_kwargs={"literal_binds": True}
    )
    with engine.begin() as conn:
        table.create(conn)
        question = table.insert().values(
            shifu_bid="course",
            outline_item_bid="lesson",
            type=321,
            role=2,
            status=1,
            created_at=datetime(2026, 2, 1),
        )
        conn.execute(question, [{"user_bid": u} for u in ("a", "a", "b")])
        conn.execute(question.values(user_bid="a", outline_item_bid="other"))
        conn.execute(question.values(user_bid="c", created_at=datetime(2025, 12, 1)))
        conn.execute(question.values(user_bid="d", created_at=datetime(2026, 5, 1)))
        conn.execute(question.values(user_bid="e", status=0))
        conn.execute(question.values(user_bid="f", deleted=1))
        conn.execute(question.values(user_bid="g", type=322))
        conn.execute(question.values(user_bid="h", shifu_bid="another"))
        assert sorted(conn.execute(statement)) == [("lesson", 3, 2), ("other", 1, 1)]
        plan = conn.exec_driver_sql(f"EXPLAIN QUERY PLAN {sql}").all()
        assert any(
            f"USING COVERING INDEX {_INDEX}" in detail and "created_at>" in detail
            for *_, detail in plan
        ), plan


def test_upgrade_and_downgrade_preserve_repeated_questions_and_other_indexes() -> None:
    table = LearnGeneratedBlock.__table__
    index = next(i for i in table.indexes if i.name == _INDEX)
    migration = _migration()
    engine = create_engine("sqlite://")
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        table.create(conn)
        index.drop(conn)
        original = inspect(conn).get_indexes(table.name)
        question = table.insert().values(
            shifu_bid="course",
            outline_item_bid="lesson",
            user_bid="learner",
            type=321,
            role=2,
            status=1,
            created_at=datetime(2026, 2, 1),
        )
        conn.execute(question.values(generated_block_bid="first"))
        migration.upgrade()
        indexes = {i["name"]: i for i in inspect(conn).get_indexes(table.name)}
        assert tuple(indexes[_INDEX]["column_names"]) == _COLUMNS
        assert not indexes[_INDEX]["unique"]
        conn.execute(question.values(generated_block_bid="second"))
        conn.execute(
            table.update()
            .where(table.c.generated_block_bid == "first")
            .values(status=0)
        )
        migration.downgrade()
        assert inspect(conn).get_indexes(table.name) == original
        rows = conn.execute(
            select(table.c.generated_block_bid, table.c.status).order_by(table.c.id)
        ).all()
        assert rows == [("first", 0), ("second", 1)]


def test_mysql_requires_online_index_changes_in_both_directions() -> None:
    migration = _migration()
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="mysql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    columns = ", ".join(f"`{column}`" for column in _COLUMNS)
    ddl = output.getvalue()
    assert (
        f"ALTER TABLE `learn_generated_blocks` ADD INDEX `{_INDEX}` ({columns}), "
        "ALGORITHM=INPLACE, LOCK=NONE"
    ) in ddl
    assert (
        f"ALTER TABLE `learn_generated_blocks` DROP INDEX `{_INDEX}`, "
        "ALGORITHM=INPLACE, LOCK=NONE"
    ) in ddl

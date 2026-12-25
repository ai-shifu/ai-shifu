"""Protect the access paths for creator reports without changing write contracts."""

from datetime import datetime
from io import StringIO
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from flaskr.service.billing.models import CreditLedgerEntry
from flaskr.service.creator_analytics.dsl import parse_dsl
from flaskr.service.creator_analytics.sql_builder import build_statement
from flaskr.service.learn.models import LearnGeneratedBlock, LearnProgressRecord
from flaskr.service.order.models import Order
from flaskr.service.profile.models import VariableValue
from sqlalchemy import Insert, Table, create_engine, inspect, select

_INDEXES = (
    (
        LearnGeneratedBlock.__table__,
        "ix_learn_generated_blocks_analytics",
        (
            "shifu_bid",
            "deleted",
            "status",
            "type",
            "created_at",
            "outline_item_bid",
            "user_bid",
            "role",
        ),
    ),
    (
        LearnProgressRecord.__table__,
        "ix_learn_progress_records_analytics",
        (
            "shifu_bid",
            "deleted",
            "status",
            "created_at",
            "user_bid",
            "outline_item_bid",
        ),
    ),
    (
        Order.__table__,
        "ix_order_orders_analytics",
        (
            "shifu_bid",
            "deleted",
            "status",
            "created_at",
            "payment_channel",
            "paid_price",
        ),
    ),
    (
        VariableValue.__table__,
        "ix_var_variable_values_analytics",
        ("shifu_bid", "deleted", "variable_bid", "user_bid"),
    ),
)


def _migration() -> ModuleType:
    scripts = ScriptDirectory(str(Path(__file__).parents[2] / "migrations"))
    return scripts.get_revision("90d978906df5").module


@pytest.mark.parametrize(("table", "name", "columns"), _INDEXES)
def test_model_covers_creator_aggregate(
    table: Table, name: str, columns: tuple[str, ...]
) -> None:
    indexes = {index.name: index for index in table.indexes}
    assert name in indexes
    assert tuple(indexes[name].columns.keys()) == columns
    assert not indexes[name].unique


def test_credit_ledger_reuses_existing_source_lookup_index() -> None:
    indexes = {index.name: index for index in CreditLedgerEntry.__table__.indexes}
    assert "ix_credit_ledger_entries_source_type_source_bid" in indexes
    assert "ix_credit_ledger_entries_usage_totals" not in indexes


@pytest.mark.parametrize(
    ("table", "dimension", "index", "expect_created_at_range"),
    [
        (
            LearnProgressRecord.__table__,
            "status",
            "ix_learn_progress_records_analytics",
            False,
        ),
        (Order.__table__, "payment_channel", "ix_order_orders_analytics", True),
        (
            VariableValue.__table__,
            "variable_bid",
            "ix_var_variable_values_analytics",
            False,
        ),
    ],
)
def test_dsl_reports_can_use_covering_indexes(
    table: Table,
    dimension: str,
    index: str,
    expect_created_at_range: bool,
) -> None:
    filters = []
    if table is not VariableValue.__table__:
        filters.append({"field": "created_at", "op": ">=", "value": "2026-01-01"})
    aggregates = [{"fn": "count_distinct", "field": "user_bid", "alias": "learners"}]
    if table is Order.__table__:
        filters.append({"field": "status", "op": "=", "value": 502})
        aggregates = [
            {"fn": "count", "alias": "orders"},
            {"fn": "sum", "field": "paid_price", "alias": "revenue"},
        ]
    query = parse_dsl(
        {
            "shifu_bid": "course",
            "table": table.name,
            "where": filters,
            "select": [dimension],
            "group_by": [dimension],
            "aggregate": aggregates,
            "limit": 100,
        },
        limit_max=1000,
    )
    engine = create_engine("sqlite://")
    sql = build_statement(query, "sqlite").compile(
        dialect=engine.dialect, compile_kwargs={"literal_binds": True}
    )
    with engine.begin() as conn:
        table.create(conn)
        plan = conn.exec_driver_sql(f"EXPLAIN QUERY PLAN {sql}").all()
        assert any(
            f"USING COVERING INDEX {index}" in row[-1]
            and (not expect_created_at_range or "created_at>" in row[-1])
            for row in plan
        ), plan


def test_model_covers_lesson_counts_in_the_requested_date_range() -> None:
    table = LearnGeneratedBlock.__table__
    index = "ix_learn_generated_blocks_analytics"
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
            f"USING COVERING INDEX {index}" in detail and "created_at>" in detail
            for *_, detail in plan
        ), plan


def _write(table: Table, row_id: int) -> Insert:
    statement = table.insert().values(id=row_id, created_at=datetime(2026, 1, 1))
    if table is LearnGeneratedBlock.__table__:
        return statement.values(
            shifu_bid="course",
            outline_item_bid="lesson",
            user_bid="learner",
            generated_block_bid=f"question-{row_id}",
            type=321,
            role=2,
            status=1,
        )
    return statement.values(shifu_bid="course", user_bid="learner")


def test_migration_preserves_existing_indexes_and_repeated_writes() -> None:
    migration = _migration()
    engine = create_engine("sqlite://")
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        original = {}
        for table, name, _ in _INDEXES:
            table.create(conn)
            next(index for index in table.indexes if index.name == name).drop(conn)
            original[table] = inspect(conn).get_indexes(table.name)
            conn.execute(_write(table, 1))

        migration.upgrade()
        for table, name, columns in _INDEXES:
            indexes = {i["name"]: i for i in inspect(conn).get_indexes(table.name)}
            assert tuple(indexes[name]["column_names"]) == columns
            assert not indexes[name]["unique"]
            conn.execute(_write(table, 2))
            conn.execute(table.update().where(table.c.id == 1).values(deleted=1))

        blocks = LearnGeneratedBlock.__table__
        conn.execute(blocks.update().where(blocks.c.id == 1).values(status=0))
        migration.downgrade()
        assert conn.execute(
            select(blocks.c.generated_block_bid, blocks.c.status).order_by(blocks.c.id)
        ).all() == [("question-1", 0), ("question-2", 1)]
        for table, _, _ in _INDEXES:
            assert inspect(conn).get_indexes(table.name) == original[table]
            rows = conn.execute(
                select(table.c.id, table.c.deleted).order_by(table.c.id)
            )
            assert rows.all() == [(1, 1), (2, 0)]


def test_offline_mysql_uses_only_online_index_ddl() -> None:
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="mysql", opts={"as_sql": True, "output_buffer": output}
    )
    migration = _migration()
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    expected = []
    for table, name, columns in _INDEXES:
        keys = ", ".join(f"`{key}`" for key in columns)
        expected.append(
            f"ALTER TABLE `{table.name}` ADD INDEX `{name}` ({keys}), "
            "ALGORITHM=INPLACE, LOCK=NONE;"
        )
    for table, name, _ in reversed(_INDEXES):
        expected.append(
            f"ALTER TABLE `{table.name}` DROP INDEX `{name}`, ALGORITHM=INPLACE, LOCK=NONE;"
        )
    assert output.getvalue().split() == " ".join(expected).split()

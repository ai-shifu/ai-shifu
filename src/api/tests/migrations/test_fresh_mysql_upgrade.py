"""Verify a fresh MySQL database upgrades to the single Alembic head."""

import os
import re
import subprocess
import sys
import textwrap
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import (
    BIGINT,
    Column,
    MetaData,
    Table,
    create_engine,
    inspect,
    select,
    text,
)
from sqlalchemy.dialects.mysql import TEXT
from sqlalchemy.engine import make_url

API_ROOT = Path(__file__).resolve().parents[2]
SMOKE_FLAG = "RUN_MYSQL_MIGRATION_SMOKE"
MYSQL_URI_ENV = "TEST_SQLALCHEMY_DATABASE_URI"


def _get_expected_head() -> str:
    config = Config(str(API_ROOT / "migrations" / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head()


def test_alembic_migrations_have_single_head() -> None:
    config = Config(str(API_ROOT / "migrations" / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    heads = ScriptDirectory.from_config(config).get_heads()

    assert len(heads) == 1


@pytest.mark.parametrize(
    ("direction", "start", "end", "actions"),
    [
        (
            "upgrade",
            "85f01d003eae",
            "4d717f6a35dc",
            (
                "ADD COLUMN dictation_enabled SMALLINT NOT NULL DEFAULT '0'",
                "ADD COLUMN dictation_model_slot VARCHAR(9) NOT NULL DEFAULT '1'",
                "DROP COLUMN dictation_model;",
            ),
        ),
        (
            "downgrade",
            "4d717f6a35dc",
            "85f01d003eae",
            (
                "ADD COLUMN dictation_model VARCHAR(64) NOT NULL DEFAULT ''",
                "DROP COLUMN dictation_model_slot;",
                "DROP COLUMN dictation_enabled;",
            ),
        ),
        (
            "upgrade",
            "a3fd32111965",
            "57f101ad3509",
            ("DROP COLUMN dictation_model_slot;",),
        ),
        (
            "downgrade",
            "57f101ad3509",
            "a3fd32111965",
            ("ADD COLUMN dictation_model_slot VARCHAR(9) NOT NULL DEFAULT '1'",),
        ),
        (
            "upgrade",
            "57f101ad3509",
            "645e9e48db55",
            ("DROP COLUMN dictation_enabled;",),
        ),
        (
            "downgrade",
            "645e9e48db55",
            "57f101ad3509",
            ("ADD COLUMN dictation_enabled SMALLINT NOT NULL DEFAULT '0'",),
        ),
    ],
)
def test_course_dictation_offline_mysql_sql(
    direction: str, start: str, end: str, actions: tuple[str, ...]
) -> None:
    script = (
        _migration_subprocess_script()
        .replace(
            "from flask_migrate import upgrade",
            f"from flask_migrate import {direction}",
        )
        .replace(
            'upgrade("migrations")',
            f'{direction}("migrations", "{start}:{end}", sql=True)',
        )
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=API_ROOT,
        check=False,
        env={
            **os.environ,
            "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://offline:offline@127.0.0.1:9/offline",
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    sql = re.sub(r" COMMENT '[^']*'", "", result.stdout)
    assert sql.count("ALTER TABLE shifu_") == 2 * len(actions)
    for table in ("shifu_draft_shifus", "shifu_published_shifus"):
        for action in actions:
            assert f"ALTER TABLE {table} {action}" in sql
    assert f"SET version_num='{end}'" in sql


def test_mysql_creator_indexes_recover_after_partial_ddl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resume either direction, guard lock waits, and reject conflicting indexes."""
    from flaskr.service.learn.models import LearnGeneratedBlock, LearnProgressRecord
    from flaskr.service.order.models import Order
    from flaskr.service.profile.models import VariableValue

    base_uri = _get_base_mysql_uri()
    scripts = ScriptDirectory(str(API_ROOT / "migrations"))
    migration = scripts.get_revision("90d978906df5").module
    targets = {
        LearnGeneratedBlock: "ix_learn_generated_blocks_analytics",
        LearnProgressRecord: "ix_learn_progress_records_analytics",
        Order: "ix_order_orders_analytics",
        VariableValue: "ix_var_variable_values_analytics",
    }
    temp_uri, database_name = _create_temp_database(base_uri)
    engine = create_engine(temp_uri)
    try:
        with (
            engine.begin() as conn,
            Operations.context(MigrationContext.configure(conn)),
        ):
            for model in targets:
                model.__table__.create(conn)

            def current_indexes() -> dict:
                return {
                    model.__tablename__: inspect(conn).get_indexes(model.__tablename__)
                    for model in targets
                }

            conn.exec_driver_sql("SET SESSION lock_wait_timeout = 37")
            with migration._mysql_ddl_guard():
                assert (
                    conn.exec_driver_sql(
                        "SELECT @@SESSION.lock_wait_timeout"
                    ).scalar_one()
                    == 10
                )
            assert (
                conn.exec_driver_sql("SELECT @@SESSION.lock_wait_timeout").scalar_one()
                == 37
            )
            conn.exec_driver_sql("SET SESSION lock_wait_timeout = 3")
            with migration._mysql_ddl_guard():
                assert (
                    conn.exec_driver_sql(
                        "SELECT @@SESSION.lock_wait_timeout"
                    ).scalar_one()
                    == 3
                )
            assert (
                conn.exec_driver_sql("SELECT @@SESSION.lock_wait_timeout").scalar_one()
                == 3
            )
            conn.exec_driver_sql("SET SESSION lock_wait_timeout = 37")
            expected = current_indexes()
            # Simulate interruption after the first two online builds.
            conn.exec_driver_sql("DROP INDEX ix_order_orders_analytics ON order_orders")
            conn.exec_driver_sql(
                "DROP INDEX ix_var_variable_values_analytics ON var_variable_values"
            )
            migration.upgrade()
            migration.upgrade()
            assert current_indexes() == expected
            assert (
                conn.exec_driver_sql("SELECT @@SESSION.lock_wait_timeout").scalar_one()
                == 37
            )

            conn.exec_driver_sql(
                "DROP INDEX ix_var_variable_values_analytics ON var_variable_values"
            )
            migration.downgrade()
            migration.downgrade()
            for model, name in targets.items():
                table = model.__tablename__
                assert inspect(conn).get_indexes(table) == [
                    index for index in expected[table] if index["name"] != name
                ]
            assert (
                conn.exec_driver_sql("SELECT @@SESSION.lock_wait_timeout").scalar_one()
                == 37
            )

            # A concurrent migrator holding the database-scoped advisory lock
            # must prevent overlapping DDL runs.
            lock_name = migration._mysql_advisory_lock_name(conn)
            with engine.connect() as holder:
                assert (
                    holder.execute(
                        text("SELECT GET_LOCK(:name, 5)"), {"name": lock_name}
                    ).scalar_one()
                    == 1
                )
                try:
                    monkeypatch.setattr(
                        migration, "_MYSQL_ADVISORY_LOCK_TIMEOUT_SECONDS", 0
                    )
                    with pytest.raises(RuntimeError, match="migration lock"):
                        migration.upgrade()
                finally:
                    holder.execute(
                        text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name}
                    )
            monkeypatch.setattr(migration, "_MYSQL_ADVISORY_LOCK_TIMEOUT_SECONDS", 300)

            # The last index in each direction conflicts. MySQL must not
            # commit changes to the other three before detecting it.
            migration.upgrade()
            conn.exec_driver_sql(
                "DROP INDEX ix_learn_generated_blocks_analytics ON learn_generated_blocks"
            )
            conn.exec_driver_sql(
                "CREATE INDEX ix_learn_generated_blocks_analytics "
                "ON learn_generated_blocks (shifu_bid(8), deleted, status, type, "
                "created_at, outline_item_bid, user_bid, role)"
            )
            before = current_indexes()
            with pytest.raises(
                RuntimeError, match="ix_learn_generated_blocks_analytics"
            ):
                migration.downgrade()
            assert current_indexes() == before

            conn.exec_driver_sql(
                "DROP INDEX ix_learn_generated_blocks_analytics ON learn_generated_blocks"
            )
            migration.downgrade()
            conn.exec_driver_sql(
                "CREATE INDEX ix_var_variable_values_analytics "
                "ON var_variable_values (shifu_bid(8), deleted, variable_bid, user_bid)"
            )
            before = current_indexes()
            with pytest.raises(RuntimeError, match="ix_var_variable_values_analytics"):
                migration.upgrade()
            assert current_indexes() == before
    finally:
        engine.dispose()
        _drop_temp_database(base_uri, database_name)


def test_mysql_creator_analytics_plans_select_covering_indexes_and_direct_ledger_join() -> (
    None
):
    """Verify MySQL selects the new covering indexes and avoids global ledger scans."""
    from datetime import datetime, timedelta

    from flaskr.service.billing.models import CreditLedgerEntry
    from flaskr.service.learn.models import LearnGeneratedBlock, LearnProgressRecord
    from flaskr.service.metering.models import BillUsageRecord
    from flaskr.service.order.models import Order
    from flaskr.service.profile.models import VariableValue

    base_uri = _get_base_mysql_uri()
    temp_uri, database_name = _create_temp_database(base_uri)
    engine = create_engine(temp_uri)
    try:
        with engine.begin() as conn:
            for model in (
                LearnGeneratedBlock,
                LearnProgressRecord,
                Order,
                VariableValue,
                BillUsageRecord,
                CreditLedgerEntry,
            ):
                model.__table__.create(conn)

            now = datetime(2026, 12, 1)
            conn.execute(
                LearnGeneratedBlock.__table__.insert(),
                [
                    {
                        "generated_block_bid": f"gb-{course}-{idx}",
                        "progress_record_bid": f"pr-{course}-{idx}",
                        "user_bid": f"u-{idx % 100}",
                        "block_bid": f"b-{idx % 20}",
                        "outline_item_bid": f"l-{idx % 10}",
                        "shifu_bid": f"course-{course}",
                        "type": 321 if idx % 5 == 0 else 301,
                        "role": 2 if idx % 5 == 0 else 1,
                        "generated_content": "q",
                        "position": idx % 10,
                        "block_content_conf": "",
                        "generation_prompt": "",
                        "liked": 0,
                        "deleted": 0,
                        "status": 1,
                        "created_at": now - timedelta(days=idx % 90),
                        "updated_at": now - timedelta(days=idx % 90),
                    }
                    for course in range(8)
                    for idx in range(400)
                ],
            )
            conn.execute(
                LearnProgressRecord.__table__.insert(),
                [
                    {
                        "progress_record_bid": f"pr-{course}-{idx}",
                        "shifu_bid": f"course-{course}",
                        "outline_item_bid": f"l-{idx % 10}",
                        "user_bid": f"u-{idx % 100}",
                        "outline_item_updated": 0,
                        "status": 602 if idx % 2 == 0 else 603,
                        "block_position": 0,
                        "deleted": 0,
                        "created_at": now - timedelta(days=idx % 90),
                        "updated_at": now - timedelta(days=idx % 90),
                    }
                    for course in range(8)
                    for idx in range(400)
                ],
            )
            channels = ("pingxx", "stripe", "manual", "wechat", "alipay")
            conn.execute(
                Order.__table__.insert(),
                [
                    {
                        "order_bid": f"ord-{course}-{idx}",
                        "shifu_bid": f"course-{course}",
                        "user_bid": f"u-{idx % 100}",
                        "creator_bid": f"creator-{course}",
                        "payment_creator_bid": f"creator-{course}",
                        "payment_integration_bid": "",
                        "payable_price": 99,
                        "paid_price": 99,
                        "payment_channel": channels[idx % len(channels)],
                        "granted_by_user_bid": "",
                        "status": 502 if idx % 4 != 0 else 501,
                        "deleted": 0,
                        "created_at": now - timedelta(days=idx % 180),
                        "updated_at": now - timedelta(days=idx % 180),
                    }
                    for course in range(8)
                    for idx in range(400)
                ],
            )
            conn.execute(
                VariableValue.__table__.insert(),
                [
                    {
                        "variable_value_bid": f"vv-{course}-{idx}",
                        "variable_bid": f"var-{idx % 12}",
                        "shifu_bid": f"course-{course}",
                        "user_bid": f"u-{idx % 100}",
                        "key": f"k-{idx % 12}",
                        "value": "val",
                        "deleted": 0,
                        "created_at": now - timedelta(days=idx % 90),
                        "updated_at": now - timedelta(days=idx % 90),
                    }
                    for course in range(8)
                    for idx in range(400)
                ],
            )
            conn.execute(
                BillUsageRecord.__table__.insert(),
                [
                    {
                        "usage_bid": f"use-{course}-{idx}",
                        "parent_usage_bid": "",
                        "user_bid": f"u-{idx % 50}",
                        "shifu_bid": f"course-{course}",
                        "outline_item_bid": f"l-{idx % 5}",
                        "progress_record_bid": "",
                        "generated_block_bid": "",
                        "audio_bid": "",
                        "request_id": "",
                        "trace_id": "",
                        "usage_type": 1101 if idx % 3 else 1102,
                        "record_level": 0,
                        "usage_scene": 1203,
                        "provider": "openai",
                        "model": "gpt-4o-mini",
                        "is_stream": 0,
                        "input": 10,
                        "input_cache": 0,
                        "output": 10,
                        "total": 20,
                        "word_count": 0,
                        "duration_ms": 0,
                        "latency_ms": 0,
                        "segment_index": 0,
                        "segment_count": 0,
                        "billable": 1,
                        "status": 0,
                        "error_message": "",
                        "extra": {"learning_mode": "read"} if idx % 3 else {},
                        "deleted": 0,
                        "created_at": now - timedelta(days=idx % 30),
                        "updated_at": now - timedelta(days=idx % 30),
                    }
                    for course in range(10)
                    for idx in range(200)
                ],
            )
            conn.execute(
                CreditLedgerEntry.__table__.insert(),
                [
                    {
                        "ledger_bid": f"led-{course}-{idx}",
                        "creator_bid": f"creator-{course}",
                        "wallet_bid": f"w-{course}",
                        "wallet_bucket_bid": f"wb-{course}",
                        "entry_type": 7402,
                        "source_type": 7414,
                        "source_bid": f"use-{course}-{idx}",
                        "idempotency_key": f"ik-{course}-{idx}",
                        "amount": -1.5,
                        "balance_after": 0,
                        "deleted": 0,
                        "created_at": now - timedelta(days=idx % 30),
                        "updated_at": now - timedelta(days=idx % 30),
                    }
                    for course in range(10)
                    for idx in range(200)
                ],
            )

        with engine.begin() as conn:
            conn.exec_driver_sql(
                "ANALYZE TABLE learn_generated_blocks, learn_progress_records, "
                "order_orders, var_variable_values, bill_usage, credit_ledger_entries"
            )
            plan_checks = (
                (
                    "SELECT outline_item_bid, COUNT(*), COUNT(DISTINCT user_bid) "
                    "FROM learn_generated_blocks "
                    "WHERE shifu_bid='course-1' AND deleted=0 AND status=1 AND type=321 "
                    "AND created_at >= '2026-11-24' GROUP BY outline_item_bid",
                    "ix_learn_generated_blocks_analytics",
                ),
                (
                    "SELECT status, COUNT(DISTINCT user_bid) "
                    "FROM learn_progress_records "
                    "WHERE shifu_bid='course-1' AND deleted=0 AND created_at >= '2026-11-24' "
                    "GROUP BY status",
                    "ix_learn_progress_records_analytics",
                ),
                (
                    "SELECT payment_channel, COUNT(*), SUM(paid_price) "
                    "FROM order_orders "
                    "WHERE shifu_bid='course-1' AND deleted=0 AND status=502 "
                    "AND created_at >= '2026-11-24' GROUP BY payment_channel",
                    "ix_order_orders_analytics",
                ),
                (
                    "SELECT variable_bid, COUNT(DISTINCT user_bid) "
                    "FROM var_variable_values "
                    "WHERE shifu_bid='course-1' AND deleted=0 GROUP BY variable_bid",
                    "ix_var_variable_values_analytics",
                ),
            )
            for query, expected_index in plan_checks:
                rows = conn.exec_driver_sql(f"EXPLAIN {query}").mappings().all()
                assert rows[0]["key"] == expected_index, (query, rows)
                assert "Using index" in str(rows[0]["Extra"]), (query, rows)

            ledger_plan = (
                conn.exec_driver_sql(
                    "EXPLAIN SELECT "
                    "CASE WHEN b.usage_type = 1102 THEN 'listen' ELSE 'read' END AS lm, "
                    "COUNT(DISTINCT b.user_bid), "
                    "COALESCE(SUM(COALESCE(ABS(l.amount), 0)), 0) "
                    "FROM bill_usage b "
                    "LEFT JOIN credit_ledger_entries l "
                    "  ON l.source_type = 7414 "
                    "  AND l.source_bid = b.usage_bid "
                    "  AND l.entry_type = 7402 "
                    "  AND l.deleted = 0 "
                    "WHERE b.shifu_bid = 'course-1' AND b.deleted = 0 "
                    "  AND b.billable = 1 AND b.status = 0 AND b.record_level = 0 "
                    "  AND b.usage_scene = 1203 AND b.usage_type IN (1101, 1102) "
                    "GROUP BY lm"
                )
                .mappings()
                .all()
            )
            by_table = {row["table"]: row for row in ledger_plan}
            assert (
                by_table["l"]["key"]
                == "ix_credit_ledger_entries_source_type_source_bid"
            ), ledger_plan
            assert by_table["l"]["type"] == "ref", ledger_plan
    finally:
        engine.dispose()
        _drop_temp_database(base_uri, database_name)


def _get_base_mysql_uri() -> str:
    if os.getenv(SMOKE_FLAG) != "1":
        pytest.skip(f"Set {SMOKE_FLAG}=1 to run the fresh-MySQL migration smoke test.")

    base_uri = os.getenv(MYSQL_URI_ENV)
    if not base_uri:
        pytest.skip(f"Set {MYSQL_URI_ENV} to a MySQL admin DSN to run this smoke test.")

    url = make_url(base_uri)
    if not url.drivername.startswith("mysql"):
        pytest.skip(f"{MYSQL_URI_ENV} must use a MySQL driver.")

    return base_uri


def _create_temp_database(base_uri: str) -> tuple[str, str]:
    base_url = make_url(base_uri)
    admin_url = base_url.set(database="mysql")
    database_name = f"ai_shifu_migration_smoke_{uuid.uuid4().hex[:12]}"
    temp_url = base_url.set(database=database_name)

    admin_engine = create_engine(
        admin_url.render_as_string(hide_password=False), isolation_level="AUTOCOMMIT"
    )
    with admin_engine.connect() as conn:
        conn.execute(
            text(
                f"CREATE DATABASE `{database_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        )
    admin_engine.dispose()

    return temp_url.render_as_string(hide_password=False), database_name


def _drop_temp_database(base_uri: str, database_name: str) -> None:
    admin_url = make_url(base_uri).set(database="mysql")
    admin_engine = create_engine(
        admin_url.render_as_string(hide_password=False), isolation_level="AUTOCOMMIT"
    )
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS `{database_name}`"))
    admin_engine.dispose()


def _migration_subprocess_script() -> str:
    return textwrap.dedent(
        """
        import os

        os.environ["SKIP_LOAD_DOTENV"] = "1"
        os.environ["SKIP_APP_AUTOCREATE"] = "1"
        os.environ["SECRET_KEY"] = "mysql-migration-smoke"
        os.environ["LLM_MODEL_1_NAME"] = "Test model"
        os.environ["LLM_MODEL_1_ID"] = "openai/gpt-4o-mini"
        os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
        os.environ["OPENAI_API_KEY"] = "test-key"
        os.environ["SAAS_DB_URI"] = os.environ["SQLALCHEMY_DATABASE_URI"]
        os.environ["ADMIN_DB_URI"] = os.environ["SQLALCHEMY_DATABASE_URI"]
        os.environ["REDIS_HOST"] = ""
        os.environ["REDIS_PORT"] = ""

        from app import create_app
        from flask_migrate import upgrade

        app = create_app()
        with app.app_context():
            upgrade("migrations")
        """
    )


def test_fresh_mysql_upgrade_reaches_head() -> None:
    base_uri = _get_base_mysql_uri()
    temp_uri, database_name = _create_temp_database(base_uri)
    expected_head = _get_expected_head()

    env = os.environ.copy()
    env["SQLALCHEMY_DATABASE_URI"] = temp_uri

    try:
        result = subprocess.run(
            [sys.executable, "-c", _migration_subprocess_script()],
            cwd=API_ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0, (
            "Fresh MySQL migration smoke test failed.\n"
            f"STDOUT:\n{result.stdout}\n"
            f"STDERR:\n{result.stderr}"
        )

        engine = create_engine(temp_uri)
        with engine.connect() as conn:
            current_head = conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert "payment_creator_bid" in {
            column["name"] for column in inspector.get_columns("order_orders")
        }
        assert "ix_order_orders_analytics" in {
            index["name"] for index in inspector.get_indexes("order_orders")
        }
        for table in ("shifu_draft_outline_items", "shifu_published_outline_items"):
            columns = {column["name"] for column in inspector.get_columns(table)}
            assert {"content", "ask_llm_system_prompt", "ask_enabled_status"} <= columns
            assert columns.isdisjoint(
                {
                    "llm_system_prompt",
                    "llm",
                    "llm_temperature",
                    "ask_llm",
                    "ask_llm_temperature",
                }
            )
        user_columns = {
            column["name"]: column for column in inspector.get_columns("user_users")
        }
        variable_value_indexes = {
            index["name"]: tuple(index["column_names"])
            for index in inspector.get_indexes("var_variable_values")
        }
        provider_price_indexes = {
            index["name"]: tuple(index["column_names"])
            for index in inspector.get_indexes("bill_product_provider_prices")
        }
        provider_price_unique_constraints = {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints(
                "bill_product_provider_prices"
            )
        }
        engine.dispose()

        assert current_head == expected_head
        assert {
            "sys_configs",
            "user_users",
            "var_variables",
            "learn_lesson_feedbacks",
            "bill_product_provider_prices",
        }.issubset(tables)
        assert variable_value_indexes["ix_var_variable_values_user_bid_shifu_bid"] == (
            "user_bid",
            "shifu_bid",
        )
        assert type(user_columns["avatar"]["type"]) is TEXT
        assert provider_price_indexes[
            "ix_bill_product_provider_prices_product_status"
        ] == ("product_bid", "status")
        assert provider_price_indexes[
            "ix_bill_product_provider_prices_provider_product"
        ] == ("provider", "provider_account_id", "provider_product_id")
        assert provider_price_unique_constraints[
            "uq_bill_product_provider_prices_provider_price"
        ] == (
            "provider",
            "provider_account_id",
            "livemode",
            "provider_price_id",
            "provider_price_live_scope",
        )
        assert provider_price_unique_constraints[
            "uq_bill_product_provider_prices_active_scope"
        ] == (
            "product_bid",
            "provider",
            "provider_account_id",
            "livemode",
            "active_scope",
        )
    finally:
        _drop_temp_database(base_uri, database_name)


def test_mysql_outline_prompt_default_migration_is_instant_and_strict_safe() -> None:
    """Stage 1 default allows omitted inserts under STRICT_TRANS_TABLES and retries."""
    base_uri = _get_base_mysql_uri()
    scripts = ScriptDirectory(str(API_ROOT / "migrations"))
    migration = scripts.get_revision("7b3c9e1a4f28").module
    temp_uri, database_name = _create_temp_database(base_uri)
    engine = create_engine(temp_uri)
    try:
        with (
            engine.begin() as conn,
            Operations.context(MigrationContext.configure(conn)),
        ):
            conn.exec_driver_sql(
                "SET SESSION sql_mode = "
                "'ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,"
                "ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'"
            )
            metadata = MetaData()
            tables = {}
            for table_name in (
                "shifu_draft_outline_items",
                "shifu_published_outline_items",
            ):
                tbl = Table(
                    table_name,
                    metadata,
                    Column("id", BIGINT, primary_key=True, autoincrement=True),
                    Column("content", TEXT, nullable=False),
                    Column(
                        "llm_system_prompt",
                        TEXT,
                        nullable=False,
                        comment="LLM system prompt",
                    ),
                    mysql_engine="InnoDB",
                    mysql_charset="utf8mb4",
                    mysql_collate="utf8mb4_general_ci",
                )
                tbl.create(conn)
                conn.execute(
                    tbl.insert().values(
                        content="legacy", llm_system_prompt="old prompt"
                    )
                )
                tables[table_name] = tbl

            migration.upgrade()
            # Idempotent on retry after a partial failure.
            migration.upgrade()

            for tbl in tables.values():
                conn.execute(tbl.insert().values(content="new orm"))
                conn.execute(
                    tbl.insert().values(content="old orm", llm_system_prompt="compat")
                )
                rows = conn.execute(
                    select(tbl.c.content, tbl.c.llm_system_prompt).order_by(tbl.c.id)
                ).all()
                assert rows == [
                    ("legacy", "old prompt"),
                    ("new orm", ""),
                    ("old orm", "compat"),
                ]

            migration.downgrade()
            migration.downgrade()
            for tbl in tables.values():
                rows = conn.execute(
                    select(tbl.c.content, tbl.c.llm_system_prompt).order_by(tbl.c.id)
                ).all()
                assert rows == [
                    ("legacy", "old prompt"),
                    ("new orm", ""),
                    ("old orm", "compat"),
                ]
    finally:
        engine.dispose()
        _drop_temp_database(base_uri, database_name)


def test_mysql_outline_prompt_migration_recovers_between_alters() -> None:
    """A retry must finish when only the published table still has the column."""
    base_uri = _get_base_mysql_uri()
    scripts = ScriptDirectory(str(API_ROOT / "migrations"))
    migration = scripts.get_revision("cd0e94cc68b1").module
    temp_uri, database_name = _create_temp_database(base_uri)
    engine = create_engine(temp_uri)
    try:
        with (
            engine.begin() as conn,
            Operations.context(MigrationContext.configure(conn)),
        ):
            conn.exec_driver_sql(
                "SET SESSION sql_mode = "
                "'ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,"
                "ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'"
            )
            conn.exec_driver_sql(
                "CREATE TABLE shifu_draft_outline_items (content TEXT NOT NULL)"
            )
            conn.exec_driver_sql(
                "CREATE TABLE shifu_published_outline_items "
                "(content TEXT NOT NULL, llm_system_prompt TEXT NOT NULL)"
            )
            conn.exec_driver_sql(
                "INSERT INTO shifu_draft_outline_items VALUES ('draft')"
            )
            conn.exec_driver_sql(
                "INSERT INTO shifu_published_outline_items VALUES ('published', 'old')"
            )

            migration.upgrade()
            assert conn.exec_driver_sql(
                "SELECT * FROM shifu_published_outline_items"
            ).one() == ("published",)

            conn.exec_driver_sql(
                "ALTER TABLE shifu_published_outline_items "
                "ADD COLUMN llm_system_prompt TEXT NOT NULL"
            )
            migration.downgrade()
            conn.exec_driver_sql(
                "INSERT INTO shifu_draft_outline_items (content) VALUES ('after')"
            )
            conn.exec_driver_sql(
                "INSERT INTO shifu_published_outline_items (content) VALUES ('after')"
            )
            assert conn.exec_driver_sql(
                "SELECT content, llm_system_prompt FROM shifu_draft_outline_items"
            ).all() == [("draft", ""), ("after", "")]
            assert conn.exec_driver_sql(
                "SELECT content, llm_system_prompt FROM shifu_published_outline_items"
            ).all() == [("published", ""), ("after", "")]
    finally:
        engine.dispose()
        _drop_temp_database(base_uri, database_name)


@pytest.mark.parametrize(
    "starting_revision",
    [
        "cd0e94cc68b1",
        "98954a1483d0",
        "90d978906df5",
        "4d717f6a35dc",
        "a3fd32111965",
        "57f101ad3509",
    ],
)
def test_existing_courses_upgrade_to_site_dictation(starting_revision: str) -> None:
    """Keep course data and discard obsolete dictation settings."""
    has_settings = starting_revision in {"4d717f6a35dc", "a3fd32111965"}
    base_uri = _get_base_mysql_uri()
    temp_uri, database_name = _create_temp_database(base_uri)
    env = {**os.environ, "SQLALCHEMY_DATABASE_URI": temp_uri}
    script = _migration_subprocess_script()
    engine = create_engine(temp_uri)
    tables = ("shifu_draft_shifus", "shifu_published_shifus")

    def upgrade(revision: str) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                script.replace(
                    'upgrade("migrations")', f'upgrade("migrations", "{revision}")'
                ),
            ],
            cwd=API_ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr

    try:
        upgrade(starting_revision)
        with engine.begin() as conn:
            for table_name in tables:
                courses = Table(table_name, MetaData(), autoload_with=conn)
                row = {
                    "shifu_bid": "dictation-migration",
                    "title": "Keep course",
                    "llm": "2",
                    "ask_llm": "4",
                }
                if starting_revision == "98954a1483d0":
                    row["dictation_model"] = "openai/synthetic-prototype"
                if starting_revision == "57f101ad3509":
                    row.update(dictation_enabled=1)
                if has_settings:
                    row.update(dictation_enabled=1, dictation_model_slot="3")
                # Supply placeholders for older columns lacking SQL defaults.
                for column in courses.columns:
                    if column.primary_key or column.nullable or column.server_default:
                        continue
                    kind = column.type.python_type
                    row.setdefault(
                        column.name,
                        {str: "", datetime: datetime(2026, 12, 21, tzinfo=UTC)}.get(
                            kind, 0
                        ),
                    )
                conn.execute(courses.insert(), row)
            if starting_revision == "57f101ad3509":
                conn.execute(
                    text("ALTER TABLE shifu_draft_shifus DROP COLUMN dictation_enabled")
                )
            if starting_revision == "a3fd32111965":
                # Simulate a crash between the two MySQL ALTERs.
                conn.execute(
                    text(
                        "ALTER TABLE shifu_draft_shifus DROP COLUMN dictation_model_slot"
                    )
                )
        upgrade("head")
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all() == [_get_expected_head()]
            for table_name in tables:
                courses = Table(table_name, MetaData(), autoload_with=conn)
                assert "dictation_model" not in courses.c
                assert "dictation_model_slot" not in courses.c
                assert "dictation_enabled" not in courses.c
                assert conn.execute(
                    select(
                        courses.c.title,
                        courses.c.llm,
                        courses.c.ask_llm,
                    )
                ).one() == ("Keep course", "2", "4")
    finally:
        engine.dispose()
        _drop_temp_database(base_uri, database_name)

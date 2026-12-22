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
    assert sql.count("ALTER TABLE shifu_") == 6
    for table in ("shifu_draft_shifus", "shifu_published_shifus"):
        for action in actions:
            assert f"ALTER TABLE {table} {action}" in sql
    assert f"SET version_num='{end}'" in sql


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


@pytest.mark.parametrize("starting_revision", ["cd0e94cc68b1", "98954a1483d0"])
def test_existing_courses_upgrade_to_opt_in_dictation(starting_revision: str) -> None:
    """Both deployed histories converge without interpreting physical IDs as slots."""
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
        upgrade("head")
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all() == [_get_expected_head()]
            for table_name in tables:
                courses = Table(table_name, MetaData(), autoload_with=conn)
                assert "dictation_model" not in courses.c
                assert conn.execute(
                    select(
                        courses.c.title,
                        courses.c.llm,
                        courses.c.ask_llm,
                        courses.c.dictation_enabled,
                        courses.c.dictation_model_slot,
                    )
                ).one() == ("Keep course", "2", "4", 0, "1")
    finally:
        engine.dispose()
        _drop_temp_database(base_uri, database_name)

"""Verify the composite (user_bid, shifu_bid) index migration on var_variable_values."""

from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from alembic.migration import MigrationContext
from alembic.operations import Operations
from flaskr.service.profile.models import VariableValue
from sqlalchemy import create_engine, inspect, text

_INDEX_NAME = "ix_var_variable_values_user_bid_shifu_bid"


def _migration() -> object:
    path = (
        Path(__file__).parents[2]
        / "migrations/versions/e4f8a2c6b9d1_add_var_variable_values_user_shifu_index.py"
    )
    spec = spec_from_file_location("var_variable_values_user_shifu_index", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_model_declares_matching_user_shifu_composite_index() -> None:
    indexes = {
        index.name: tuple(column.name for column in index.columns)
        for index in VariableValue.__table__.indexes
    }
    assert indexes[_INDEX_NAME] == ("user_bid", "shifu_bid")


def test_sqlite_upgrade_and_downgrade_preserve_rows() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE var_variable_values ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "user_bid VARCHAR(32) NOT NULL DEFAULT '', "
                "shifu_bid VARCHAR(32) NOT NULL DEFAULT '', "
                "`key` VARCHAR(255) NOT NULL DEFAULT '', "
                "value TEXT NOT NULL DEFAULT ''"
                ")"
            )
        )
        connection.execute(
            text(
                "INSERT INTO var_variable_values (user_bid, shifu_bid, `key`, value) "
                "VALUES ('u1', 's1', 'q1', 'a1')"
            )
        )
        migration = _migration()
        migration.op = Operations(MigrationContext.configure(connection))

        migration.upgrade()
        indexes = {
            index["name"]: (tuple(index["column_names"]), bool(index["unique"]))
            for index in inspect(connection).get_indexes("var_variable_values")
        }
        assert indexes[_INDEX_NAME] == (("user_bid", "shifu_bid"), False)
        assert (
            connection.execute(
                text(
                    "SELECT value FROM var_variable_values "
                    "WHERE user_bid = 'u1' AND shifu_bid = 's1'"
                )
            ).scalar()
            == "a1"
        )

        migration.downgrade()
        remaining = {
            index["name"]
            for index in inspect(connection).get_indexes("var_variable_values")
        }
        assert _INDEX_NAME not in remaining
        assert (
            connection.execute(
                text("SELECT value FROM var_variable_values WHERE user_bid = 'u1'")
            ).scalar()
            == "a1"
        )
    engine.dispose()


def _mysql_migration(execute: Mock) -> object:
    migration = _migration()
    migration.op = SimpleNamespace(
        get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="mysql")),
        execute=execute,
    )
    return migration


def test_mysql_upgrade_and_downgrade_use_online_inplace_ddl() -> None:
    execute = Mock()
    migration = _mysql_migration(execute)

    migration.upgrade()
    upgrade_sql = execute.call_args.args[0]
    assert (
        upgrade_sql == "ALTER TABLE `var_variable_values` "
        "ADD INDEX `ix_var_variable_values_user_bid_shifu_bid` "
        "(`user_bid`, `shifu_bid`), ALGORITHM=INPLACE, LOCK=NONE"
    )

    execute.reset_mock()
    migration.downgrade()
    downgrade_sql = execute.call_args.args[0]
    assert (
        downgrade_sql == "ALTER TABLE `var_variable_values` "
        "DROP INDEX `ix_var_variable_values_user_bid_shifu_bid`, "
        "ALGORITHM=INPLACE, LOCK=NONE"
    )


def test_offline_mysql_sql_outputs_online_inplace_index_ddl() -> None:
    output = StringIO()
    migration = _migration()
    migration.op = Operations(
        MigrationContext.configure(
            dialect_name="mysql", opts={"as_sql": True, "output_buffer": output}
        )
    )

    migration.upgrade()
    migration.downgrade()
    rendered = output.getvalue()
    assert (
        "ALTER TABLE `var_variable_values` "
        "ADD INDEX `ix_var_variable_values_user_bid_shifu_bid` "
        "(`user_bid`, `shifu_bid`), ALGORITHM=INPLACE, LOCK=NONE"
    ) in rendered
    assert (
        "ALTER TABLE `var_variable_values` "
        "DROP INDEX `ix_var_variable_values_user_bid_shifu_bid`, "
        "ALGORITHM=INPLACE, LOCK=NONE"
    ) in rendered

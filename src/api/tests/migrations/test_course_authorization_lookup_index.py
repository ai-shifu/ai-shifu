"""Verify the lookup index supports existing and revoked course grants."""

from io import StringIO
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from flaskr.service.shifu.models import AiCourseAuth
from sqlalchemy import create_engine, inspect

INDEX = "ix_ai_course_auth_user_course_status"
COLUMNS = ("user_id", "course_id", "status")


def _migration(context: MigrationContext) -> object:
    scripts = ScriptDirectory(str(Path(__file__).parents[2] / "migrations"))
    migration = scripts.get_revision("46981db7d8cf").module
    migration.op = Operations(context)
    return migration


def test_collaboration_index_is_non_unique_in_model() -> None:
    index = next(i for i in AiCourseAuth.__table__.indexes if i.name == INDEX)
    assert tuple(index.columns.keys()) == COLUMNS
    assert not index.unique


def test_index_round_trip_preserves_duplicate_and_revoked_grants() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE ai_course_auth (user_id TEXT, course_id TEXT, status INTEGER)"
        )
        connection.exec_driver_sql(
            "INSERT INTO ai_course_auth VALUES ('u','c',1), ('u','c',1), ('u','c',0)"
        )
        migration = _migration(MigrationContext.configure(connection))
        for action, present in (
            (migration.upgrade, True),
            (migration.downgrade, False),
            (migration.upgrade, True),
        ):
            action()
            indexes = {
                i["name"]: (tuple(i["column_names"]), bool(i["unique"]))
                for i in inspect(connection).get_indexes("ai_course_auth")
            }
            assert indexes == ({INDEX: (COLUMNS, False)} if present else {})
            assert connection.exec_driver_sql(
                "SELECT status FROM ai_course_auth "
                "WHERE user_id='u' AND course_id='c' ORDER BY status"
            ).scalars().all() == [0, 1, 1]
    engine.dispose()


def test_mysql_index_changes_allow_concurrent_writes() -> None:
    output = StringIO()
    migration = _migration(
        MigrationContext.configure(
            dialect_name="mysql", opts={"as_sql": True, "output_buffer": output}
        )
    )
    migration.upgrade()
    migration.downgrade()
    sql = output.getvalue()
    assert (
        f"ALTER TABLE ai_course_auth ADD INDEX {INDEX} (user_id, course_id, status), "
        "ALGORITHM=INPLACE, LOCK=NONE"
    ) in sql
    assert (
        f"ALTER TABLE ai_course_auth DROP INDEX {INDEX}, ALGORITHM=INPLACE, LOCK=NONE"
    ) in sql

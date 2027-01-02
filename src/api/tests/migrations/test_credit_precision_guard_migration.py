"""Exercise the legacy credit precision guard migration on SQLite."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from alembic.config import Config as AlembicConfig
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory
from sqlalchemy.pool import StaticPool

if TYPE_CHECKING:
    from collections.abc import Iterator

_REVISION = "c7e2a9d4b1f6"
_DOWN_REVISION = "90d978906df5"
_KEY = "BILL_CREDIT_PRECISION"
_OTHER_KEY = "BILL_OTHER_SETTING"
_EARLIER = datetime(2026, 1, 1, 8, 0, 0)
_LATER = datetime(2026, 6, 1, 8, 0, 0)

_SYS_CONFIGS = sa.Table(
    "sys_configs",
    sa.MetaData(),
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("config_bid", sa.String(36), nullable=False),
    sa.Column("key", sa.String(255), nullable=False),
    sa.Column("value", sa.Text, nullable=False),
    sa.Column("is_encrypted", sa.SmallInteger, nullable=False),
    sa.Column("remark", sa.Text, nullable=False),
    sa.Column("deleted", sa.SmallInteger, nullable=False),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
    sa.Column("updated_by", sa.String(36), nullable=False),
)

_RESOLVES_TO_TWO = ["2", " 2 ", "abc", "2.0", ""]
_RESOLVES_TO_ANOTHER_SCALE = ["4", "0", "10", "-1", "3", " 4 ", "1234567"]


def _scripts() -> ScriptDirectory:
    return ScriptDirectory(str(Path(__file__).parents[2] / "migrations"))


def _migration() -> object:
    return _scripts().get_revision(_REVISION).module


@pytest.fixture
def connection() -> Iterator[sa.Connection]:
    """Yield one connection to an empty in-memory SQLite database."""
    engine = sa.create_engine("sqlite://", poolclass=StaticPool)
    with engine.connect() as conn:
        yield conn
    engine.dispose()


@pytest.fixture
def configs(connection: sa.Connection) -> sa.Connection:
    """Yield a connection whose database holds an empty ``sys_configs``."""
    _SYS_CONFIGS.create(connection)
    connection.commit()
    return connection


def _insert(
    connection: sa.Connection,
    row_id: int,
    value: str,
    *,
    key: str = _KEY,
    deleted: int = 0,
    is_encrypted: int = 0,
    created_at: datetime = _EARLIER,
) -> None:
    connection.execute(
        _SYS_CONFIGS.insert().values(
            id=row_id,
            config_bid=f"config-{row_id}",
            key=key,
            value=value,
            is_encrypted=is_encrypted,
            remark=f"remark-{row_id}",
            deleted=deleted,
            created_at=created_at,
            updated_at=created_at,
            updated_by="seed",
        )
    )
    connection.commit()


def _run(connection: sa.Connection, direction: str) -> None:
    """Run one direction online, with the proxies ``flask db upgrade`` installs."""
    scripts = _scripts()
    migration = scripts.get_revision(_REVISION).module
    with (
        EnvironmentContext(AlembicConfig(), scripts),
        Operations.context(MigrationContext.configure(connection)),
    ):
        getattr(migration, direction)()


def _upgrade(connection: sa.Connection) -> None:
    _run(connection, "upgrade")


def _downgrade(connection: sa.Connection) -> None:
    _run(connection, "downgrade")


def _rows(connection: sa.Connection) -> list[tuple]:
    return [
        tuple(row)
        for row in connection.execute(
            sa.select(_SYS_CONFIGS).order_by(_SYS_CONFIGS.c.id)
        )
    ]


def _flags(connection: sa.Connection) -> list[tuple]:
    return [
        tuple(row)
        for row in connection.execute(
            sa.select(
                _SYS_CONFIGS.c.id,
                _SYS_CONFIGS.c.key,
                _SYS_CONFIGS.c.value,
                _SYS_CONFIGS.c.is_encrypted,
                _SYS_CONFIGS.c.deleted,
            ).order_by(_SYS_CONFIGS.c.id)
        )
    ]


def _assert_refused(connection: sa.Connection, stored_value: str | None) -> None:
    before = _rows(connection)
    with pytest.raises(Exception, match=_KEY) as caught:
        _upgrade(connection)
    if stored_value is not None:
        assert stored_value.strip() in str(caught.value)
    assert _rows(connection) == before


def test_revision_follows_the_creator_dashboard_index_revision() -> None:
    migration = _migration()

    assert migration.revision == _REVISION
    assert migration.down_revision == _DOWN_REVISION


def test_upgrade_passes_when_sys_configs_does_not_exist(
    connection: sa.Connection,
) -> None:
    _upgrade(connection)
    _upgrade(connection)

    assert not sa.inspect(connection).has_table("sys_configs")


def test_upgrade_passes_when_sys_configs_is_empty(configs: sa.Connection) -> None:
    _upgrade(configs)

    assert _rows(configs) == []


def test_upgrade_passes_without_a_live_row_for_the_key(configs: sa.Connection) -> None:
    _insert(configs, 1, "4", key=_OTHER_KEY)
    _insert(configs, 2, "0", key="BILL_CREDIT_PRECISION_LEGACY")
    before = _rows(configs)

    _upgrade(configs)

    assert _rows(configs) == before


@pytest.mark.parametrize("stored_value", _RESOLVES_TO_TWO)
def test_upgrade_retires_a_live_row_that_resolves_to_two(
    configs: sa.Connection, stored_value: str
) -> None:
    _insert(configs, 1, stored_value)

    _upgrade(configs)

    assert _flags(configs) == [(1, _KEY, stored_value, 0, 1)]


@pytest.mark.parametrize("stored_value", ["2", "abc"])
def test_upgrade_leaves_rows_for_other_keys_untouched(
    configs: sa.Connection, stored_value: str
) -> None:
    _insert(configs, 1, "4", key=_OTHER_KEY)
    _insert(configs, 2, stored_value)
    _insert(configs, 3, "2", key="BILL_CREDIT_PRECISION_LEGACY")
    _insert(configs, 4, "2", key=_OTHER_KEY, deleted=1)
    before = _rows(configs)

    _upgrade(configs)

    after = _rows(configs)
    assert [row for row in after if row[0] != 2] == [
        row for row in before if row[0] != 2
    ]
    assert _flags(configs)[1] == (2, _KEY, stored_value, 0, 1)


@pytest.mark.parametrize("stored_value", _RESOLVES_TO_ANOTHER_SCALE)
def test_upgrade_refuses_a_live_row_at_another_scale(
    configs: sa.Connection, stored_value: str
) -> None:
    _insert(configs, 1, "keep", key=_OTHER_KEY)
    _insert(configs, 2, stored_value)

    _assert_refused(configs, stored_value)

    assert _flags(configs)[1] == (2, _KEY, stored_value, 0, 0)


@pytest.mark.parametrize("stored_value", ["gAAAAABnZW5jcnlwdGVk", "2", "4"])
def test_upgrade_refuses_a_live_encrypted_row(
    configs: sa.Connection, stored_value: str
) -> None:
    _insert(configs, 1, stored_value, is_encrypted=1)

    _assert_refused(configs, None)

    assert _flags(configs) == [(1, _KEY, stored_value, 1, 0)]


@pytest.mark.parametrize(
    ("stored_value", "is_encrypted"),
    [("4", 0), ("0", 0), ("10", 0), ("gAAAAABnZW5jcnlwdGVk", 1), ("2", 0)],
)
def test_upgrade_ignores_rows_that_are_already_soft_deleted(
    configs: sa.Connection, stored_value: str, is_encrypted: int
) -> None:
    _insert(configs, 1, stored_value, deleted=1, is_encrypted=is_encrypted)
    before = _rows(configs)

    _upgrade(configs)

    assert _rows(configs) == before


def test_upgrade_ignores_a_soft_deleted_row_next_to_a_live_row_of_two(
    configs: sa.Connection,
) -> None:
    _insert(configs, 1, "2", created_at=_EARLIER)
    _insert(configs, 2, "4", deleted=1, created_at=_LATER)
    deleted_row_before = _rows(configs)[1]

    _upgrade(configs)

    assert _flags(configs)[0] == (1, _KEY, "2", 0, 1)
    assert _rows(configs)[1] == deleted_row_before


def test_upgrade_refuses_a_live_row_next_to_a_soft_deleted_row_of_two(
    configs: sa.Connection,
) -> None:
    _insert(configs, 1, "4", created_at=_EARLIER)
    _insert(configs, 2, "2", deleted=1, created_at=_LATER)

    _assert_refused(configs, "4")


@pytest.mark.parametrize(
    ("newest_id", "oldest_id"),
    [(2, 1), (1, 2)],
    ids=["newest-has-highest-id", "newest-has-lowest-id"],
)
def test_upgrade_retires_every_live_row_when_the_newest_resolves_to_two(
    configs: sa.Connection, newest_id: int, oldest_id: int
) -> None:
    _insert(configs, oldest_id, "4", created_at=_EARLIER)
    _insert(configs, newest_id, "2", created_at=_LATER)
    _insert(configs, 3, "keep", key=_OTHER_KEY, created_at=_LATER)

    _upgrade(configs)

    assert sorted(_flags(configs)) == sorted(
        [
            (oldest_id, _KEY, "4", 0, 1),
            (newest_id, _KEY, "2", 0, 1),
            (3, _OTHER_KEY, "keep", 0, 0),
        ]
    )


@pytest.mark.parametrize(
    ("newest_id", "oldest_id"),
    [(2, 1), (1, 2)],
    ids=["newest-has-highest-id", "newest-has-lowest-id"],
)
def test_upgrade_refuses_when_the_newest_live_row_is_at_another_scale(
    configs: sa.Connection, newest_id: int, oldest_id: int
) -> None:
    _insert(configs, oldest_id, "2", created_at=_EARLIER)
    _insert(configs, newest_id, "4", created_at=_LATER)

    _assert_refused(configs, "4")

    assert sorted(_flags(configs)) == sorted(
        [(oldest_id, _KEY, "2", 0, 0), (newest_id, _KEY, "4", 0, 0)]
    )


def test_upgrade_breaks_a_creation_time_tie_with_the_highest_id(
    configs: sa.Connection,
) -> None:
    _insert(configs, 1, "4", created_at=_LATER)
    _insert(configs, 2, "2", created_at=_LATER)

    _upgrade(configs)

    assert _flags(configs) == [(1, _KEY, "4", 0, 1), (2, _KEY, "2", 0, 1)]


def test_upgrade_refuses_a_creation_time_tie_won_by_another_scale(
    configs: sa.Connection,
) -> None:
    _insert(configs, 1, "2", created_at=_LATER)
    _insert(configs, 2, "4", created_at=_LATER)

    _assert_refused(configs, "4")


@pytest.mark.parametrize("stored_value", _RESOLVES_TO_TWO)
def test_upgrade_twice_keeps_the_retired_row_unchanged(
    configs: sa.Connection, stored_value: str
) -> None:
    _insert(configs, 1, stored_value)
    _insert(configs, 2, "keep", key=_OTHER_KEY)
    _upgrade(configs)
    after_first = _rows(configs)

    _upgrade(configs)

    assert _rows(configs) == after_first
    assert _flags(configs)[0] == (1, _KEY, stored_value, 0, 1)


@pytest.mark.parametrize("stored_value", ["4", "0"])
def test_upgrade_twice_refuses_twice_and_changes_nothing(
    configs: sa.Connection, stored_value: str
) -> None:
    _insert(configs, 1, stored_value)
    before = _rows(configs)

    _assert_refused(configs, stored_value)
    _assert_refused(configs, stored_value)

    assert _rows(configs) == before


def test_upgrade_passes_after_the_refused_row_is_soft_deleted(
    configs: sa.Connection,
) -> None:
    _insert(configs, 1, "4")
    _assert_refused(configs, "4")
    configs.execute(
        _SYS_CONFIGS.update().where(_SYS_CONFIGS.c.id == 1).values(deleted=1)
    )
    configs.commit()
    before = _rows(configs)

    _upgrade(configs)

    assert _rows(configs) == before


def test_downgrade_does_nothing_without_sys_configs(connection: sa.Connection) -> None:
    _downgrade(connection)

    assert not sa.inspect(connection).has_table("sys_configs")


@pytest.mark.parametrize("stored_value", ["2", "4", "abc"])
def test_downgrade_leaves_a_live_row_untouched(
    configs: sa.Connection, stored_value: str
) -> None:
    _insert(configs, 1, stored_value)
    before = _rows(configs)

    _downgrade(configs)

    assert _rows(configs) == before


def test_downgrade_does_not_restore_the_retired_row(configs: sa.Connection) -> None:
    _insert(configs, 1, "2")
    _insert(configs, 2, "keep", key=_OTHER_KEY)
    _upgrade(configs)
    after_upgrade = _rows(configs)

    _downgrade(configs)

    assert _rows(configs) == after_upgrade
    assert _flags(configs)[0] == (1, _KEY, "2", 0, 1)

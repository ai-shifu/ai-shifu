"""Verify the rate catalog cutover with conflicting prices and multiple windows."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

_KEY = ("usage_type", "provider", "model", "billing_metric", "effective_from")
_LEGACY = (*_KEY[:3], "usage_scene", *_KEY[3:])
_UNIQUE = "uq_credit_usage_rates_lookup"
_INDEX = "ix_credit_usage_rates_lookup"


def _old_rates() -> sa.Table:
    return sa.Table(
        "credit_usage_rates",
        sa.MetaData(),
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("rate_bid", sa.String(36), nullable=False, unique=True),
        sa.Column("usage_type", sa.SmallInteger, nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("usage_scene", sa.SmallInteger, nullable=False),
        sa.Column("billing_metric", sa.SmallInteger, nullable=False),
        sa.Column("credits_per_unit", sa.Numeric(20, 10), nullable=False),
        sa.Column("effective_from", sa.DateTime, nullable=False),
        sa.Column("effective_to", sa.DateTime),
        sa.Column("deleted", sa.SmallInteger, nullable=False),
        sa.UniqueConstraint(*_LEGACY, name=_UNIQUE),
        sa.Index(_INDEX, *_LEGACY),
    )


def _assert_keys(conn: sa.Connection, expected: tuple[str, ...]) -> None:
    inspector = sa.inspect(conn)
    indexes = {
        key["name"]: tuple(key["column_names"])
        for key in inspector.get_indexes("credit_usage_rates")
    }
    constraints = {
        key["name"]: tuple(key["column_names"])
        for key in inspector.get_unique_constraints("credit_usage_rates")
    }
    assert indexes[_INDEX] == constraints[_UNIQUE] == expected


def test_upgrade_retains_only_production_windows_and_downgrades_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migration = (
        ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations"))
        .get_revision("66158b2ed659")
        .module
    )
    old = _old_rates()
    start, change = datetime(2025, 1, 1), datetime(2026, 1, 1)
    common = {
        "usage_type": 1101,
        "provider": "provider",
        "model": "model",
        "billing_metric": 7451,
        "effective_from": start,
        "effective_to": change,
        "deleted": 0,
    }
    rows = [
        dict(common, rate_bid="debug", usage_scene=1201, credits_per_unit=7),
        dict(common, rate_bid="preview", usage_scene=1202, credits_per_unit=9),
        dict(common, rate_bid="expired", usage_scene=1203, credits_per_unit=1),
        dict(
            common,
            rate_bid="current",
            usage_scene=1203,
            credits_per_unit=2,
            effective_from=change,
            effective_to=None,
        ),
        dict(
            common,
            rate_bid="deleted",
            usage_scene=1203,
            credits_per_unit=3,
            deleted=1,
            billing_metric=7452,
        ),
        dict(
            common,
            rate_bid="no-prod",
            usage_scene=1202,
            credits_per_unit=5,
            model="only-in-preview",
        ),
        dict(
            common,
            rate_bid="speech",
            usage_scene=1203,
            credits_per_unit=0,
            provider="*",
            model="*",
            usage_type=1102,
            billing_metric=7454,
        ),
    ]
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        old.create(conn)
        conn.execute(old.insert(), rows)
        monkeypatch.setattr(
            migration, "op", Operations(MigrationContext.configure(conn))
        )
        migration.upgrade()
        shared = sa.Table(old.name, sa.MetaData(), autoload_with=conn)
        assert "usage_scene" not in shared.c
        _assert_keys(conn, _KEY)
        assert list(
            conn.execute(
                sa.select(
                    shared.c.id,
                    shared.c.rate_bid,
                    shared.c.credits_per_unit,
                    shared.c.effective_from,
                    shared.c.effective_to,
                    shared.c.deleted,
                ).order_by(shared.c.id)
            )
        ) == [
            (3, "expired", Decimal(1), start, change, 0),
            (4, "current", Decimal(2), change, None, 0),
            (5, "deleted", Decimal(3), start, change, 1),
            (7, "speech", Decimal(0), start, change, 0),
        ]
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(
                shared.insert().values(
                    **common, rate_bid="duplicate", credits_per_unit=8
                )
            )
        migration.downgrade()
        _assert_keys(conn, _LEGACY)
        assert conn.execute(sa.select(old.c.usage_scene)).scalars().all() == [1203] * 4
        migration.upgrade()
        _assert_keys(conn, _KEY)
        assert conn.scalar(sa.select(sa.func.count()).select_from(shared)) == 4

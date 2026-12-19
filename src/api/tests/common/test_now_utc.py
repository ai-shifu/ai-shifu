"""Verify UTC clock, parsing, and model timestamp contracts."""

import os
import time
from datetime import UTC, datetime, timedelta, timezone, tzinfo

import pytest
from flaskr.util.datetime import now_utc, parse_naive_utc, to_naive_utc, to_utc_iso


def test_now_utc_returns_naive_utc() -> None:
    value = now_utc()
    # Naive (tz-unaware) so it stays comparable with existing naive timestamps.
    assert value.tzinfo is None
    # Value tracks real UTC, independent of the process TZ.
    reference = datetime.now(UTC).replace(tzinfo=None)
    assert abs((reference - value).total_seconds()) < 5


def test_model_timestamp_default_writes_utc(app: object) -> None:
    """ORM default (now_utc) must persist UTC, not DB-session local time."""
    from flaskr import dao
    from flaskr.service.user.models import UserVerifyCode

    with app.app_context():
        row = UserVerifyCode()
        dao.db.session.add(row)
        dao.db.session.commit()

        created = row.created
        assert created.tzinfo is None
        reference = datetime.now(UTC).replace(tzinfo=None)
        assert abs((reference - created).total_seconds()) < 60


def test_to_naive_utc_converts_an_offset_before_removing_it() -> None:
    naive = datetime(2026, 1, 2, 0, 30)
    assert to_naive_utc(naive) == naive
    assert to_naive_utc(naive).tzinfo is None

    aware_utc = datetime(2026, 1, 2, 0, 30, tzinfo=UTC)
    stripped = to_naive_utc(aware_utc)
    assert stripped == datetime(2026, 1, 2, 0, 30)
    assert stripped.tzinfo is None

    plus_eight = datetime(2026, 1, 2, 0, 30, tzinfo=timezone(timedelta(hours=8)))
    converted = to_naive_utc(plus_eight)
    assert converted == datetime(2026, 1, 1, 16, 30)
    assert converted.tzinfo is None
    assert converted != plus_eight.replace(tzinfo=None)


class _MissingOffset(tzinfo):
    def utcoffset(self, _dt: datetime | None) -> None:
        return None

    def dst(self, _dt: datetime | None) -> None:
        return None

    def tzname(self, _dt: datetime | None) -> None:
        return None


def test_to_naive_utc_keeps_the_wall_clock_when_the_offset_is_missing() -> None:
    value = datetime(2026, 1, 2, 0, 30, tzinfo=_MissingOffset())
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Shanghai"
    time.tzset()
    try:
        shifted = value.astimezone(UTC).replace(tzinfo=None)
        converted = to_naive_utc(value)
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()
    assert shifted == datetime(2026, 1, 1, 16, 30)
    assert converted == datetime(2026, 1, 2, 0, 30)
    assert converted.tzinfo is None


def test_parse_naive_utc_returns_naive_value() -> None:
    value = parse_naive_utc("2026-08-14 03:04:05", "%Y-%m-%d %H:%M:%S")
    # Naive so it stays comparable with the naive UTC timestamps in the database.
    assert value.tzinfo is None
    assert value == datetime(2026, 8, 14, 3, 4, 5)


def test_parse_naive_utc_keeps_a_date_only_value_at_midnight() -> None:
    assert parse_naive_utc("2026-08-14", "%Y-%m-%d") == datetime(2026, 8, 14)


def test_parse_naive_utc_rejects_mismatched_format() -> None:
    with pytest.raises(ValueError, match="does not match format"):
        parse_naive_utc("14/08/2026", "%Y-%m-%d")


def test_to_utc_iso_marks_naive_utc_with_z_suffix() -> None:
    value = datetime(2026, 8, 14, 3, 4, 5)
    assert to_utc_iso(value) == "2026-08-14T03:04:05Z"


def test_to_utc_iso_converts_aware_values_to_utc() -> None:
    value = datetime(2026, 8, 14, 11, 4, 5, tzinfo=timezone(timedelta(hours=8)))
    assert to_utc_iso(value) == "2026-08-14T03:04:05Z"


def test_to_utc_iso_passes_none_through() -> None:
    assert to_utc_iso(None) is None

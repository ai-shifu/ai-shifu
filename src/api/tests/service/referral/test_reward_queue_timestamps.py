"""Verify referral reward metadata timestamps are stored as naive UTC."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flaskr.service.referral.reward_queue import _parse_metadata_datetime


def test_metadata_datetime_converts_an_offset_before_storage() -> None:
    parsed = _parse_metadata_datetime("2026-01-02T00:30:00+08:00")
    assert parsed == datetime(2026, 1, 1, 16, 30)
    assert parsed is not None
    assert parsed.tzinfo is None
    assert parsed != datetime(2026, 1, 2, 0, 30)


def test_metadata_datetime_keeps_a_naive_value() -> None:
    parsed = _parse_metadata_datetime("2026-01-02T00:30:00")
    assert parsed == datetime(2026, 1, 2, 0, 30)
    assert parsed is not None
    assert parsed.tzinfo is None


def test_metadata_datetime_converts_an_aware_datetime() -> None:
    value = datetime(2026, 1, 2, 0, 30, tzinfo=timezone(timedelta(hours=8)))
    assert _parse_metadata_datetime(value) == datetime(2026, 1, 1, 16, 30)

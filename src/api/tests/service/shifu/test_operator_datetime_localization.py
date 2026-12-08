"""Admin/API datetimes serialize to UTC ISO 8601 (``Z``) through ``to_utc_iso``.

``fmt`` (``flaskr.route.common``) calls that helper. Naive values are UTC.
Aware values convert to UTC. Display-time timezone conversion stays in the
browser.
"""

from datetime import date, datetime, timedelta, timezone

from flaskr.route.common import fmt
from flaskr.service.shifu.admin_operations.shared import format_operator_datetime


def test_fmt_treats_naive_datetime_as_utc() -> None:
    assert fmt(datetime(2026, 6, 25, 1, 0, 0)) == "2026-06-25T01:00:00Z"


def test_fmt_converts_aware_datetime_to_utc() -> None:
    aware = datetime(2026, 6, 25, 9, 0, 0, tzinfo=timezone(timedelta(hours=8)))
    assert fmt(aware) == "2026-06-25T01:00:00Z"


def test_fmt_serializes_date_without_time() -> None:
    assert fmt(date(2026, 6, 25)) == "2026-06-25"


def test_format_operator_datetime_uses_utc_for_a_naive_value() -> None:
    assert format_operator_datetime(datetime(2026, 6, 25, 1, 0, 0)) == (
        "2026-06-25T01:00:00Z"
    )
    assert format_operator_datetime(None) == ""


def test_format_operator_datetime_converts_an_offset_string_to_utc() -> None:
    assert format_operator_datetime("2026-06-25T09:00:00+08:00") == (
        "2026-06-25T01:00:00Z"
    )

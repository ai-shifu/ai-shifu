#!/usr/bin/env python3
"""Prove the naive-UTC check rejects copied timezone strips."""

from __future__ import annotations

import unittest
from pathlib import Path

import check_naive_utc

REPO_ROOT = Path(__file__).resolve().parent.parent
HELPER_PATH = "src/api/flaskr/util/datetime.py"

# The referral metadata parser stored +08:00 wall clocks as if they were UTC.
REWARD_QUEUE_STRIP = """
def _parse_metadata_datetime(value):
    if isinstance(value, datetime):
        return value
    parsed = datetime.fromisoformat(normalized)
    return parsed.replace(tzinfo=None) if parsed.tzinfo is not None else parsed
"""

# Verification age checks stripped the offset inside a suppress block, so an
# old +08:00 code looked newer than it was.
VERIFICATION_STRIP = """
def _is_within_seconds(value, seconds):
    with contextlib.suppress(Exception):
        if value.tzinfo is not None:
            value = value.replace(tzinfo=None)
    return True
"""

ORDER_STRIP = """
def _parse_datetime(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed
"""

MULTILINE_STRIP = """
def convert(parsed):
    return parsed.replace(
        tzinfo=None,
    )
"""

CONDITIONAL_STRIP = """
def convert(aware, naive, flag):
    return (aware if flag else naive).replace(tzinfo=None)
"""

ALLOWED = """
def convert(parsed, value):
    # replace(tzinfo=None) is not a call in a comment.
    note = "replace(tzinfo=None)"
    converted = to_naive_utc(parsed)
    marked = value.replace(tzinfo=UTC)
    return converted, marked, value.replace(microsecond=0), note
"""

HELPER_BODY = """
def to_naive_utc(value):
    if value.utcoffset() is None:
        if value.tzinfo is None:
            return value
        return value.replace(tzinfo=None)
    return value.astimezone(UTC).replace(tzinfo=None)
"""

NESTED_STRIP = """
def to_naive_utc(value):
    def hidden(item):
        return item.replace(tzinfo=None)

    class Box:
        def strip(self, item):
            return item.replace(tzinfo=None)

    if value.utcoffset() is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)
"""

POSITIONAL_STRIP = """
def convert(value):
    return value.replace(2026, 1, 2, 0, 30, 0, 0, None)
"""

HELPER_PLUS_COPY = (
    HELPER_BODY
    + """
def copied(value):
    return value.replace(tzinfo=None)
"""
)


class NaiveUtcCheckTest(unittest.TestCase):
    """Reject copied timezone strips and allow the shared helper."""

    def test_historical_reward_queue_strip_fails(self) -> None:
        violations = check_naive_utc.find_violations(
            REWARD_QUEUE_STRIP,
            "src/api/flaskr/service/referral/reward_queue.py",
        )
        assert len(violations) == 1
        assert "to_naive_utc()" in violations[0].message

    def test_historical_verification_strip_fails(self) -> None:
        violations = check_naive_utc.find_violations(
            VERIFICATION_STRIP,
            "src/api/flaskr/service/user/verification_codes.py",
        )
        assert len(violations) == 1
        assert "drops the offset" in violations[0].message

    def test_copied_astimezone_strip_fails(self) -> None:
        violations = check_naive_utc.find_violations(
            ORDER_STRIP,
            "src/api/flaskr/service/order/admin.py",
        )
        assert len(violations) == 1

    def test_multiline_and_conditional_strips_fail(self) -> None:
        assert (
            len(
                check_naive_utc.find_violations(
                    MULTILINE_STRIP,
                    "src/api/flaskr/service/example.py",
                )
            )
            == 1
        )
        assert (
            len(
                check_naive_utc.find_violations(
                    CONDITIONAL_STRIP,
                    "src/api/flaskr/service/example.py",
                )
            )
            == 1
        )

    def test_helper_call_comment_and_other_replace_pass(self) -> None:
        assert (
            check_naive_utc.find_violations(
                ALLOWED,
                "src/api/flaskr/service/example.py",
            )
            == []
        )

    def test_only_the_helper_body_may_strip(self) -> None:
        assert check_naive_utc.find_violations(HELPER_BODY, HELPER_PATH) == []
        violations = check_naive_utc.find_violations(HELPER_PLUS_COPY, HELPER_PATH)
        assert len(violations) == 1
        assert (
            len(
                check_naive_utc.find_violations(
                    HELPER_BODY,
                    "src/api/flaskr/service/example.py",
                )
            )
            == 2
        )
        copied_elsewhere = check_naive_utc.find_violations(
            HELPER_PLUS_COPY,
            "src/api/flaskr/service/example.py",
        )
        assert len(copied_elsewhere) == 3

    def test_nested_helper_scopes_are_still_violations(self) -> None:
        violations = check_naive_utc.find_violations(NESTED_STRIP, HELPER_PATH)
        assert len(violations) == 2

    def test_positional_tzinfo_none_fails(self) -> None:
        violations = check_naive_utc.find_violations(
            POSITIONAL_STRIP,
            "src/api/flaskr/service/example.py",
        )
        assert len(violations) == 1
        assert "to_naive_utc()" in violations[0].message
        earlier_argument = "def convert(value):\n    return value.replace(None)\n"
        assert (
            check_naive_utc.find_violations(
                earlier_argument,
                "src/api/flaskr/service/example.py",
            )
            == []
        )

    def test_unparseable_file_is_a_violation(self) -> None:
        violations = check_naive_utc.find_violations(
            "def broken(:",
            "src/api/flaskr/service/example.py",
        )
        assert len(violations) == 1
        assert "cannot parse" in violations[0].message

    def test_production_tree_has_no_timezone_strips(self) -> None:
        assert check_naive_utc.scan_backend() == []
        reward_queue = (
            REPO_ROOT / "src/api/flaskr/service/referral/reward_queue.py"
        ).read_text(encoding="utf-8")
        verification = (
            REPO_ROOT / "src/api/flaskr/service/user/verification_codes.py"
        ).read_text(encoding="utf-8")
        assert (
            check_naive_utc.find_violations(
                reward_queue,
                "src/api/flaskr/service/referral/reward_queue.py",
            )
            == []
        )
        assert (
            check_naive_utc.find_violations(
                verification,
                "src/api/flaskr/service/user/verification_codes.py",
            )
            == []
        )


if __name__ == "__main__":
    unittest.main()

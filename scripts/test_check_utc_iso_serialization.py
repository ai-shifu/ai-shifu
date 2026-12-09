#!/usr/bin/env python3
"""Prove the UTC suffix check fails on copied serializers and passes the tree."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from check_utc_iso_serialization import BACKEND_ROOT, scan

HISTORICAL_REWARD_QUEUE = """
def _serialize_dt(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
"""

HISTORICAL_ONBOARDING = """
def _serialize_datetime(value):
    if value.tzinfo is None:
        return f"{value.isoformat()}Z"
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
"""

CANONICAL = """
def to_utc_iso(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def other(value):
    return value.isoformat() + "Z"
"""

CLEAN = """
def render(value):
    return to_utc_iso(value)
"""

PARSER = """
def parse(text):
    return text.replace("Z", "+00:00")
"""

ISO_WITH_ARGUMENT = """
def render(value):
    return value.isoformat(timespec="seconds") + "Z"
"""

SPLIT_SUFFIX = """
def render(value):
    return (
        value.isoformat()
        + "Z"
    )
"""

STRFTIME_SUFFIX = """
def render(value):
    return value.strftime("%Y-%m-%dT%H:%M:%S") + "Z"
"""

FSTRING_WITH_ARGUMENT = """
def render(value):
    return f"{value.isoformat(timespec='seconds')}Z"
"""

AFTER_HELPER = """
def to_utc_iso(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")

LEAK = dummy.isoformat() + "Z"
"""

DOCUMENTED_PATTERN = """
def explain():
    \"\"\"return value.isoformat() + 'Z'\"\"\"
    # value.strftime("%H:%M:%S") + "Z"
    return f"{value.isoformat()}Zone"
"""


def test_historical_copies_fail_and_the_helper_call_passes() -> None:
    """Reconstructed reward-queue and onboarding serializers fail the check."""
    root = Path(tempfile.mkdtemp(prefix="utc-iso-"))
    try:
        service = root / "service"
        service.mkdir()
        (service / "reward_queue.py").write_text(
            HISTORICAL_REWARD_QUEUE, encoding="utf-8"
        )
        (service / "onboarding.py").write_text(HISTORICAL_ONBOARDING, encoding="utf-8")
        (service / "clean.py").write_text(CLEAN, encoding="utf-8")
        (service / "parser.py").write_text(PARSER, encoding="utf-8")
        canonical = root / "util"
        canonical.mkdir()
        (canonical / "datetime.py").write_text(CANONICAL, encoding="utf-8")

        violations = scan(root)

        assert violations == [
            "service/onboarding.py:4",
            "service/onboarding.py:5",
            "service/reward_queue.py:5",
            "util/datetime.py:7",
        ]
    finally:
        shutil.rmtree(root)


def test_split_argument_and_later_copies_fail() -> None:
    """Forms the line regex missed still fail, and the helper body stays allowed."""
    root = Path(tempfile.mkdtemp(prefix="utc-iso-gaps-"))
    try:
        service = root / "service"
        service.mkdir()
        (service / "args.py").write_text(ISO_WITH_ARGUMENT, encoding="utf-8")
        (service / "split.py").write_text(SPLIT_SUFFIX, encoding="utf-8")
        (service / "clock.py").write_text(STRFTIME_SUFFIX, encoding="utf-8")
        (service / "fstring.py").write_text(FSTRING_WITH_ARGUMENT, encoding="utf-8")
        (service / "docs.py").write_text(DOCUMENTED_PATTERN, encoding="utf-8")
        canonical = root / "util"
        canonical.mkdir()
        (canonical / "datetime.py").write_text(AFTER_HELPER, encoding="utf-8")

        assert scan(root) == [
            "service/args.py:3",
            "service/clock.py:3",
            "service/fstring.py:3",
            "service/split.py:4",
            "util/datetime.py:5",
        ]
    finally:
        shutil.rmtree(root)


CONDITIONAL_SUFFIX = """
def render(end, start):
    return f"{end.isoformat() if end else start.isoformat()}Z"
"""

NESTED_CONDITIONAL_SUFFIX = """
def render(a, b, c):
    return f"{a.isoformat() if a else b.isoformat() if b else c}Z"
"""

ADDED_CONDITIONAL_SUFFIX = """
def render(end, start):
    return (end.isoformat() if end else start.isoformat()) + "Z"
"""

CONDITION_ONLY = """
def render(label, value, other):
    return f"{label if value.isoformat() else other}Z"
"""


def test_conditional_timestamp_suffix_fails() -> None:
    """A Z suffix on a conditional timestamp fails, including nested results."""
    root = Path(tempfile.mkdtemp(prefix="utc-iso-conditional-"))
    try:
        service = root / "service"
        service.mkdir()
        (service / "conditional.py").write_text(CONDITIONAL_SUFFIX, encoding="utf-8")
        (service / "nested.py").write_text(NESTED_CONDITIONAL_SUFFIX, encoding="utf-8")
        (service / "added.py").write_text(ADDED_CONDITIONAL_SUFFIX, encoding="utf-8")
        (service / "condition_only.py").write_text(CONDITION_ONLY, encoding="utf-8")

        assert scan(root) == [
            "service/added.py:3",
            "service/conditional.py:3",
            "service/nested.py:3",
        ]
    finally:
        shutil.rmtree(root)


WRAPPED_FSTRING = """
def render(value):
    return f"{value.isoformat()}" + "Z"
"""

SLICED_TIMESTAMP = """
def render(value):
    return value.isoformat()[:19] + "Z"
"""

CONDITION_CONCAT = """
def render(label, value, other):
    return (label if value.isoformat() else other) + "Z"
"""

INDEX_ONLY = """
def render(items, value):
    return items[value.isoformat()] + "Z"
"""

FORMAT_SPEC_ONLY = """
def render(label, value):
    return f"{label:{value.isoformat()}}" + "Z"
"""


def test_wrapped_timestamp_suffix_fails() -> None:
    """A Z appended outside an f-string or a slice still fails the check."""
    root = Path(tempfile.mkdtemp(prefix="utc-iso-wrapped-"))
    try:
        service = root / "service"
        service.mkdir()
        (service / "wrapped.py").write_text(WRAPPED_FSTRING, encoding="utf-8")
        (service / "sliced.py").write_text(SLICED_TIMESTAMP, encoding="utf-8")
        (service / "condition.py").write_text(CONDITION_CONCAT, encoding="utf-8")
        (service / "index.py").write_text(INDEX_ONLY, encoding="utf-8")
        (service / "spec.py").write_text(FORMAT_SPEC_ONLY, encoding="utf-8")

        assert scan(root) == [
            "service/sliced.py:3",
            "service/wrapped.py:3",
        ]
    finally:
        shutil.rmtree(root)


CONCAT_EXACT_Z = """
def render(value):
    return value.isoformat() + "Z"
"""

CONCAT_Z_NEWLINE = """
def render(value):
    return value.isoformat() + "Z\\n"
"""

CONCAT_ZONE = """
def render(value):
    return value.isoformat() + "Zone"
"""

FSTRING_EXACT_Z = """
def render(value):
    return f"{value.isoformat()}Z"
"""

FSTRING_Z_NEWLINE = """
def render(value):
    return f"{value.isoformat()}Z\\n"
"""

FSTRING_ZONE = """
def render(value):
    return f"{value.isoformat()}Zone"
"""


def test_suffix_boundary_matches_for_concatenation_and_fstrings() -> None:
    """A trailing newline after Z fails for both joins, and Zone stays allowed."""
    root = Path(tempfile.mkdtemp(prefix="utc-iso-boundary-"))
    try:
        service = root / "service"
        service.mkdir()
        (service / "concat_z.py").write_text(CONCAT_EXACT_Z, encoding="utf-8")
        (service / "concat_z_newline.py").write_text(CONCAT_Z_NEWLINE, encoding="utf-8")
        (service / "concat_zone.py").write_text(CONCAT_ZONE, encoding="utf-8")
        (service / "fstring_z.py").write_text(FSTRING_EXACT_Z, encoding="utf-8")
        (service / "fstring_z_newline.py").write_text(
            FSTRING_Z_NEWLINE, encoding="utf-8"
        )
        (service / "fstring_zone.py").write_text(FSTRING_ZONE, encoding="utf-8")

        assert scan(root) == [
            "service/concat_z.py:3",
            "service/concat_z_newline.py:3",
            "service/fstring_z.py:3",
            "service/fstring_z_newline.py:3",
        ]
    finally:
        shutil.rmtree(root)


def test_current_backend_has_no_hand_rolled_suffix() -> None:
    """The production tree no longer contains a copied UTC suffix."""
    assert scan(BACKEND_ROOT) == []

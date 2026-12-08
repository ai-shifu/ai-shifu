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


def test_current_backend_has_no_hand_rolled_suffix() -> None:
    """The production tree no longer contains a copied UTC suffix."""
    assert scan(BACKEND_ROOT) == []

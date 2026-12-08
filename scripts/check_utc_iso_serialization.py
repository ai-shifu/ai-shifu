#!/usr/bin/env python3
"""Reject hand-rolled UTC ISO-8601 suffixes in backend production code.

``to_utc_iso()`` in ``flaskr/util/datetime.py`` is the only implementation.
``fmt()`` calls it. A copied ``isoformat()`` plus ``Z`` suffix fails this check.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_ROOT = REPO_ROOT / "src" / "api" / "flaskr"
CANONICAL_RELATIVE = "util/datetime.py"
CANONICAL_FUNCTION = "to_utc_iso"

REPLACE_Z_RE = re.compile(r"""\.replace\(\s*(['"])\+00:00\1\s*,\s*(['"])Z\2\s*\)""")
APPEND_Z_RE = re.compile(r"""isoformat\(\)\s*\+\s*(['"])Z\1|isoformat\(\)\s*\}Z""")
FUNCTION_RE = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)\s*\(")


def _code(line: str) -> str:
    return line.split("#", 1)[0]


def _matches(text: str) -> bool:
    return REPLACE_Z_RE.search(text) is not None or APPEND_Z_RE.search(text) is not None


def scan(root: Path) -> list[str]:
    """Return hand-rolled UTC suffix sites under ``root``."""
    violations: list[str] = []
    if not root.exists():
        return violations
    for path in sorted(root.rglob("*.py")):
        if "migrations" in path.parts or "__pycache__" in path.parts:
            continue
        relative = path.relative_to(root).as_posix()
        current_function = ""
        lines = path.read_text(encoding="utf-8").splitlines()
        for line_number, line in enumerate(lines, start=1):
            code = _code(line)
            match = FUNCTION_RE.match(code)
            if match is not None:
                current_function = match.group(1)
            if (
                relative == CANONICAL_RELATIVE
                and current_function == CANONICAL_FUNCTION
            ):
                continue
            if _matches(code):
                violations.append(f"{relative}:{line_number}")
    return violations


def main() -> int:
    """Fail when production code builds a UTC ``Z`` suffix by hand."""
    violations = scan(BACKEND_ROOT)
    if not violations:
        print("UTC ISO serialization check passed.")
        return 0
    print("Hand-rolled UTC timestamp serialization:")
    for item in violations:
        print(f" - flaskr/{item}")
    print(
        "Use to_utc_iso() from flaskr.util.datetime. "
        "It treats a naive value as UTC, converts an aware value to UTC, "
        "and returns None when the time is missing. "
        "Do not call isoformat() and append Z or replace +00:00."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())

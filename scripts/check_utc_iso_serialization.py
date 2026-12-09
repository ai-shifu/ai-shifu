#!/usr/bin/env python3
"""Reject hand-rolled UTC ISO-8601 suffixes in backend production code.

``to_utc_iso()`` in ``flaskr/util/datetime.py`` is the only implementation.
``fmt()`` calls it. Joining ``isoformat()`` or ``strftime()`` to a ``Z``
suffix, including across lines and in an f-string, fails this check.
Replacing ``+00:00`` with ``Z`` fails it too.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_ROOT = REPO_ROOT / "src" / "api" / "flaskr"
CANONICAL_RELATIVE = "util/datetime.py"
CANONICAL_FUNCTION = "to_utc_iso"
TIME_METHODS = frozenset({"isoformat", "strftime"})


def _is_time_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in TIME_METHODS
    )


def _is_z(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == "Z"


def _yields_time_call(node: ast.AST) -> bool:
    """Return whether this expression can produce a formatted timestamp.

    A conditional counts only through its result branches. An f-string counts
    through its interpolations, and a slice counts through the sliced value.
    A formatting call in a condition, a format spec, or a slice bound does not.
    """
    if _is_time_call(node):
        return True
    if isinstance(node, ast.IfExp):
        return _yields_time_call(node.body) or _yields_time_call(node.orelse)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _yields_time_call(node.left) or _yields_time_call(node.right)
    if isinstance(node, ast.JoinedStr):
        return any(
            isinstance(part, ast.FormattedValue) and _yields_time_call(part.value)
            for part in node.values
        )
    if isinstance(node, ast.Subscript):
        return _yields_time_call(node.value)
    return False


def _piece_is_z_suffix(part: ast.AST) -> bool:
    value: object = None
    if isinstance(part, ast.Constant):
        value = part.value
    elif isinstance(part, ast.FormattedValue) and isinstance(part.value, ast.Constant):
        value = part.value.value
    if not isinstance(value, str) or not value.startswith("Z"):
        return False
    return len(value) == 1 or not value[1].isalnum()


def _joins_z_suffix(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return (_is_z(node.right) and _yields_time_call(node.left)) or (
            _is_z(node.left) and _yields_time_call(node.right)
        )
    if isinstance(node, ast.JoinedStr):
        for index, part in enumerate(node.values):
            if not isinstance(part, ast.FormattedValue):
                continue
            if _joins_z_suffix(part.value):
                return True
            if (
                _yields_time_call(part.value)
                and index + 1 < len(node.values)
                and _piece_is_z_suffix(node.values[index + 1])
            ):
                return True
    return False


def _literal(call: ast.Call, index: int, name: str) -> object:
    node: ast.AST | None = call.args[index] if index < len(call.args) else None
    if node is None:
        for keyword in call.keywords:
            if keyword.arg == name:
                node = keyword.value
                break
    if isinstance(node, ast.Constant):
        return node.value
    return None


def _replaces_offset_with_z(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if not isinstance(node.func, ast.Attribute) or node.func.attr != "replace":
        return False
    return (
        _literal(call=node, index=0, name="old") == "+00:00"
        and _literal(call=node, index=1, name="new") == "Z"
    )


def _canonical_span(tree: ast.AST) -> tuple[int, int] | None:
    if not isinstance(tree, ast.Module):
        return None
    for node in tree.body:
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == CANONICAL_FUNCTION
        ):
            return node.lineno, node.end_lineno or node.lineno
    return None


def _violation_lines(tree: ast.AST, *, allow_span: tuple[int, int] | None) -> list[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if not (_joins_z_suffix(node) or _replaces_offset_with_z(node)):
            continue
        line = getattr(node, "lineno", None)
        if not isinstance(line, int):
            continue
        if allow_span is not None and allow_span[0] <= line <= allow_span[1]:
            continue
        lines.add(line)
    return sorted(lines)


def scan(root: Path) -> list[str]:
    """Return hand-rolled UTC suffix sites under ``root``."""
    violations: list[str] = []
    if not root.exists():
        return violations
    for path in sorted(root.rglob("*.py")):
        if "migrations" in path.parts or "__pycache__" in path.parts:
            continue
        relative = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        allow_span = _canonical_span(tree) if relative == CANONICAL_RELATIVE else None
        violations.extend(
            f"{relative}:{line}"
            for line in _violation_lines(tree, allow_span=allow_span)
        )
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
        "Do not join isoformat() or strftime() to Z, and do not replace +00:00."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())

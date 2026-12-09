#!/usr/bin/env python3
"""Reject ``replace(tzinfo=None)`` outside the shared naive-UTC helper.

Stored timestamps are naive UTC. ``datetime.replace(tzinfo=None)`` on an aware
value keeps the wall clock and drops the offset, so a ``+08:00`` instant is
stored eight hours late. Convert with ``to_naive_utc()`` in
``flaskr/util/datetime.py``. That function is the only allowed call.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_ROOT = REPO_ROOT / "src" / "api" / "flaskr"
HELPER_PATH = "src/api/flaskr/util/datetime.py"
HELPER_FUNCTION = "to_naive_utc"
MESSAGE = (
    "replace(tzinfo=None) drops the offset and keeps the wall clock. "
    "Use to_naive_utc() from flaskr.util.datetime."
)


@dataclass(frozen=True)
class Violation:
    """One forbidden timezone strip."""

    path: str
    line: int
    message: str

    def format(self) -> str:
        """Return the path, line, and fix in one line."""
        return f"{self.path}:{self.line}: {self.message}"


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _span(node: ast.AST) -> tuple[int, int]:
    return (node.lineno, node.end_lineno or node.lineno)


def _helper_spans(tree: ast.AST) -> tuple[tuple[int, int], ...]:
    return tuple(
        _span(node)
        for node in getattr(tree, "body", [])
        if isinstance(node, ast.FunctionDef) and node.name == HELPER_FUNCTION
    )


def _nested_spans(node: ast.AST) -> tuple[tuple[int, int], ...]:
    spans: list[tuple[int, int]] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            spans.append(_span(child))
            continue
        spans.extend(_nested_spans(child))
    return tuple(spans)


def _nested_helper_spans(tree: ast.AST) -> tuple[tuple[int, int], ...]:
    spans: list[tuple[int, int]] = []
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.FunctionDef) and node.name == HELPER_FUNCTION:
            spans.extend(_nested_spans(node))
    return tuple(spans)


def _in_span(line: int, spans: tuple[tuple[int, int], ...]) -> bool:
    return any(start <= line <= end for start, end in spans)


def find_violations(source: str, path: str) -> list[Violation]:
    """Return timezone strips in ``source``.

    ``path`` is the repo-relative POSIX path. The body of ``to_naive_utc`` in
    ``flaskr/util/datetime.py`` is the only allowed call. A nested function or
    class inside that helper is still a violation, as is ``None`` passed as the
    eighth positional argument (``tzinfo``). A docstring, comment, or string
    that mentions the pattern is not a call and is ignored.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [
            Violation(
                path,
                exc.lineno or 1,
                f"cannot parse file: {exc.msg}",
            )
        ]

    in_helper = Path(path).as_posix() == HELPER_PATH
    spans = _helper_spans(tree) if in_helper else ()
    nested_spans = _nested_helper_spans(tree) if in_helper else ()
    violations: list[Violation] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "replace":
            continue
        positional_tzinfo = len(node.args) >= 8 and _is_none(node.args[7])
        strips_timezone = positional_tzinfo or any(
            keyword.arg == "tzinfo" and _is_none(keyword.value)
            for keyword in node.keywords
        )
        if not strips_timezone:
            continue
        if _in_span(node.lineno, spans) and not _in_span(node.lineno, nested_spans):
            continue
        violations.append(Violation(path, node.lineno, MESSAGE))
    return sorted(violations, key=lambda item: item.line)


def scan_backend(root: Path = BACKEND_ROOT) -> list[Violation]:
    """Scan production backend Python for timezone strips."""
    violations: list[Violation] = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        violations.extend(find_violations(source, relative))
    return violations


def main() -> int:
    """Fail when production code strips a timezone instead of converting it."""
    violations = scan_backend()
    if not violations:
        return 0
    print(
        "replace(tzinfo=None) keeps the wall clock and drops the offset. "
        "Use to_naive_utc() from flaskr.util.datetime:"
    )
    for violation in violations:
        print(f" - {violation.format()}")
    return 1


if __name__ == "__main__":
    sys.exit(main())

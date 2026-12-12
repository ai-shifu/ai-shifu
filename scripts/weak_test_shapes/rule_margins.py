"""Reject one-sided layout margin assertions."""

from __future__ import annotations

import re

from ._support import TestCase, Violation, line_number, skip_comment, skip_string

FIXTURE_RULES = {
    "bad/login-margin.spec.ts": "one-sided-margin",
    "bad/commented-margin.spec.ts": "one-sided-margin",
    "bad/margin.spec.ts": "one-sided-margin",
    "bad/margin-top.spec.ts": "one-sided-margin",
    "bad/margin-right.spec.ts": "one-sided-margin",
    "good/login-margin.spec.ts": "",
    "good/relative-position.spec.ts": "",
    "bad/viewport-margin.spec.ts": "one-sided-margin",
    "bad/viewport-far-margin.spec.ts": "one-sided-margin",
    "bad/viewport-parameterized.test.js": "one-sided-margin",
    "bad/viewport-parameterized-tagged.test.jsx": "one-sided-margin",
}


MARGIN_NAME_RE = re.compile(r"^(?:[A-Za-z_][\w.]*)?[Mm]argin\w*$")


PEER_EDGE_START_RE = re.compile(r"^[A-Za-z_]\w*!?\.(?P<axis>[xy])\b")


EDGE_MEMBER_RE = re.compile(r"^(?P<box>[A-Za-z_]\w*!?)\.(?P<axis>[xy])$")


FAR_EDGE_RE = re.compile(
    r"^(?P<edge>(?P<box>[A-Za-z_]\w*!?)\.[xy])\+(?P=box)\.(?P<size>width|height)$"
)


EDGE_DIMENSIONS = {"x": "width", "y": "height"}


HORIZONTAL_MARGIN_RE = re.compile(
    r"^[A-Za-z_][\w.]*-[A-Za-z_][\w!]*\.x-[A-Za-z_][\w!]*\.width$"
)


VERTICAL_MARGIN_RE = re.compile(
    r"^[A-Za-z_][\w.]*-[A-Za-z_][\w!]*\.y-[A-Za-z_][\w!]*\.height$"
)


EXPECT_BOUND_RE = re.compile(
    r"expect\(\s*(?P<expr>[^()\n]+)\s*\)\s*\.\s*"
    r"(?P<matcher>toBe(?:Less|Greater)Than(?:OrEqual)?)\s*\("
)


def is_margin_expr(expr: str) -> bool:
    """Return whether expr is a margin or a box edge used as a margin."""
    compact = re.sub(r"\s+", "", expr)
    return any(
        pattern.fullmatch(compact)
        for pattern in (
            MARGIN_NAME_RE,
            EDGE_MEMBER_RE,
            HORIZONTAL_MARGIN_RE,
            VERTICAL_MARGIN_RE,
        )
    )


def _executable_source(text: str) -> str:
    """Blank comments and string literals without moving later source."""
    chars = list(text)
    cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char in {"'", '"', "`"}:
            end = skip_string(text, cursor, char)
        elif text.startswith(("//", "/*"), cursor):
            end = skip_comment(text, cursor)
        else:
            cursor += 1
            continue
        for index in range(cursor, end):
            if chars[index] != "\n":
                chars[index] = " "
        cursor = end
    return "".join(chars)


def margin_violations(path: str, case: TestCase) -> list[Violation]:
    """Return one-sided margin assertions in one test."""
    bounds: dict[str, set[str]] = {}
    lines: dict[str, int] = {}
    far_edges: set[str] = set()
    source = _executable_source(case.body)
    for match in EXPECT_BOUND_RE.finditer(source):
        expr = match.group("expr").split(",", 1)[0].strip()
        key = re.sub(r"\s+", "", expr)
        matcher = match.group("matcher")
        kind = "lower" if "Greater" in matcher else "upper"
        target = (
            source[match.end() :].split(")", 1)[0].strip().removesuffix(",").rstrip()
        )
        far_edge = FAR_EDGE_RE.fullmatch(key)
        if far_edge and kind == "upper":
            key = far_edge.group("edge")
            axis = key[-1]
            if EDGE_DIMENSIONS[axis] != far_edge.group("size"):
                continue
            peer_edge = PEER_EDGE_START_RE.match(target)
            if peer_edge and peer_edge.group("axis") == axis:
                far_edges.add(key)
                continue
        elif not is_margin_expr(expr):
            continue
        else:
            edge = EDGE_MEMBER_RE.fullmatch(key)
            if edge:
                peer_edge = EDGE_MEMBER_RE.fullmatch(target)
                if peer_edge and peer_edge.group("axis") == edge.group("axis"):
                    continue
        bounds.setdefault(key, set()).add(kind)
        lines.setdefault(
            key, case.body_line + line_number(case.body, match.start()) - 1
        )
    violations: list[Violation] = []
    for key, kinds in bounds.items():
        if kinds == {"lower", "upper"} or (kinds == {"lower"} and key in far_edges):
            continue
        missing = "lower" if "lower" not in kinds else "upper"
        message = (
            "This margin check has only one bound, so overflow still passes. "
            f"Add the {missing} bound, or call expectMarginWithin(margin, min, max) "
            "or expectBoxInsideParent from src/web/src/test-support/layout-assertions.ts."
        )
        violations.append(Violation(path, lines[key], "one-sided-margin", message))
    return violations


def scan(path: str, _text: str, cases: list[TestCase]) -> list[Violation]:
    """Check the test callbacks in this file."""
    return [violation for case in cases for violation in margin_violations(path, case)]

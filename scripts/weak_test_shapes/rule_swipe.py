"""Reject swipe tests without an ordered pointer sequence."""

from __future__ import annotations

import re

from ._support import TestCase, Violation

FIXTURE_RULES = {
    "bad/swipe.test.tsx": "swipe-without-pointer-sequence",
    "bad/swipe-each.test.tsx": "swipe-without-pointer-sequence",
    "good/swipe.test.tsx": "",
}


SWIPE_RE = re.compile(r"\bswipe\b", re.IGNORECASE)


COMMENT_RE = re.compile(r"//.*?$|/\*.*?\*/", re.MULTILINE | re.DOTALL)


POINTER_DOWN_RE = re.compile(r"pointerdown\s*\(|['\"]pointerdown['\"]", re.IGNORECASE)


POINTER_MOVE_RE = re.compile(r"pointermove\s*\(|['\"]pointermove['\"]", re.IGNORECASE)


POINTER_UP_RE = re.compile(r"pointerup\s*\(|['\"]pointerup['\"]", re.IGNORECASE)


PERFORM_SWIPE_RE = re.compile(r"\bperformSwipe\s*\(")


def has_pointer_sequence(body: str) -> bool:
    """Return whether body swipes with down, move, and up in that order."""
    if PERFORM_SWIPE_RE.search(body):
        return True
    down = POINTER_DOWN_RE.search(body)
    if down is None:
        return False
    move = POINTER_MOVE_RE.search(body, down.end())
    return move is not None and POINTER_UP_RE.search(body, move.end()) is not None


def claims_swipe(case: TestCase) -> bool:
    """Return whether the test title or a comment says it swipes."""
    if SWIPE_RE.search(case.header):
        return True
    return any(SWIPE_RE.search(comment) for comment in COMMENT_RE.findall(case.body))


def swipe_violations(path: str, case: TestCase) -> list[Violation]:
    """Return swipe tests that never press, move, and release."""
    if not claims_swipe(case) or has_pointer_sequence(case.body):
        return []
    message = (
        "This swipe test never fires pointerdown, pointermove, and pointerup. "
        "Hover or pointermove alone does not swipe. Call performSwipe from "
        "src/web/src/test-support/perform-swipe.ts."
    )
    return [Violation(path, case.line, "swipe-without-pointer-sequence", message)]


def scan(path: str, _text: str, cases: list[TestCase]) -> list[Violation]:
    """Check the test callbacks in this file."""
    return [violation for case in cases for violation in swipe_violations(path, case)]

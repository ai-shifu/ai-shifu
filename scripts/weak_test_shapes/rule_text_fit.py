"""Reject wrapped text-fit checks without vertical bounds."""

from __future__ import annotations

import re

from ._support import TestCase, Violation, line_number

FIXTURE_RULES = {
    "bad/phone-note-fit.spec.ts": "horizontal-only-fit",
    "good/phone-note-fit.spec.ts": "",
}


FITS_ASSERT_RE = re.compile(r"\.fits\b")


FITS_VERTICAL_RE = re.compile(r"\bfitsVertically\b")


TOP_EDGE_RE = re.compile(r"\b(?:rect|bounds)\.top\b")


BOTTOM_EDGE_RE = re.compile(r"\b(?:rect|bounds)\.bottom\b")


MULTILINE_RE = re.compile(r"\.lines\b[\s\S]{0,80}?toBeGreaterThan\s*\(\s*1\s*\)")


INLINE_HORIZONTAL_FIT_RE = re.compile(
    r"rect\.left\b[\s\S]{0,160}?rect\.right\b|rect\.right\b[\s\S]{0,160}?rect\.left\b"
)


def defines_vertical_fit(text: str) -> bool:
    """Return whether text checks a fragment's top and bottom, not only its sides."""
    if FITS_VERTICAL_RE.search(text):
        return True
    return bool(TOP_EDGE_RE.search(text) and BOTTOM_EDGE_RE.search(text))


def asserts_horizontal_fit(body: str) -> bool:
    """Return whether body asserts a left/right text fit."""
    return bool(FITS_ASSERT_RE.search(body) or INLINE_HORIZONTAL_FIT_RE.search(body))


def asserts_vertical_fit(body: str) -> bool:
    """Return whether body asserts the fragment stays inside the element's height."""
    if FITS_VERTICAL_RE.search(body):
        return True
    return bool(TOP_EDGE_RE.search(body) and BOTTOM_EDGE_RE.search(body))


def horizontal_only_fit_violations(
    path: str, case: TestCase, file_text: str
) -> list[Violation]:
    """Return a text-fit assertion that never checks the element's vertical bounds."""
    if not asserts_horizontal_fit(case.body) or asserts_vertical_fit(case.body):
        return []
    claims_wrapped_text = MULTILINE_RE.search(case.body) is not None
    if defines_vertical_fit(file_text) and not claims_wrapped_text:
        return []
    match = FITS_ASSERT_RE.search(case.body) or INLINE_HORIZONTAL_FIT_RE.search(
        case.body
    )
    if match is None:
        return []
    message = (
        "This fit check only compares horizontal edges, so a clipped note still "
        "passes while its extra lines stay in the DOM. Assert each fragment's top "
        "and bottom against the element's visible bounds (fitsVertically), "
        "separate from the page viewport."
    )
    line = case.body_line + line_number(case.body, match.start()) - 1
    return [Violation(path, line, "horizontal-only-fit", message)]


def scan(path: str, text: str, cases: list[TestCase]) -> list[Violation]:
    """Check text-fit assertions in the test callbacks."""
    return [
        violation
        for case in cases
        for violation in horizontal_only_fit_violations(path, case, text)
    ]

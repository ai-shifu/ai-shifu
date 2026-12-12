"""Reject wrapped text-fit checks without vertical bounds."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ._support import TestCase, Violation, line_number, mask_non_code, match_group

FIXTURE_RULES = {
    "bad/phone-note-fit.spec.ts": "horizontal-only-fit",
    "bad/commented-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/unused-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/conditional-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/other-layout-vertical-fit.spec.ts": "horizontal-only-fit",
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

FIT_TOKENS_RE = re.compile(
    r"[{}]|\b(?:if|for|while)\s*(?P<condition>\()|\belse\b"
    r"|\bexpect\s*(?P<expect>\()\s*(?P<layout>[\w$]+)\s*\.\s*"
    r"(?P<property>fitsVertically|fits)\s*(?=[,)])"
)
PASSING_MATCHER_RE = re.compile(r"\s*\.\s*(?:toBe\s*\(\s*true|toBeTruthy\s*\()\s*\)")


@dataclass(frozen=True)
class FitAssertion:
    """A positive fit assertion for a named layout in one execution block."""

    layout: str
    scope: int
    property: str
    offset: int


def fit_assertions(body: str) -> list[FitAssertion]:
    """Find actual positive assertions and record their immediate scopes."""
    assertions: list[FitAssertion] = []
    blocks: list[int] = []
    conditional_body = -1
    for token in FIT_TOKENS_RE.finditer(body):
        if token[0] == "{":
            blocks.append(token.start())
        elif token[0] == "}":
            if blocks:
                blocks.pop()
        elif token["condition"] or token[0] == "else":
            end = (
                match_group(body, token.start("condition"))
                if token["condition"]
                else token.end()
            )
            conditional_body = len(body) - len(body[end:].lstrip())
        else:
            end = match_group(body, token.start("expect"))
            if PASSING_MATCHER_RE.match(body, end):
                scope = blocks[-1] if blocks else -1
                if token.start() == conditional_body:
                    scope = token.start()
                assertions.append(
                    FitAssertion(
                        token["layout"], scope, token["property"], token.start()
                    )
                )
    return assertions


def defines_vertical_fit(text: str) -> bool:
    """Return whether text computes a vertical fit or mentions its result."""
    return bool(
        FITS_VERTICAL_RE.search(text)
        or (TOP_EDGE_RE.search(text) and BOTTOM_EDGE_RE.search(text))
    )


def horizontal_only_fit_violations(
    path: str, case: TestCase, has_vertical_fit: bool
) -> list[Violation]:
    """Report width-only assertions for wrapped text."""
    body = mask_non_code(case.body)
    if has_vertical_fit and not MULTILINE_RE.search(body):
        return []
    assertions = fit_assertions(body)
    vertical = {
        (item.layout, item.scope)
        for item in assertions
        if item.property == "fitsVertically"
    }
    horizontal = [item for item in assertions if item.property == "fits"]
    offsets = [
        item.offset for item in horizontal if (item.layout, item.scope) not in vertical
    ]
    if not horizontal:
        inline = INLINE_HORIZONTAL_FIT_RE.search(body)
        match = FITS_ASSERT_RE.search(body) or inline
        if match and not (
            inline and TOP_EDGE_RE.search(body) and BOTTOM_EDGE_RE.search(body)
        ):
            offsets.append(match.start())

    message = (
        "This fit check only compares horizontal edges, so a clipped note still "
        "passes while its extra lines stay in the DOM. Assert each fragment's top "
        "and bottom against the element's visible bounds, separate from the page viewport."
    )
    return [
        Violation(
            path,
            case.body_line + line_number(body, offset) - 1,
            "horizontal-only-fit",
            message,
        )
        for offset in offsets
    ]


def scan(path: str, text: str, cases: list[TestCase]) -> list[Violation]:
    """Check text-fit assertions in the test callbacks."""
    has_vertical_fit = defines_vertical_fit(mask_non_code(text))
    return [
        violation
        for case in cases
        for violation in horizontal_only_fit_violations(path, case, has_vertical_fit)
    ]

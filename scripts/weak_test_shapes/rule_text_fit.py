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
    "bad/combined-fit-disjunction.spec.ts": "horizontal-only-fit",
    "bad/combined-fit-unrelated-helper.spec.ts": "horizontal-only-fit",
    "good/combined-fit.spec.ts": "",
    "bad/at-least-two-lines.spec.ts": "horizontal-only-fit",
    "good/at-least-one-line.spec.ts": "",
    "good/phone-note-fit.spec.ts": "",
}

FITS_ASSERT_RE = re.compile(r"\.fits\b")
FITS_VERTICAL_RE = re.compile(r"\bfitsVertically\b")
TOP_EDGE_RE = re.compile(r"\b(?:rect|bounds)\.top\b")
BOTTOM_EDGE_RE = re.compile(r"\b(?:rect|bounds)\.bottom\b")

LINE_COUNT_ASSERT_RE = re.compile(
    r"\.lines\s*(?:,\s*)?\)\s*\.\s*toBeGreaterThan(?P<inclusive>OrEqual)?"
    r"\s*\(\s*(?P<count>\d+)\s*\)"
)

INLINE_HORIZONTAL_FIT_RE = re.compile(
    r"rect\.left\b[\s\S]{0,160}?rect\.right\b|rect\.right\b[\s\S]{0,160}?rect\.left\b"
)

FIT_TOKENS_RE = re.compile(
    r"[{}]|\b(?:if|for|while)\s*(?P<condition>\()|\belse\b"
    r"|\bconst\s+(?P<binding>[\w$]+)\s*=\s*(?:await\s+)?"
    r"(?P<helper>[\w$]+)\s*\("
    r"|\bexpect\s*(?P<expect>\()\s*(?P<layout>[\w$]+)\s*\.\s*"
    r"(?P<property>fitsVertically|fits)\s*(?=[,)])"
)
PASSING_MATCHER_RE = re.compile(r"\s*\.\s*(?:toBe\s*\(\s*true|toBeTruthy\s*\()\s*\)")


FUNCTION_RE = re.compile(r"\bfunction\s+(?P<name>[\w$]+)\s*\(")
RETURN_RE = re.compile(r"\breturn\b")
RETURN_EVALUATE_RE = re.compile(r"\breturn\s+[\w$]+\.evaluate\s*(?P<call>\()")
RETURN_OBJECT_RE = re.compile(r"\breturn\s*(?P<object>\{)")
OBJECT_TOKENS_RE = re.compile(r"[{\[(]|\bfits\s*:")
EVERY_RE = re.compile(
    r"\s*[\w$]+\.every\s*(?P<call>\()\s*"
    r"(?:\(\s*(?P<parenthesized>[\w$]+)\s*\)|(?P<parameter>[\w$]+))\s*=>"
)
EDGE_COMPARISON_RE = re.compile(
    r"(?P<rect>[\w$]+)\.(?P<edge>left|right|top|bottom)\s*"
    r"(?P<operator>>=|<=|>|<)\s*(?P<bounds>[\w$]+)\.(?P=edge)"
    r"(?:\s*[+-]\s*\d+(?:\.\d+)?)?"
)
EDGE_DIRECTIONS = {"left": ">", "right": "<", "top": ">", "bottom": "<"}


@dataclass(frozen=True)
class FitAssertion:
    """A positive fit assertion for a named layout in one execution block."""

    layout: str
    scope: int
    property: str
    offset: int
    helper: str | None


def fit_assertions(body: str) -> list[FitAssertion]:
    """Find actual positive assertions and record their immediate scopes."""
    assertions: list[FitAssertion] = []
    blocks: list[int] = []
    bindings: dict[tuple[int, str], str] = {}
    conditional_body = -1
    for token in FIT_TOKENS_RE.finditer(body):
        if token[0] == "{":
            blocks.append(token.start())
        elif token[0] == "}":
            if blocks:
                blocks.pop()
        elif token["binding"]:
            scope = blocks[-1] if blocks else -1
            bindings[scope, token["binding"]] = token["helper"]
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
                        token["layout"],
                        scope,
                        token["property"],
                        token.start(),
                        bindings.get((blocks[-1] if blocks else -1, token["layout"])),
                    )
                )
    return assertions


def checks_all_edges(object_body: str) -> bool:
    """Recognize a returned fits predicate that requires all four edge comparisons."""
    cursor = 0
    while token := OBJECT_TOKENS_RE.search(object_body, cursor):
        if token[0] in "{[(":
            cursor = match_group(object_body, token.start())
            continue
        every = EVERY_RE.match(object_body, token.end())
        if every is None:
            return False
        end = match_group(object_body, every.start("call"))
        predicate = object_body[every.end() : end - 1].strip().rstrip(",").strip()
        if predicate.startswith("(") and match_group(predicate, 0) == len(predicate):
            predicate = predicate[1:-1]
        rect = every["parameter"] or every["parenthesized"]
        edges_by_bounds: dict[str, set[str]] = {}
        for raw_term in predicate.split("&&"):
            term = raw_term.strip()
            if term.startswith("(") and match_group(term, 0) == len(term):
                term = term[1:-1].strip()
            comparison = EDGE_COMPARISON_RE.fullmatch(term)
            if comparison is None:
                return False
            edge = comparison["edge"]
            if comparison["rect"] != rect or not comparison["operator"].startswith(
                EDGE_DIRECTIONS[edge]
            ):
                return False
            edges_by_bounds.setdefault(comparison["bounds"], set()).add(edge)
        # A trailing expression could change the meaning of the entire predicate.
        tail = object_body[end:].lstrip()
        return (not tail or tail.startswith(",")) and any(
            edges == EDGE_DIRECTIONS.keys() for edges in edges_by_bounds.values()
        )
    return False


def combined_fit_helpers(text: str) -> set[str]:
    """Find local helpers whose returned fits flag asserts both axes."""
    helpers: set[str] = set()
    for function in FUNCTION_RE.finditer(text):
        end = match_group(text, function.end() - 1)
        brace = len(text) - len(text[end:].lstrip())
        if text[brace : brace + 1] != "{":
            continue
        body = text[brace + 1 : match_group(text, brace) - 1]
        returns = list(RETURN_RE.finditer(body))
        if not returns or len(returns) > 2:
            continue
        result = RETURN_OBJECT_RE.match(body, returns[-1].start())
        if result is None:
            continue
        if len(returns) == 2:
            evaluate = RETURN_EVALUATE_RE.match(body, returns[0].start())
            if evaluate is None or result.start() >= match_group(
                body, evaluate.start("call")
            ):
                continue
        start = result.start("object")
        if checks_all_edges(body[start + 1 : match_group(body, start) - 1]):
            helpers.add(function["name"])
    return helpers


def defines_vertical_fit(text: str) -> bool:
    """Return whether text computes a vertical fit or mentions its result."""
    return bool(
        FITS_VERTICAL_RE.search(text)
        or (TOP_EDGE_RE.search(text) and BOTTOM_EDGE_RE.search(text))
    )


def requires_wrapped_text(body: str) -> bool:
    """Return whether a line-count assertion requires at least two lines."""
    return any(
        int(match["count"]) >= (2 if match["inclusive"] else 1)
        for match in LINE_COUNT_ASSERT_RE.finditer(body)
    )


def horizontal_only_fit_violations(
    path: str, case: TestCase, has_vertical_fit: bool, combined_helpers: set[str]
) -> list[Violation]:
    """Report width-only assertions for wrapped text."""
    body = mask_non_code(case.body)
    if has_vertical_fit and not requires_wrapped_text(body):
        return []
    assertions = fit_assertions(body)
    vertical = {
        (item.layout, item.scope)
        for item in assertions
        if item.property == "fitsVertically"
    }
    horizontal = [item for item in assertions if item.property == "fits"]
    offsets = [
        item.offset
        for item in horizontal
        if (item.layout, item.scope) not in vertical
        and item.helper not in combined_helpers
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
    code = mask_non_code(text)
    has_vertical_fit = defines_vertical_fit(code)
    combined_helpers = combined_fit_helpers(code)
    return [
        violation
        for case in cases
        for violation in horizontal_only_fit_violations(
            path, case, has_vertical_fit, combined_helpers
        )
    ]

"""Reject wrapped text-fit checks without vertical bounds."""

from __future__ import annotations

import re
from collections import Counter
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
    "bad/short-circuit-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/conditional-awaited-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/conditional-continue-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/conditional-reassign-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/regex-route-phone-note-fit.spec.ts": "horizontal-only-fit",
    "bad/test-each-phone-note-fit.spec.ts": "horizontal-only-fit",
    "bad/it-each-phone-note-fit.spec.ts": "horizontal-only-fit",
    "bad/reassigned-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/shadowed-combined-fit.spec.ts": "horizontal-only-fit",
    "good/annotated-typed-combined-fit.spec.ts": "",
    "good/exclusive-branch-fit.spec.ts": "",
    "good/typed-combined-fit.spec.ts": "",
    "good/outer-combined-fit.spec.ts": "",
    "good/commented-test.spec.ts": "",
    "good/unrelated-fit.spec.ts": "",
    "good/single-line-title.spec.ts": "",
    "good/phone-note-fit.spec.ts": "",
}

FIT_TOKENS_RE = re.compile(
    r"[{}]|\b(?:if|for|while)\s*(?P<condition>\()|\belse\b"
    r"|(?P<guard>&&|\|\||[?:])\s*(?:\(\s*)*(?=(?:await\s+)?expect\b)"
    r"|(?<![\w$.])(?P<jump>continue|return)\b"
    r"|\b(?:const|let|var)\s+(?P<binding>[\w$]+)"
    r"(?:\s*:\s*[\w$.]+)?"
    r"(?:\s*=\s*(?:await\s+)?(?P<helper>[\w$]+)\s*\()?"
    r"|(?<![\w$.])(?P<assignment>[A-Za-z_$][\w$]*)\s*=(?!=|>)"
    r"|\b(?:await\s+)?expect\s*(?P<expect>\()\s*(?P<layout>[\w$]+)\s*\.\s*"
    r"(?P<property>fitsVertically|fits|lines)\s*(?=[,)])"
)
PASSING_MATCHER_RE = re.compile(r"\s*\.\s*(?:toBe\s*\(\s*true|toBeTruthy\s*\()\s*\)")
LINE_COUNT_MATCHER_RE = re.compile(
    r"\s*\.\s*toBeGreaterThan(?P<inclusive>OrEqual)?\s*\(\s*(?P<count>\d+)\s*\)"
)

FUNCTION_RE = re.compile(r"\bfunction\s+(?P<name>[\w$]+)\s*\(")
FUNCTION_BODY_RE = re.compile(r"\s*(?::\s*[\w$.]+(?:<[^{};]+>)?\s*)?(?P<body>\{)")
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
class LayoutBinding:
    """One value of a local layout variable."""

    offset: int
    helper: str | None = None


@dataclass(frozen=True)
class FitAssertion:
    """One positive assertion on a layout value in a specific execution block."""

    layout: str
    binding: LayoutBinding
    scope: int
    property: str
    offset: int


def visible_scope(
    blocks: list[int], bindings: dict[tuple[int, str], LayoutBinding], name: str
) -> int | None:
    """Find the nearest block declaring name."""
    return next(
        (block for block in reversed(blocks) if (block, name) in bindings), None
    )


def _covers(parents: dict[int, int], outer: int, inner: int) -> bool:
    """Return whether an assertion at outer also runs for a check at inner."""
    seen: set[int] = set()
    current = inner
    while current not in seen:
        if current == outer:
            return True
        seen.add(current)
        parent = parents.get(current)
        if parent is None:
            return False
        current = parent
    return False


def _split_scope(parents: dict[int, int], coverage: list[int], child: int) -> None:
    """Leave the path that exited, so a later check does not cover it."""
    parents[child] = coverage[-1]
    coverage[-1] = child


def fit_assertions(body: str) -> tuple[list[FitAssertion], dict[int, int]]:
    """Find positive fit assertions and minimum line counts for each layout value."""
    assertions: list[FitAssertion] = []
    blocks = [-1]
    coverage = [-1]
    parents: dict[int, int] = {}
    bindings: dict[tuple[int, str], LayoutBinding] = {}
    branch_blocks: set[int] = set()
    block_kinds = [""]
    block_exits = [False]
    conditional_body = -1
    pending_kind = ""
    for token in FIT_TOKENS_RE.finditer(body):
        if token[0] == "{":
            kind = pending_kind if token.start() == conditional_body else ""
            pending_kind = ""
            if kind == "branch":
                branch_blocks.add(token.start())
            parents[token.start()] = coverage[-1]
            blocks.append(token.start())
            coverage.append(token.start())
            block_kinds.append(kind)
            block_exits.append(False)
        elif token[0] == "}":
            if len(blocks) > 1:
                blocks.pop()
                coverage.pop()
                kind = block_kinds.pop()
                exited = block_exits.pop()
                if exited and kind == "branch":
                    _split_scope(parents, coverage, token.start())
        elif token["jump"]:
            if token.start() == conditional_body or block_kinds[-1] != "branch":
                _split_scope(parents, coverage, token.start())
            if block_kinds[-1] == "branch" and token.start() != conditional_body:
                block_exits[-1] = True
        elif name := token["binding"]:
            helper = token["helper"]
            if helper and visible_scope(blocks, bindings, helper) is not None:
                helper = None
            bindings[blocks[-1], name] = LayoutBinding(token.start(), helper)
        elif name := token["assignment"]:
            scope = visible_scope(blocks, bindings, name)
            if scope is None:
                continue
            # A branch that may not run leaves the previous measurement in place.
            conditional = token.start() == conditional_body or (
                scope != blocks[-1] and blocks[-1] in branch_blocks
            )
            if not conditional:
                bindings[scope, name] = LayoutBinding(token.start())
        elif token["condition"] or token["guard"] or token[0] == "else":
            end = (
                match_group(body, token.start("condition"))
                if token["condition"]
                else token.end()
            )
            conditional_body = len(body) - len(body[end:].lstrip())
            if token["guard"]:
                pending_kind = ""
            elif token[0].startswith(("for", "while")):
                pending_kind = "loop"
            else:
                pending_kind = "branch"
        else:
            end = match_group(body, token.start("expect"))
            property_name = token["property"]
            if property_name == "lines":
                count = LINE_COUNT_MATCHER_RE.match(body, end)
                if count is None or int(count["count"]) < (
                    2 if count["inclusive"] else 1
                ):
                    continue
            elif not PASSING_MATCHER_RE.match(body, end):
                continue

            layout = token["layout"]
            declaration = visible_scope(blocks, bindings, layout)
            binding = (
                bindings[declaration, layout]
                if declaration is not None
                else LayoutBinding(-1)
            )
            if token.start() == conditional_body:
                scope = token.start()
                parents.setdefault(scope, coverage[-1])
            else:
                scope = coverage[-1]
            assertions.append(
                FitAssertion(layout, binding, scope, property_name, token.start())
            )
    return assertions, parents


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
    functions = list(FUNCTION_RE.finditer(text))
    name_counts = Counter(function["name"] for function in functions)
    for function in functions:
        if name_counts[function["name"]] > 1:
            continue
        end = match_group(text, function.end() - 1)
        function_body = FUNCTION_BODY_RE.match(text, end)
        if function_body is None:
            continue
        brace = function_body.start("body")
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


def horizontal_only_fit_violations(
    path: str, case: TestCase, combined_helpers: set[str]
) -> list[Violation]:
    """Report a width-only assertion on a layout required to wrap."""
    body = mask_non_code(case.body)
    assertions, parents = fit_assertions(body)
    message = (
        "This fit check only compares horizontal edges, so a clipped note still "
        "passes while its extra lines stay in the DOM. Assert each fragment's top "
        "and bottom against the element's visible bounds, separate from the page viewport."
    )

    def paired(item: FitAssertion, kind: str) -> bool:
        """Return whether kind checks this same measured value on this path."""
        return any(
            other.property == kind
            and other.layout == item.layout
            and other.binding.offset == item.binding.offset
            and _covers(parents, other.scope, item.scope)
            for other in assertions
        )

    return [
        Violation(
            path,
            case.body_line + line_number(body, item.offset) - 1,
            "horizontal-only-fit",
            message,
        )
        for item in assertions
        if item.property == "fits"
        and paired(item, "lines")
        and not paired(item, "fitsVertically")
        and item.binding.helper not in combined_helpers
    ]


def scan(path: str, text: str, cases: list[TestCase]) -> list[Violation]:
    """Check wrapped text-fit assertions in the test callbacks."""
    combined_helpers = combined_fit_helpers(mask_non_code(text))
    return [
        violation
        for case in cases
        for violation in horizontal_only_fit_violations(path, case, combined_helpers)
    ]

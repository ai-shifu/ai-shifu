"""Reject wrapped text-fit checks without vertical bounds."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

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
    "bad/conditional-return-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/conditional-reassign-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/regex-route-phone-note-fit.spec.ts": "horizontal-only-fit",
    "bad/test-each-phone-note-fit.spec.ts": "horizontal-only-fit",
    "bad/it-each-phone-note-fit.spec.ts": "horizontal-only-fit",
    "bad/reassigned-vertical-fit.spec.ts": "horizontal-only-fit",
    "bad/shadowed-combined-fit.spec.ts": "horizontal-only-fit",
    "good/annotated-typed-combined-fit.spec.ts": "",
    "good/continue-rejoins-after-loop.spec.ts": "",
    "good/enclosing-block-fit.spec.ts": "",
    "good/exclusive-branch-fit.spec.ts": "",
    "good/typed-combined-fit.spec.ts": "",
    "good/outer-combined-fit.spec.ts": "",
    "good/commented-test.spec.ts": "",
    "good/unrelated-fit.spec.ts": "",
    "good/single-line-title.spec.ts": "",
    "good/phone-note-fit.spec.ts": "",
}

_DECL_RE = re.compile(
    r"(?:const|let|var)\s+(?P<binding>[\w$]+)"
    r"(?:\s*:\s*[\w$.]+(?:<[^{};]+>)?)?"
    r"(?:\s*=\s*(?:await\s+)?(?P<helper>[\w$]+)\s*\()?"
)
_ASSIGN_RE = re.compile(r"(?<![\w$.])(?P<name>[A-Za-z_$][\w$]*)\s*=(?!=|>)")
_EXPECT_RE = re.compile(
    r"(?:await\s+)?expect\s*(?P<paren>\()\s*(?P<layout>[\w$]+)\s*\.\s*"
    r"(?P<property>fitsVertically|fits|lines)\s*(?=[,)])"
)
_GUARD_RE = re.compile(r"(?:&&|\|\||[?:])\s*(?:\(\s*)*(?=(?:await\s+)?expect\b)")
_DIRECT_EXPECT_RE = re.compile(
    r"\b(?:await\s+)?expect\s*\(\s*[\w$]+\s*\.\s*(?:fitsVertically|fits|lines)\b"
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
    """One positive assertion on one measured value along one execution path."""

    layout: str
    binding: LayoutBinding
    path: int
    property: str
    offset: int


@dataclass
class _Path:
    """Assertions and layout bindings that one execution path has reached."""

    bindings: dict[tuple[int, str], LayoutBinding] = field(default_factory=dict)
    seen: dict[tuple[str, int], set[str]] = field(default_factory=dict)
    helpers: dict[tuple[str, int], str | None] = field(default_factory=dict)
    fits_at: dict[tuple[str, int], int] = field(default_factory=dict)
    returned: bool = False
    resume_depth: int | None = None

    def clone(self) -> _Path:
        """Copy this path so one branch cannot change the other."""
        return _Path(
            bindings=dict(self.bindings),
            seen={key: set(value) for key, value in self.seen.items()},
            helpers=dict(self.helpers),
            fits_at=dict(self.fits_at),
            returned=self.returned,
            resume_depth=self.resume_depth,
        )


def visible_scope(
    blocks: tuple[int, ...],
    bindings: dict[tuple[int, str], LayoutBinding],
    name: str,
) -> int | None:
    """Find the nearest block declaring name."""
    return next(
        (block for block in reversed(blocks) if (block, name) in bindings), None
    )


def _is_word(body: str, cursor: int, word: str, end: int) -> bool:
    """Return whether cursor starts a whole word that finishes by end."""
    after = cursor + len(word)
    if after > end or not body.startswith(word, cursor):
        return False
    before_ok = cursor == 0 or not (
        body[cursor - 1].isalnum() or body[cursor - 1] in "_$"
    )
    after_ok = after == len(body) or not (body[after].isalnum() or body[after] in "_$")
    return before_ok and after_ok


def _skip_ws(body: str, cursor: int, end: int) -> int:
    """Return the next non-space index at or before end."""
    while cursor < end and body[cursor].isspace():
        cursor += 1
    return cursor


def _bounded_group(body: str, open_index: int, end: int) -> int:
    """Return the index after the group at open_index, never past end."""
    return min(match_group(body, open_index), end)


def _statement_end(body: str, start: int, end: int) -> int:
    """Return the index after the statement that begins at start."""
    cursor = _skip_ws(body, start, end)
    if cursor >= end:
        return end
    if body[cursor] == "{":
        return _bounded_group(body, cursor, end)
    if any(_is_word(body, cursor, word, end) for word in ("if", "for", "while")):
        paren = body.find("(", cursor, end)
        if paren == -1:
            return end
        cursor = _bounded_group(body, paren, end)
        cursor = _statement_end(body, cursor, end)
        else_at = _skip_ws(body, cursor, end)
        if _is_word(body, else_at, "else", end):
            return _statement_end(body, else_at + 4, end)
        return cursor
    while cursor < end:
        char = body[cursor]
        if char in "([{":
            cursor = _bounded_group(body, cursor, end)
            continue
        if char == ";":
            return cursor + 1
        cursor += 1
    return cursor


def _rejoin(paths: list[_Path], depth: int) -> None:
    """Resume paths whose continue or break has reached its loop exit."""
    for path in paths:
        if (
            not path.returned
            and path.resume_depth is not None
            and depth <= path.resume_depth
        ):
            path.resume_depth = None


def _effects_enabled(path: _Path, depth: int) -> bool:
    """Return whether this path still executes statements at depth."""
    if path.returned:
        return False
    return path.resume_depth is None or depth <= path.resume_depth


def _dedupe(paths: list[_Path]) -> list[_Path]:
    """Collapse paths that carry the same bindings and assertions."""
    unique: dict[tuple[object, ...], _Path] = {}
    for path in paths:
        signature = (
            path.returned,
            path.resume_depth,
            tuple(
                sorted(
                    (scope, name, binding.offset, binding.helper)
                    for (scope, name), binding in path.bindings.items()
                )
            ),
            tuple(
                sorted(
                    (key, tuple(sorted(props)), path.helpers.get(key))
                    for key, props in path.seen.items()
                )
            ),
        )
        unique.setdefault(signature, path)
    return list(unique.values())


def _accepts(body: str, expect: re.Match[str]) -> str | None:
    """Return the property when expect is a passing fit or a wrapping line count."""
    end = match_group(body, expect.start("paren"))
    prop = expect["property"]
    if prop == "lines":
        count = LINE_COUNT_MATCHER_RE.match(body, end)
        if count is None or int(count["count"]) < (2 if count["inclusive"] else 1):
            return None
        return prop
    if PASSING_MATCHER_RE.match(body, end) is None:
        return None
    return prop


def _record(
    path: _Path, blocks: tuple[int, ...], layout: str, prop: str, offset: int
) -> None:
    """Remember one assertion against the layout value this path currently holds."""
    scope = visible_scope(blocks, path.bindings, layout)
    binding = path.bindings[scope, layout] if scope is not None else LayoutBinding(-1)
    key = (layout, binding.offset)
    path.seen.setdefault(key, set()).add(prop)
    path.helpers[key] = binding.helper
    if prop == "fits":
        path.fits_at.setdefault(key, offset)


def _declare(
    paths: list[_Path], blocks: tuple[int, ...], depth: int, decl: re.Match[str]
) -> None:
    """Bind a local, keeping the initializer helper across a type annotation."""
    name = decl["binding"]
    helper = decl["helper"]
    scope = blocks[-1] if blocks else -1
    for path in paths:
        if not _effects_enabled(path, depth):
            continue
        resolved = helper
        if resolved and visible_scope(blocks, path.bindings, resolved) is not None:
            resolved = None
        path.bindings[scope, name] = LayoutBinding(decl.start(), resolved)


def _assign(
    paths: list[_Path], blocks: tuple[int, ...], depth: int, assign: re.Match[str]
) -> None:
    """Start a new binding on each path that executes this assignment."""
    name = assign["name"]
    for path in paths:
        if not _effects_enabled(path, depth):
            continue
        scope = visible_scope(blocks, path.bindings, name)
        if scope is None:
            continue
        path.bindings[scope, name] = LayoutBinding(assign.start())


def _skip_nested_function(body: str, cursor: int, end: int) -> int | None:
    """Return the index after a nested function, or None when cursor is not one."""
    if body.startswith("=>", cursor):
        brace = _skip_ws(body, cursor + 2, end)
        if brace < end and body[brace] == "{":
            return _bounded_group(body, brace, end)
        return cursor + 2
    if not _is_word(body, cursor, "function", end):
        return None
    paren = body.find("(", cursor, end)
    brace = body.find("{", cursor, end)
    if paren != -1 and (brace == -1 or paren < brace):
        brace = body.find("{", _bounded_group(body, paren, end), end)
    if brace != -1:
        return _bounded_group(body, brace, end)
    return cursor + len("function")


def _walk(
    body: str,
    start: int,
    end: int,
    paths: list[_Path],
    depth: int,
    loop_resume_at: int | None,
    blocks: tuple[int, ...],
) -> list[_Path]:
    """Execute body[start:end], forking paths at branches and exits."""
    cursor = start
    while cursor < end:
        _rejoin(paths, depth)
        cursor = _skip_ws(body, cursor, end)
        if cursor >= end:
            break
        if paths and not any(_effects_enabled(path, depth) for path in paths):
            nxt = _statement_end(body, cursor, end)
            cursor = nxt if nxt > cursor else cursor + 1
            continue
        if body[cursor] == "{":
            close = _bounded_group(body, cursor, end)
            interior_end = close - 1 if close > cursor else cursor
            paths = _walk(
                body,
                cursor + 1,
                interior_end,
                paths,
                depth + 1,
                loop_resume_at,
                (*blocks, cursor),
            )
            cursor = close if close > cursor else cursor + 1
            continue
        nested = _skip_nested_function(body, cursor, end)
        if nested is not None:
            cursor = nested if nested > cursor else cursor + 1
            continue
        if _is_word(body, cursor, "if", end):
            cursor, paths = _apply_if(
                body, cursor, end, paths, depth, loop_resume_at, blocks
            )
            continue
        if _is_word(body, cursor, "for", end) or _is_word(body, cursor, "while", end):
            cursor, paths = _apply_loop(body, cursor, end, paths, depth, blocks)
            continue
        jumped = _apply_jump(body, cursor, end, paths, depth, loop_resume_at)
        if jumped is not None:
            cursor = jumped
            continue
        declared = _apply_declaration(body, cursor, end, paths, depth, blocks)
        if declared is not None:
            cursor = declared
            continue
        guarded = _apply_guard(body, cursor, end, paths, depth, blocks)
        if guarded is not None:
            cursor, paths = guarded
            continue
        expect = _EXPECT_RE.match(body, cursor)
        if expect is not None and expect.start() == cursor and expect.end() <= end:
            prop = _accepts(body, expect)
            if prop is not None:
                for path in paths:
                    if _effects_enabled(path, depth):
                        _record(path, blocks, expect["layout"], prop, expect.start())
            cursor = match_group(body, expect.start("paren"))
            continue
        assign = _ASSIGN_RE.match(body, cursor)
        if assign is not None and assign.start() == cursor and assign.end() <= end:
            _assign(paths, blocks, depth, assign)
            cursor = assign.end()
            continue
        cursor += 1
    return paths


def _apply_if(
    body: str,
    cursor: int,
    end: int,
    paths: list[_Path],
    depth: int,
    loop_resume_at: int | None,
    blocks: tuple[int, ...],
) -> tuple[int, list[_Path]]:
    """Fork the current paths through the then branch and the else branch."""
    paren = body.find("(", cursor, end)
    if paren == -1:
        return end, paths
    after_cond = _bounded_group(body, paren, end)
    then_start = _skip_ws(body, after_cond, end)
    then_end = _statement_end(body, then_start, end)
    then_paths = _walk(
        body,
        then_start,
        then_end,
        [path.clone() for path in paths],
        depth,
        loop_resume_at,
        blocks,
    )
    else_at = _skip_ws(body, then_end, end)
    if not _is_word(body, else_at, "else", end):
        return then_end, _dedupe(then_paths + [path.clone() for path in paths])
    else_start = _skip_ws(body, else_at + 4, end)
    else_end = _statement_end(body, else_start, end)
    else_paths = _walk(
        body,
        else_start,
        else_end,
        [path.clone() for path in paths],
        depth,
        loop_resume_at,
        blocks,
    )
    return else_end, _dedupe(then_paths + else_paths)


def _apply_loop(
    body: str,
    cursor: int,
    end: int,
    paths: list[_Path],
    depth: int,
    blocks: tuple[int, ...],
) -> tuple[int, list[_Path]]:
    """Visit the loop body once; continue and break rejoin after the loop."""
    paren = body.find("(", cursor, end)
    if paren == -1:
        return end, paths
    after_header = _bounded_group(body, paren, end)
    body_end = _statement_end(body, after_header, end)
    # Resume depth is the depth of the code that contains the loop.
    updated = _walk(body, after_header, body_end, paths, depth, depth, blocks)
    return body_end, updated


def _apply_jump(
    body: str,
    cursor: int,
    end: int,
    paths: list[_Path],
    depth: int,
    loop_resume_at: int | None,
) -> int | None:
    """Mark paths that leave at continue, break, or return. Return the next index."""
    keyword = next(
        (
            word
            for word in ("continue", "break", "return")
            if _is_word(body, cursor, word, end)
        ),
        None,
    )
    if keyword is None or (cursor and body[cursor - 1] == "."):
        return None
    for path in paths:
        if not _effects_enabled(path, depth):
            continue
        if keyword == "return" or loop_resume_at is None:
            path.returned = True
        else:
            path.resume_depth = loop_resume_at
    nxt = _statement_end(body, cursor, end)
    return nxt if nxt > cursor else cursor + len(keyword)


def _apply_declaration(
    body: str,
    cursor: int,
    end: int,
    paths: list[_Path],
    depth: int,
    blocks: tuple[int, ...],
) -> int | None:
    """Record a const, let, or var binding when one starts at cursor."""
    if not any(_is_word(body, cursor, word, end) for word in ("const", "let", "var")):
        return None
    decl = _DECL_RE.match(body, cursor)
    if decl is None or decl.start() != cursor or decl.end() > end:
        return None
    _declare(paths, blocks, depth, decl)
    return decl.end()


def _apply_guard(
    body: str,
    cursor: int,
    end: int,
    paths: list[_Path],
    depth: int,
    blocks: tuple[int, ...],
) -> tuple[int, list[_Path]] | None:
    """Fork a short-circuit or ternary assertion so the other path skips it."""
    guard = _GUARD_RE.match(body, cursor)
    if guard is None or guard.end() > end:
        return None
    expect = _EXPECT_RE.match(body, guard.end())
    if expect is None or expect.end() > end:
        return None
    prop = _accepts(body, expect)
    if prop is None:
        return match_group(body, expect.start("paren")), paths
    nxt: list[_Path] = []
    for path in paths:
        if not _effects_enabled(path, depth):
            nxt.append(path)
            continue
        taken = path.clone()
        _record(taken, blocks, expect["layout"], prop, expect.start())
        nxt.append(taken)
        nxt.append(path)
    return match_group(body, expect.start("paren")), _dedupe(nxt)


def fit_assertions(body: str) -> list[FitAssertion]:
    """Find positive fit assertions and wrapping line counts on each path."""
    if _DIRECT_EXPECT_RE.search(body) is None:
        return []
    paths = _walk(body, 0, len(body), [_Path()], 0, None, (-1,))
    assertions: list[FitAssertion] = []
    for path_id, path in enumerate(paths):
        for (layout, offset), props in path.seen.items():
            binding = LayoutBinding(offset, path.helpers.get((layout, offset)))
            assertions.extend(
                FitAssertion(
                    layout,
                    binding,
                    path_id,
                    prop,
                    path.fits_at.get((layout, offset), offset),
                )
                for prop in props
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
    by_path: dict[int, list[FitAssertion]] = {}
    for item in fit_assertions(body):
        by_path.setdefault(item.path, []).append(item)
    message = (
        "This fit check only compares horizontal edges, so a clipped note still "
        "passes while its extra lines stay in the DOM. Assert each fragment's top "
        "and bottom against the element's visible bounds, separate from the page viewport."
    )
    violations: list[Violation] = []
    reported: set[int] = set()
    for items in by_path.values():
        wrapped = {
            (item.layout, item.binding.offset)
            for item in items
            if item.property == "lines"
        }
        vertical = {
            (item.layout, item.binding.offset)
            for item in items
            if item.property == "fitsVertically"
        }
        for item in items:
            key = (item.layout, item.binding.offset)
            if item.property != "fits" or key not in wrapped or key in vertical:
                continue
            if item.binding.helper in combined_helpers or item.offset in reported:
                continue
            reported.add(item.offset)
            violations.append(
                Violation(
                    path,
                    case.body_line + line_number(body, item.offset) - 1,
                    "horizontal-only-fit",
                    message,
                )
            )
    return violations


def scan(path: str, text: str, cases: list[TestCase]) -> list[Violation]:
    """Check wrapped text-fit assertions in the test callbacks."""
    combined_helpers = combined_fit_helpers(mask_non_code(text))
    return [
        violation
        for case in cases
        for violation in horizontal_only_fit_violations(path, case, combined_helpers)
    ]

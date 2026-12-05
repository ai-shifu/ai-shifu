#!/usr/bin/env python3
"""Ratchet: no new one-language label in the Web frontend.

User-facing labels belong in ``src/i18n/`` and are read with ``t()``. A string
literal on a label attribute or between tags is one language only. Existing
literals are grandfathered in ``docs/generated/frontend-hardcoded-label-baseline.json``.
The baseline never grows.

Usage:
    python scripts/check_frontend_hardcoded_labels.py
    python scripts/check_frontend_hardcoded_labels.py --update
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_SRC = REPO_ROOT / "src" / "web" / "src"
BASELINE_PATH = (
    REPO_ROOT / "docs" / "generated" / "frontend-hardcoded-label-baseline.json"
)

LABEL_ATTRS = (
    "aria-label",
    "aria-description",
    "aria-placeholder",
    "aria-roledescription",
    "aria-valuetext",
    "alt",
    "placeholder",
    "title",
)
ATTR_PATTERN = "|".join(LABEL_ATTRS)
QUOTED = r"(?P<q>['\"])(?P<text>(?:\\.|(?!(?P=q)).)*)(?P=q)"
ATTR_LITERAL = re.compile(
    rf"(?<![-\w.])(?P<attr>{ATTR_PATTERN})\s*=\s*{QUOTED}",
)
ATTR_EXPR_OPEN = re.compile(
    rf"(?<![-\w.])(?P<attr>{ATTR_PATTERN})\s*=\s*\{{",
)
_COMPARISON_BEFORE = re.compile(r"(?:===|!==|==|!=|>=|<=|>|<)\s*$")
_COMPARISON_AFTER = re.compile(r"^\s*(?:===|!==|==|!=|>=|<=|>|<)")
# The "<" must open a tag (`<Icon`) or a closing tag (`</button`). A comparison
# such as `count, next < limit` is not visible text. `&` and `,` stay out of
# CODE_MARK so "Save & Continue" and "Hello, world!" are labels; a span that
# starts with those marks is a type continuation (`& VariantProps`).
JSX_TEXT = re.compile(
    r">([^<>{}]*[^\W\d_][^<>{}]*)<(?=/|[^\W\d_])",
    re.UNICODE,
)
JSX_TEXT_BEFORE_EXPR = re.compile(
    r">([^<>{}]*[^\W\d_][^<>{}]*)\{",
    re.UNICODE,
)
JSX_TEXT_AFTER_EXPR = re.compile(
    r"\}([^<>{}]*[^\W\d_][^<>{}]*)<(?=/|[^\W\d_])",
    re.UNICODE,
)
HAS_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
CODE_MARK = re.compile(
    r"[(){}\[\];=|]|=>|&&|\|\||\bextends\b|\bPromise\b|\bvoid\b|"
    r"\bstring\b|\bboolean\b|\bnumber\b|\bnull\b|\bundefined\b|"
    r"\bReact\b|ComponentProps|RefAttributes|HTMLAttributes"
)

SKIP_PARTS = {"__tests__", "node_modules"}
SKIP_SUFFIXES = (
    ".test.tsx",
    ".test.jsx",
    ".spec.tsx",
    ".spec.jsx",
    ".test-support.tsx",
    ".test-support.jsx",
)


def _normalize(text: str) -> str:
    rendered = (
        text.replace("&amp;", "&")
        .replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&#39;", "'")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("\\n", " ")
        .replace("\\'", "'")
    )
    return " ".join(rendered.split())


def _is_label(text: str) -> bool:
    cleaned = _normalize(text)
    if not cleaned or not HAS_LETTER.search(cleaned):
        return False
    if cleaned.startswith(("http://", "https://", "/", "./", "../")):
        return False
    return not any(
        token in cleaned for token in ("=>", "import ", "function ", "const ")
    )


def _is_code_text(text: str) -> bool:
    if text.startswith(("&", ",")):
        return True
    return CODE_MARK.search(text) is not None


def _skip_quoted(source: str, index: int) -> int:
    quote = source[index]
    index += 1
    size = len(source)
    while index < size:
        if source[index] == "\\":
            index += 2
            continue
        if source[index] == quote:
            return index + 1
        index += 1
    return size


_JSX_KEYWORDS = frozenset(
    {
        "await",
        "case",
        "delete",
        "do",
        "else",
        "new",
        "return",
        "throw",
        "typeof",
        "void",
        "yield",
    }
)


def _previous_word(source: str, index: int) -> str:
    prev = index - 1
    while prev >= 0 and source[prev] in " \t\r\n":
        prev -= 1
    if prev < 0 or not (source[prev].isalnum() or source[prev] in "_$"):
        return ""
    end = prev + 1
    while prev >= 0 and (source[prev].isalnum() or source[prev] in "_$"):
        prev -= 1
    return source[prev + 1 : end]


def _is_type_argument(source: str, index: int) -> bool:
    word = _previous_word(source, index)
    return bool(word) and word not in _JSX_KEYWORDS


def _starts_jsx_tag(source: str, index: int, *, in_text: bool = False) -> bool:
    if index >= len(source) or source[index] != "<":
        return False
    nxt = index + 1
    if nxt >= len(source):
        return False
    if source[nxt] not in "/>" and not (source[nxt].isalpha() or source[nxt] in "_$"):
        return False
    # JSX text can abut a tag (`Read<strong>`, `wait</button>`). The
    # preceding-character guard applies only in JavaScript context.
    if in_text:
        return True
    if _is_type_argument(source, index):
        return False
    return not (
        index > 0 and (source[index - 1].isalnum() or source[index - 1] in "_$.")
    )


def _matching_lt(expr: str, gt_index: int) -> int:
    depth = 0
    index = gt_index
    while index >= 0:
        char = expr[index]
        if char == ">":
            depth += 1
        elif char == "<":
            depth -= 1
            if depth == 0:
                return index
        index -= 1
    return -1


def _preceded_by_call(expr: str, index: int) -> bool:
    prev = index - 1
    while prev >= 0 and expr[prev] in " \t\r\n":
        prev -= 1
    if prev < 0:
        return False
    if expr[prev] == ">":
        opened = _matching_lt(expr, prev)
        if opened < 0:
            return False
        prev = opened - 1
        while prev >= 0 and expr[prev] in " \t\r\n":
            prev -= 1
    return prev >= 0 and (expr[prev].isalnum() or expr[prev] in "_$.")


def _match_paren(expr: str, open_index: int) -> int:
    depth = 0
    index = open_index
    size = len(expr)
    quote = ""
    while index < size:
        char = expr[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "'\"`":
            quote = char
            index += 1
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return size


def _blank_ranges(expr: str) -> list[tuple[int, int]]:
    """Spans that are ternary conditions or arguments to a call."""
    ranges: list[tuple[int, int]] = []
    size = len(expr)
    index = 0
    boundaries = [0]
    questions: list[list[int]] = [[]]
    saw_ternary = [False]
    while index < size:
        char = expr[index]
        if char in "'\"`":
            index = _skip_quoted(expr, index)
            continue
        if char == "(" and _preceded_by_call(expr, index):
            end = _match_paren(expr, index)
            ranges.append((index + 1, max(index + 1, end - 1)))
            index = end
            continue
        if char in "([{":
            boundaries.append(index + 1)
            questions.append([])
            saw_ternary.append(False)
            index += 1
            continue
        if char in ")]}" and len(boundaries) > 1:
            finished = saw_ternary.pop()
            boundaries.pop()
            questions.pop()
            # A finished `(cond ? a : b)` starts the next condition after
            # the group. A group that is still inside the condition, such
            # as `(mode === ('edit')) ?`, must stay inside that condition.
            if finished and char == ")":
                boundaries[-1] = index + 1
            index += 1
            continue
        if char == ",":
            boundaries[-1] = index + 1
            index += 1
            continue
        if char == "?" and index + 1 < size and expr[index + 1] == "?":
            index += 2
            continue
        if char == "?" and not (index + 1 < size and expr[index + 1] == "."):
            ranges.append((boundaries[-1], index))
            questions[-1].append(index)
            saw_ternary[-1] = True
            boundaries[-1] = index + 1
            index += 1
            continue
        if char == ":" and questions[-1]:
            questions[-1].pop()
            boundaries[-1] = index + 1
            index += 1
            continue
        index += 1
    return ranges


def _read_braced(source: str, open_index: int) -> str:
    depth = 0
    index = open_index
    size = len(source)
    quote = ""
    while index < size:
        char = source[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "'\"`":
            quote = char
            index += 1
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[open_index + 1 : index]
        index += 1
    return source[open_index + 1 :]


def _result_literals(expr: str) -> list[str]:
    blocked = _blank_ranges(expr)
    literals: list[str] = []
    index = 0
    size = len(expr)
    while index < size:
        if expr[index] not in "'\"`":
            index += 1
            continue
        end = _skip_quoted(expr, index)
        if end <= index or end > size or expr[end - 1] != expr[index]:
            break
        body = expr[index + 1 : end - 1]
        # A template with `${...}` is not one static label.
        if expr[index] == "`" and "${" in body:
            index = end
            continue
        if any(start < end and index < stop for start, stop in blocked):
            index = end
            continue
        if _COMPARISON_BEFORE.search(expr[:index]) or _COMPARISON_AFTER.search(
            expr[end:]
        ):
            index = end
            continue
        literals.append(body)
        index = end
    return literals


def _split_top_ternary(expr: str) -> tuple[str, str] | None:
    """Return the two result branches of a top-level ternary."""
    depth = 0
    questions = 0
    question_at: int | None = None
    index = 0
    size = len(expr)
    while index < size:
        char = expr[index]
        if char in "'\"`":
            index = _skip_quoted(expr, index)
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and char == "?" and index + 1 < size and expr[index + 1] == "?":
            index += 2
            continue
        elif (
            depth == 0
            and char == "?"
            and not (index + 1 < size and expr[index + 1] == ".")
        ):
            if questions == 0:
                question_at = index
            questions += 1
        elif depth == 0 and char == ":" and questions:
            questions -= 1
            if questions == 0 and question_at is not None:
                return expr[question_at + 1 : index], expr[index + 1 :]
        index += 1
    return None


def _split_top(expr: str, operators: tuple[str, ...]) -> list[str] | None:
    depth = 0
    start = 0
    parts: list[str] = []
    index = 0
    size = len(expr)
    while index < size:
        char = expr[index]
        if char in "'\"`":
            index = _skip_quoted(expr, index)
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and any(expr.startswith(op, index) for op in operators):
            op = next(item for item in operators if expr.startswith(item, index))
            parts.append(expr[start:index])
            index += len(op)
            start = index
            continue
        index += 1
    if not parts:
        return None
    parts.append(expr[start:])
    return parts


def _whole_literal(expr: str) -> str | None:
    stripped = expr.strip()
    if len(stripped) < 2 or stripped[0] not in "'\"`":
        return None
    end = _skip_quoted(stripped, 0)
    if end != len(stripped) or stripped[end - 1] != stripped[0]:
        return None
    body = stripped[1:-1]
    if stripped[0] == "`" and "${" in body:
        return None
    return body


def _whole_call(expr: str) -> bool:
    stripped = expr.strip()
    if not stripped or not (stripped[0].isalpha() or stripped[0] in "_$"):
        return False
    index = 0
    size = len(stripped)
    while index < size and (stripped[index].isalnum() or stripped[index] in "._$"):
        index += 1
    while index < size and stripped[index] in " \t\r\n":
        index += 1
    if index < size and stripped[index] == "<":
        close = stripped.find(">", index)
        if close < 0:
            return False
        index = close + 1
        while index < size and stripped[index] in " \t\r\n":
            index += 1
    if index >= size or stripped[index] != "(":
        return False
    end = _match_paren(stripped, index)
    return end >= size or not stripped[end:].strip()


def _result_leaves(expr: str) -> list[str]:
    """Return the string results a JSX child expression can render."""
    current = expr.strip()
    if not current:
        return []
    if current[0] == "(" and _match_paren(current, 0) == len(current):
        return _result_leaves(current[1:-1])
    ternary = _split_top_ternary(current)
    if ternary is not None:
        yes, no = ternary
        return _result_leaves(yes) + _result_leaves(no)
    for operators in (("||", "??"), ("&&",)):
        parts = _split_top(current, operators)
        if parts is not None:
            leaves: list[str] = []
            for part in parts:
                leaves.extend(_result_leaves(part))
            return leaves
    if _whole_call(current):
        return []
    literal = _whole_literal(current)
    if literal is None:
        return []
    return [literal]


def _template_end(source: str, index: int) -> int:
    """Index just after the template literal that starts at ``index``."""
    cursor = index + 1
    size = len(source)
    while cursor < size:
        char = source[cursor]
        if char == "\\":
            cursor += 2
            continue
        if char == "`":
            return cursor + 1
        if source.startswith("${", cursor):
            cursor = _brace_end(source, cursor + 1)
            continue
        cursor += 1
    return size


def _brace_end(source: str, open_brace: int) -> int:
    """Index just after the ``}`` matching ``source[open_brace]``."""
    depth = 0
    cursor = open_brace
    size = len(source)
    while cursor < size:
        char = source[cursor]
        if char in "'\"":
            cursor = _skip_quoted(source, cursor)
            continue
        if char == "`":
            cursor = _template_end(source, cursor)
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return cursor + 1
        cursor += 1
    return size


def _absorb_template(
    source: str,
    start: int,
    end: int,
    openers: set[int],
    texts: list[tuple[int, int]],
    surfaces: list[tuple[int, int]],
) -> None:
    """Scan HTML inside one template without letting its tags escape it."""
    body_start = start + 1
    body_end = max(body_start, end - 1)
    chars = list(source[body_start:body_end])
    interpolations: list[tuple[int, int]] = []
    cursor = 0
    while cursor < len(chars):
        if chars[cursor] == "\\":
            if cursor + 1 < len(chars):
                chars[cursor + 1] = " "
            cursor += 2
            continue
        if (
            cursor + 1 < len(chars)
            and chars[cursor] == "$"
            and chars[cursor + 1] == "{"
        ):
            brace = body_start + cursor + 1
            close = _brace_end(source, brace)
            rel_close = close - body_start
            for pos in range(cursor, min(rel_close, len(chars))):
                if chars[pos] != "\n":
                    chars[pos] = " "
            if brace + 1 < close - 1:
                interpolations.append((brace + 1, close - 1))
            cursor = max(rel_close, cursor + 1)
            continue
        cursor += 1

    def absorb(fragment: str, offset: int) -> None:
        nested_openers, nested_texts, nested_surfaces = _opening_tags(fragment)
        openers.update(item + offset for item in nested_openers)
        texts.extend((left + offset, right + offset) for left, right in nested_texts)
        surfaces.extend(
            (left + offset, right + offset) for left, right in nested_surfaces
        )

    absorb("".join(chars), body_start)
    for left, right in interpolations:
        absorb(source[left:right], left)


def _jsx_text_end(source: str, index: int) -> int:
    size = len(source)
    while index < size:
        if source.startswith("{/*", index):
            end = source.find("*/}", index + 3)
            index = size if end < 0 else end + 3
            continue
        if _starts_jsx_tag(source, index, in_text=True):
            return index
        index += 1
    return size


def _opening_tags(
    source: str,
) -> tuple[set[int], list[tuple[int, int]], list[tuple[int, int]]]:
    """`>` indexes that open JSX text, those text spans, and attribute surfaces."""
    openers: set[int] = set()
    texts: list[tuple[int, int]] = []
    surfaces: list[tuple[int, int]] = []
    size = len(source)

    def add_text(start: int, opener: int) -> None:
        texts.append((start, _jsx_text_end(source, start)))
        openers.add(opener)

    def parse_tag(start: int) -> tuple[int, bool]:
        cursor = start + 1
        quote = ""
        braces = 0
        surface_at: int | None = None

        def close_surface(at: int) -> None:
            nonlocal surface_at
            if surface_at is not None and at > surface_at:
                surfaces.append((surface_at, at))
            surface_at = None

        while cursor < size:
            char = source[cursor]
            if quote:
                if char == "\\":
                    cursor += 2
                    continue
                if char == quote:
                    quote = ""
                cursor += 1
                continue
            if braces == 0 and char in "'\"`":
                close_surface(cursor)
                quote = char
                cursor += 1
                continue
            if char == "{":
                if braces == 0:
                    close_surface(cursor)
                braces += 1
                cursor += 1
                continue
            if char == "}" and braces:
                braces -= 1
                cursor += 1
                continue
            if (
                braces
                and _starts_jsx_tag(source, cursor, in_text=False)
                and cursor + 1 < size
                and source[cursor + 1] != "/"
            ):
                cursor, _nested_closed = parse_tag(cursor)
                continue
            if char == ">" and braces == 0:
                close_surface(cursor)
                return cursor + 1, cursor > 0 and source[cursor - 1] == "/"
            if braces == 0 and surface_at is None:
                surface_at = cursor
            cursor += 1
        close_surface(size)
        return size, False

    index = 0
    depth = 0
    expr_depth = 0
    opened_at: list[int] = []

    def in_parent_text() -> bool:
        return bool(opened_at) and opened_at[-1] == expr_depth

    while index < size:
        if expr_depth == 0 and depth == 0 and source[index] == "`":
            end = _template_end(source, index)
            _absorb_template(source, index, end, openers, texts, surfaces)
            index = end
            continue
        if expr_depth == 0 and depth == 0 and source[index] in "'\"":
            index = _skip_quoted(source, index)
            continue
        if expr_depth and source[index] in "'\"`":
            index = _skip_quoted(source, index)
            continue
        in_text = depth > 0 and expr_depth == 0
        if _starts_jsx_tag(source, index, in_text=in_text):
            if index + 1 < size and source[index + 1] == "/":
                closer = source.find(">", index)
                index = size if closer < 0 else closer + 1
                if opened_at:
                    opened_at.pop()
                depth = max(0, depth - 1)
                if in_parent_text() and closer >= 0:
                    add_text(index, closer)
                continue
            next_index, self_closing = parse_tag(index)
            opener = next_index - 1
            opens_text = 0 <= opener < size and source[opener] == ">"
            if not self_closing:
                depth += 1
                opened_at.append(expr_depth)
                if opens_text:
                    add_text(next_index, opener)
            elif in_parent_text() and opens_text:
                add_text(next_index, opener)
            index = next_index
            continue
        if depth > 0 and source[index] == "{":
            expr_depth += 1
            index += 1
            continue
        if expr_depth and source[index] == "}":
            expr_depth -= 1
            index += 1
            continue
        index += 1
    return openers, texts, surfaces


def _drop_comment(source: str, index: int, out: list[str]) -> int | None:
    size = len(source)
    if source.startswith("/*", index):
        end = source.find("*/", index + 2)
        out.append(" ")
        return size if end < 0 else end + 2
    if source.startswith("//", index):
        end = source.find("\n", index)
        out.append("\n" if end >= 0 else "")
        return size if end < 0 else end + 1
    return None


def _copy_opening_tag(source: str, index: int, out: list[str]) -> tuple[int, bool]:
    """Copy one opening tag and drop comments that sit outside its strings."""
    size = len(source)
    out.append("<")
    index += 1
    quote = ""
    braces = 0
    while index < size:
        if quote:
            if source[index] == "\\":
                out.append(source[index : index + 2])
                index += 2
                continue
            out.append(source[index])
            if source[index] == quote:
                quote = ""
            index += 1
            continue
        if source[index] in "'\"`":
            quote = source[index]
            out.append(quote)
            index += 1
            continue
        skipped = _drop_comment(source, index, out)
        if skipped is not None:
            index = skipped
            continue
        if source[index] == "{":
            braces += 1
        elif source[index] == "}" and braces:
            braces -= 1
        elif source[index] == ">" and braces == 0:
            out.append(">")
            return index + 1, index > 0 and source[index - 1] == "/"
        out.append(source[index])
        index += 1
    return size, False


def _strip_comments(source: str) -> str:
    """Drop source comments while leaving strings and JSX text intact."""
    out: list[str] = []
    index = 0
    size = len(source)
    depth = 0
    while index < size:
        if depth == 0 and source[index] in "'\"`":
            end = _skip_quoted(source, index)
            out.append(source[index:end])
            index = end
            continue
        if depth == 0:
            skipped = _drop_comment(source, index, out)
            if skipped is not None:
                index = skipped
                continue
        if depth > 0 and source.startswith("{/*", index):
            end = source.find("*/}", index + 3)
            out.append(" ")
            index = size if end < 0 else end + 3
            continue
        if _starts_jsx_tag(source, index, in_text=depth > 0):
            if index + 1 < size and source[index + 1] == "/":
                end = source.find(">", index)
                stop = size if end < 0 else end + 1
                out.append(source[index:stop])
                index = stop
                depth = max(0, depth - 1)
                continue
            index, self_closing = _copy_opening_tag(source, index, out)
            if not self_closing:
                depth += 1
            continue
        out.append(source[index])
        index += 1
    return "".join(out)


def label_occurrences(source: str) -> list[tuple[str, str]]:
    """Return ``(kind, text)`` for hardcoded labels in one component source."""
    code = _strip_comments(source)
    found: list[tuple[str, str]] = []
    text_openers, text_spans, surfaces = _opening_tags(code)

    def in_surface(position: int) -> bool:
        return any(start <= position < end for start, end in surfaces)

    def in_jsx_text(position: int) -> bool:
        return any(start <= position < end for start, end in text_spans)

    for match in ATTR_LITERAL.finditer(code):
        if not in_surface(match.start()):
            continue
        text = _normalize(match.group("text"))
        if _is_label(text):
            found.append((match.group("attr"), text))
    for match in ATTR_EXPR_OPEN.finditer(code):
        if not in_surface(match.start()):
            continue
        expr = _read_braced(code, match.end() - 1)
        for literal in _result_literals(expr):
            text = _normalize(literal)
            if _is_label(text):
                found.append((match.group("attr"), text))
    for match in JSX_TEXT.finditer(code):
        text = _normalize(match.group(1))
        if _is_label(text) and match.start() in text_openers:
            found.append(("text", text))
    for match in JSX_TEXT_BEFORE_EXPR.finditer(code):
        text = _normalize(match.group(1))
        if (
            _is_label(text)
            and match.start() in text_openers
            and not _is_code_text(text)
        ):
            found.append(("text", text))
    for match in JSX_TEXT_AFTER_EXPR.finditer(code):
        text = _normalize(match.group(1))
        if _is_label(text) and in_jsx_text(match.start()) and not _is_code_text(text):
            found.append(("text", text))
    for start, end in text_spans:
        cursor = start
        while cursor < end:
            if code.startswith("{/*", cursor):
                close = code.find("*/}", cursor + 3)
                cursor = end if close < 0 else min(end, close + 3)
                continue
            if code[cursor] != "{":
                cursor += 1
                continue
            expr = _read_braced(code, cursor)
            for literal in _result_leaves(expr):
                text = _normalize(literal)
                if _is_label(text):
                    found.append(("text", text))
            cursor += len(expr) + 2
    return found


def _is_skipped(path: Path) -> bool:
    if path.suffix not in {".tsx", ".jsx"}:
        return True
    if path.name.endswith(SKIP_SUFFIXES):
        return True
    return bool(SKIP_PARTS.intersection(path.parts))


def scan(web_src: Path = WEB_SRC) -> dict[str, dict[str, int]]:
    """Count hardcoded labels in production frontend components."""
    counts: dict[str, Counter[str]] = {}
    if not web_src.exists():
        return {}
    for path in sorted(web_src.rglob("*")):
        if not path.is_file() or _is_skipped(path):
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except OSError:
            continue
        occurrences = label_occurrences(source)
        if not occurrences:
            continue
        rel = path.relative_to(web_src.parents[2]).as_posix()
        bucket = counts.setdefault(rel, Counter())
        for kind, text in occurrences:
            bucket[f"{kind}\t{text}"] += 1
    return {rel: dict(sorted(bucket.items())) for rel, bucket in sorted(counts.items())}


def _flat(counts: dict[str, dict[str, int]]) -> Counter[tuple[str, str]]:
    flat: Counter[tuple[str, str]] = Counter()
    for rel, labels in counts.items():
        for key, count in labels.items():
            flat[(rel, key)] = count
    return flat


def compare(
    current: dict[str, dict[str, int]], baseline: dict[str, dict[str, int]]
) -> tuple[list[str], list[str]]:
    """Return regression lines and labels that disappeared."""
    current_flat = _flat(current)
    baseline_flat = _flat(baseline)
    regressions = []
    for key, count in sorted(current_flat.items()):
        previous = baseline_flat.get(key, 0)
        if count > previous:
            rel, label = key
            kind, text = label.split("\t", 1)
            regressions.append(
                f"{rel}: {previous} -> {count} {kind} {text!r}. "
                "Pass the wording through t() and add it to every locale "
                "under src/i18n/. Do not hardcode a label in one language."
            )
    removed = []
    for key, count in sorted(baseline_flat.items()):
        if current_flat.get(key, 0) < count:
            rel, label = key
            kind, text = label.split("\t", 1)
            removed.append(f"{rel}: {kind} {text!r}")
    return regressions, removed


def main() -> int:
    """Fail when a frontend component gains a one-language label."""
    current = scan()
    if "--update" in sys.argv:
        if BASELINE_PATH.exists():
            previous = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
            regressions, _removed = compare(current, previous)
            if regressions:
                print("Refusing to update: a one-language UI label was added.")
                for line in regressions:
                    print(f" - {line}")
                print(
                    "The baseline never grows. Use t() from react-i18next and "
                    "src/i18n/ instead of a string literal."
                )
                return 1
        BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
        BASELINE_PATH.write_text(
            json.dumps(current, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        total = sum(sum(labels.values()) for labels in current.values())
        print(f"Baseline updated: {BASELINE_PATH} ({total} grandfathered labels)")
        return 0

    if not BASELINE_PATH.exists():
        print(f"Missing baseline {BASELINE_PATH}. Run with --update to create it.")
        return 1

    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    regressions, removed = compare(current, baseline)
    if regressions:
        print("New one-language UI label:")
        for line in regressions:
            print(f" - {line}")
        return 1
    if removed:
        print(
            "Hardcoded UI labels decreased. Run "
            "`python scripts/check_frontend_hardcoded_labels.py --update` "
            "to ratchet the baseline down."
        )
        for line in removed:
            print(f" - {line}")
        return 1
    total = sum(sum(labels.values()) for labels in current.values())
    print(f"UI label ratchet passed ({total} grandfathered labels).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

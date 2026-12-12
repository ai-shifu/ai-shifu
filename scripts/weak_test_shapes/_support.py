"""Test callback boundaries and diagnostics for the frontend test checker."""

from __future__ import annotations

import re
from dataclasses import dataclass

TEST_NAME_RE = re.compile(r"(?:^|[^\w])(?:test|it)(?:\.(?:each|only|skip))?\s*\(")


@dataclass(frozen=True)
class TestCase:
    """One test or it callback."""

    body: str
    body_line: int


@dataclass(frozen=True)
class Violation:
    """One weak-test shape found in a file."""

    path: str
    line: int
    rule_id: str
    message: str

    def format(self) -> str:
        """Return the CI line for this violation."""
        return f"{self.path}:{self.line}: {self.rule_id}: {self.message}"


def line_number(text: str, index: int) -> int:
    """Return the 1-based line containing index."""
    return text.count("\n", 0, index) + 1


def skip_string(text: str, index: int, quote: str) -> int:
    """Return the index after a quoted string or template that starts at index."""
    cursor = index + 1
    while cursor < len(text):
        if text[cursor] == "\\":
            cursor += 2
            continue
        if quote == "`" and text.startswith("${", cursor):
            cursor = match_group(text, cursor + 1)
            continue
        if text[cursor] == quote:
            return cursor + 1
        cursor += 1
    return cursor


def skip_comment(text: str, index: int) -> int:
    """Return the index after a comment that starts at index."""
    if text.startswith("//", index):
        newline = text.find("\n", index)
        return len(text) if newline == -1 else newline
    end = text.find("*/", index + 2)
    return len(text) if end == -1 else end + 2


def skip_regex(text: str, index: int) -> int:
    """Return the index after a regex literal that starts at index."""
    cursor = index + 1
    in_class = False
    while cursor < len(text):
        char = text[cursor]
        if char == "\\":
            cursor = min(len(text), cursor + 2)
            continue
        if char == "\n":
            return cursor
        if in_class:
            if char == "]":
                in_class = False
            cursor += 1
            continue
        if char == "[":
            in_class = True
            cursor += 1
            continue
        if char == "/":
            cursor += 1
            while (
                cursor < len(text) and text[cursor].isascii() and text[cursor].isalpha()
            ):
                cursor += 1
            return cursor
        cursor += 1
    return cursor


# Keywords that can be followed by a regex literal. `in`, `of`, and
# `instanceof` are also recognized after an expression.
_REGEX_KEYWORDS = frozenset(
    {
        "await",
        "case",
        "delete",
        "do",
        "else",
        "instanceof",
        "new",
        "return",
        "throw",
        "typeof",
        "void",
        "yield",
    }
)
_REGEX_AFTER_EXPRESSION = frozenset({"in", "instanceof", "of"})
_REGEX_BEFORE = set("([ {,;=?~^%*<>!&|:+-")


def _consume_token(text: str, cursor: int, expect_regex: bool) -> tuple[int, bool]:
    """Consume one token and report whether the next slash can open a regex."""
    char = text[cursor]
    if char in " \t\r\n":
        return cursor + 1, expect_regex
    if char in "'\"`":
        return skip_string(text, cursor, char), False
    if char == "/" and text.startswith(("//", "/*"), cursor):
        return skip_comment(text, cursor), expect_regex
    if char == "/" and expect_regex:
        return skip_regex(text, cursor), False
    if char == "/":
        return cursor + 1, True
    if char in "+-" and cursor + 1 < len(text) and text[cursor + 1] == char:
        return cursor + 2, expect_regex
    if char == "." or char.isdigit():
        return _consume_number_or_dot(text, cursor), False
    if char.isalpha() or char in "_$":
        end = cursor + 1
        while end < len(text) and (text[end].isalnum() or text[end] in "_$"):
            end += 1
        word = text[cursor:end]
        follows_dot = cursor > 0 and text[cursor - 1] == "."
        if word in _REGEX_AFTER_EXPRESSION and not follows_dot:
            return end, True
        return end, expect_regex and word in _REGEX_KEYWORDS and not follows_dot
    if char in _REGEX_BEFORE:
        return cursor + 1, True
    if char == "}":
        return cursor + 1, True
    if char in ")]":
        return cursor + 1, False
    return cursor + 1, expect_regex


def _consume_number_or_dot(text: str, cursor: int) -> int:
    """Return the index after a numeric literal or member-access dot."""
    if text[cursor] == ".":
        return cursor + 1
    cursor += 1
    while cursor < len(text) and text[cursor].isdigit():
        cursor += 1
    if cursor + 1 < len(text) and text[cursor] == "." and text[cursor + 1].isdigit():
        cursor += 2
        while cursor < len(text) and text[cursor].isdigit():
            cursor += 1
    return cursor


def mask_non_code(text: str) -> str:
    """Blank comments, strings, and regex literals without moving later code."""
    parts: list[str] = []
    cursor = 0
    expect_regex = True
    length = len(text)
    while cursor < length:
        start = cursor
        cursor, expect_regex = _consume_token(text, cursor, expect_regex)
        if cursor <= start:
            parts.append(text[start])
            cursor = start + 1
            continue
        if text[start] in "'\"`" or (text[start] == "/" and cursor > start + 1):
            parts.append(re.sub(r"[^\n]", " ", text[start:cursor]))
        else:
            parts.append(text[start:cursor])
    return "".join(parts)


def match_group(text: str, open_index: int) -> int:
    """Return the index after the matching brace, bracket, or parenthesis."""
    opening = text[open_index]
    closing = {"{": "}", "[": "]", "(": ")"}[opening]
    depth = 1
    cursor = open_index + 1
    # A group opener is followed by an expression or a statement.
    expect_regex = True
    while cursor < len(text):
        start = cursor
        cursor, expect_regex = _consume_token(text, cursor, expect_regex)
        if cursor <= start:
            cursor = start + 1
            continue
        if cursor != start + 1:
            continue
        char = text[start]
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return cursor
    return len(text)


def callback_brace(text: str, paren_index: int) -> int | None:
    """Return the callback brace index for a test call whose paren is paren_index."""
    depth = 0
    cursor = paren_index
    expect_regex = True
    while cursor < len(text):
        if text.startswith("=>", cursor) and depth == 1:
            brace = cursor + 2
            while brace < len(text) and text[brace].isspace():
                brace += 1
            if brace < len(text) and text[brace] == "{":
                return brace
        if text.startswith("function", cursor) and depth == 1:
            brace = text.find("{", cursor)
            if brace != -1:
                return brace
        start = cursor
        cursor, expect_regex = _consume_token(text, cursor, expect_regex)
        if cursor <= start:
            cursor = start + 1
            continue
        if cursor != start + 1:
            continue
        char = text[start]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                nxt = cursor
                while nxt < len(text) and text[nxt].isspace():
                    nxt += 1
                # test.each(table)(name, callback) puts the callback on the next call.
                if nxt < len(text) and text[nxt] == "(":
                    cursor = nxt
                    expect_regex = True
                    continue
                return None
    return None


def iter_tests(text: str) -> list[TestCase]:
    """Return each test callback in source order."""
    cases: list[TestCase] = []
    code = mask_non_code(text)
    for match in TEST_NAME_RE.finditer(code):
        paren_index = match.end() - 1
        brace = callback_brace(code, paren_index)
        if brace is None:
            continue
        body_end = match_group(code, brace)
        cases.append(
            TestCase(
                body=text[brace:body_end],
                body_line=line_number(text, brace),
            )
        )
    return cases

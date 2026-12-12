"""Test callback boundaries and diagnostics for the frontend test checker."""

from __future__ import annotations

import re
from dataclasses import dataclass

TEST_NAME_RE = re.compile(
    r"(?<!\w)(?:test|it)(?:\.(?:only|skip))?(?P<each>\.each)?\s*(?=[(<`])"
)


@dataclass(frozen=True)
class TestCase:
    """One test or it callback."""

    line: int
    header: str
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
            cursor = group_end(text, cursor + 1, "}")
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


def group_end(text: str, open_index: int, closing: str) -> int:
    """Return the index after a balanced group, or the end of the text."""
    opening = text[open_index]
    depth = 0
    cursor = open_index
    while cursor < len(text):
        char = text[cursor]
        if char in "'\"`":
            cursor = skip_string(text, cursor, char)
            continue
        if char == "/" and text.startswith(("//", "/*"), cursor):
            cursor = skip_comment(text, cursor)
            continue
        if char == opening:
            depth += 1
        elif char == closing and (closing != ">" or text[cursor - 1] != "="):
            depth -= 1
            if depth == 0:
                return cursor + 1
        cursor += 1
    return len(text)


def skip_whitespace(text: str, index: int) -> int:
    """Return the index of the next non-whitespace character or end of text."""
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def skip_gap(text: str, index: int) -> int:
    """Return the next index that is not whitespace or a comment."""
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        if text.startswith(("//", "/*"), index):
            index = skip_comment(text, index)
            continue
        break
    return index


def each_registration_paren(text: str, table_index: int) -> int | None:
    """Find the title and callback call that follows a Jest input table."""
    if text[table_index] == "<":
        table_index = skip_whitespace(text, group_end(text, table_index, ">"))
    if text.startswith("(", table_index):
        table_end = group_end(text, table_index, ")")
    elif text.startswith("`", table_index):
        table_end = skip_string(text, table_index, "`")
    else:
        return None
    registration = skip_whitespace(text, table_end)
    return registration if text.startswith("(", registration) else None


def keyword_at(text: str, index: int, keyword: str) -> bool:
    """Return whether keyword occurs at index as a whole word."""
    end = index + len(keyword)
    if not text.startswith(keyword, index):
        return False
    before = index > 0 and (text[index - 1].isalnum() or text[index - 1] == "_")
    after = end < len(text) and (text[end].isalnum() or text[end] == "_")
    return not before and not after


def expression_end(text: str, start: int) -> int:
    """Return the index where an expression-bodied callback stops."""
    paren = 1
    brace = 0
    bracket = 0
    cursor = start
    while cursor < len(text):
        char = text[cursor]
        if char in "'\"`":
            cursor = skip_string(text, cursor, char)
            continue
        if char == "/" and text.startswith(("//", "/*"), cursor):
            cursor = skip_comment(text, cursor)
            continue
        if char == "(":
            paren += 1
        elif char == ")":
            if paren == 1 and brace == 0 and bracket == 0:
                return cursor
            paren -= 1
        elif char == "{":
            brace += 1
        elif char == "}":
            brace = max(brace - 1, 0)
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket = max(bracket - 1, 0)
        elif char == "," and paren == 1 and brace == 0 and bracket == 0:
            return cursor
        cursor += 1
    return len(text)


def callback_span(text: str, paren_index: int) -> tuple[int, int] | None:
    """Return the callback body span for a test call whose paren is paren_index."""
    depth = 0
    cursor = paren_index
    while cursor < len(text):
        char = text[cursor]
        if char in "'\"`":
            cursor = skip_string(text, cursor, char)
            continue
        if char == "/" and text.startswith(("//", "/*"), cursor):
            cursor = skip_comment(text, cursor)
            continue
        if text.startswith("=>", cursor) and depth == 1:
            start = skip_gap(text, cursor + 2)
            if start >= len(text):
                return None
            if text[start] == "{":
                return start, group_end(text, start, "}")
            return start, expression_end(text, start)
        if keyword_at(text, cursor, "function") and depth == 1:
            brace = text.find("{", cursor)
            if brace != -1:
                return brace, group_end(text, brace, "}")
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return None
        cursor += 1
    return None


def iter_tests(text: str) -> list[TestCase]:
    """Return each executable test callback in source order."""
    cases: list[TestCase] = []
    cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char in "'\"`":
            cursor = skip_string(text, cursor, char)
            continue
        if char == "/" and text.startswith(("//", "/*"), cursor):
            cursor = skip_comment(text, cursor)
            continue
        match = TEST_NAME_RE.match(text, cursor)
        if match is None:
            cursor += 1
            continue
        header_start = match.start()
        paren_index = match.end()
        if match.group("each"):
            registration = each_registration_paren(text, paren_index)
            if registration is None:
                cursor = match.end()
                continue
            header_start = paren_index = registration
        elif not text.startswith("(", paren_index):
            cursor = match.end()
            continue
        span = callback_span(text, paren_index)
        cursor = match.end()
        if span is None:
            continue
        body_start, body_end = span
        cases.append(
            TestCase(
                line=line_number(text, match.start()),
                header=text[header_start:body_start],
                body=text[body_start:body_end],
                body_line=line_number(text, body_start),
            )
        )
    return cases

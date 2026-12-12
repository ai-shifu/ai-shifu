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


def _escaped_regex_closer(text: str, index: int) -> bool:
    """Return whether index is the closer of a regex, not the start of a comment."""
    return text.startswith("//", index) and index > 0 and text[index - 1] == "\\"


def mask_non_code(text: str) -> str:
    """Blank comments and strings while preserving source offsets and lines."""
    parts: list[str] = []
    cursor = 0
    for match in re.finditer(r"""['"`]|//|/\*""", text):
        if match.start() < cursor:
            continue
        start = match.start()
        parts.append(text[cursor:start])
        if text[start] == "/":
            if _escaped_regex_closer(text, start):
                parts.append(text[start])
                cursor = start + 1
                continue
            cursor = skip_comment(text, start)
        else:
            cursor = skip_string(text, start, text[start])
        parts.append(re.sub(r"[^\n]", " ", text[start:cursor]))
    parts.append(text[cursor:])
    return "".join(parts)


def match_group(text: str, open_index: int) -> int:
    """Return the index after the matching brace, bracket, or parenthesis."""
    opening = text[open_index]
    closing = {"{": "}", "[": "]", "(": ")"}[opening]
    depth = 0
    cursor = open_index
    while cursor < len(text):
        char = text[cursor]
        if char in "'\"`":
            cursor = skip_string(text, cursor, char)
            continue
        if char == "/" and text.startswith(("//", "/*"), cursor):
            if _escaped_regex_closer(text, cursor):
                cursor += 1
                continue
            cursor = skip_comment(text, cursor)
            continue
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return cursor + 1
        cursor += 1
    return len(text)


def callback_brace(text: str, paren_index: int) -> int | None:
    """Return the callback brace index for a test call whose paren is paren_index."""
    depth = 0
    cursor = paren_index
    while cursor < len(text):
        char = text[cursor]
        if char in "'\"`":
            cursor = skip_string(text, cursor, char)
            continue
        if char == "/" and text.startswith(("//", "/*"), cursor):
            if _escaped_regex_closer(text, cursor):
                cursor += 1
                continue
            cursor = skip_comment(text, cursor)
            continue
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
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return None
        cursor += 1
    return None


def iter_tests(text: str) -> list[TestCase]:
    """Return each test callback in source order."""
    cases: list[TestCase] = []
    code = mask_non_code(text)
    for match in TEST_NAME_RE.finditer(code):
        paren_index = match.end() - 1
        if ".each" in match.group():
            table_end = match_group(code, paren_index)
            nxt = table_end
            while nxt < len(code) and code[nxt].isspace():
                nxt += 1
            if nxt >= len(code) or code[nxt] != "(":
                continue
            paren_index = nxt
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

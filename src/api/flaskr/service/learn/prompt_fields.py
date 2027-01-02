"""Format single-brace host fields without interpreting double-brace text."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from markdownflow.syntax.variable_names import is_escaped, read_variable_marker

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

_FIELD = re.compile(r"\{\{|\{\s*([a-zA-Z_][a-zA-Z0-9_-]*)\s*\}(?!\})")


def _paired_double_brace_closers(template: str) -> dict[int, int]:
    """Map each nested-paired opener to the index after its closer."""
    closers: dict[int, int] = {}
    openers: list[int] = []
    index = 0
    limit = len(template) - 1
    while index < limit:
        pair = template[index : index + 2]
        if pair == "{{":
            openers.append(index)
            index += 2
        elif pair == "}}":
            if openers:
                closers[openers.pop()] = index + 2
            index += 2
        else:
            index += 1
    return closers


def _question_binding_end(template: str, opener: int) -> int | None:
    """Return the first-closer end of a leading MarkdownFlow question binding."""
    index = opener
    if index > 0 and template[index - 1] == "%":
        index -= 1
    while index > 0 and template[index - 1].isspace():
        index -= 1
    if index < 2 or template[index - 2 : index] != "?[":
        return None
    if is_escaped(template, index - 2):
        return None
    marker = read_variable_marker(template, opener)
    return None if marker is None else marker.end


def _fields(template: str) -> Iterator[re.Match[str]]:
    """Skip complete double-brace spans, including any fields inside a question."""
    paired_closers = _paired_double_brace_closers(template)
    start = 0
    while match := _FIELD.search(template, start):
        start = match.end()
        if match[1] is not None:
            yield match
            continue
        question_end = _question_binding_end(template, match.start())
        closer = (
            question_end
            if question_end is not None
            else paired_closers.get(match.start())
        )
        if closer is not None:
            # An unmatched opener must not consume a later pair's closer.
            start = closer


def extract_variables(template: str) -> list[str]:
    """List distinct host fields in source order."""
    return list(dict.fromkeys(match[1] for match in _fields(template)))


def safe_format_template(
    template: str, variables: Mapping[str, object], *, trim_empty_lines: bool = False
) -> str:
    """Expand known fields once, optionally dropping blank lines after an empty slot."""
    parts = []
    start = 0
    for match in _fields(template):
        key = match[1]
        if key not in variables:
            continue
        value = str(variables[key])
        parts.extend((template[start : match.start()], value))
        start = match.end()
        if trim_empty_lines and not value and template.startswith("\n", start):
            start += 2 if template.startswith("\n\n", start) else 1
    parts.append(template[start:])
    return "".join(parts)

"""Format single-brace host fields without interpreting double-brace text."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

_FIELD = re.compile(r"\{\{|\{\s*([a-zA-Z_][a-zA-Z0-9_-]*)\s*\}(?!\})")


def _fields(template: str) -> Iterator[re.Match[str]]:
    """Skip complete double-brace spans, including any fields inside a question."""
    last_close = template.rfind("}}")
    start = 0
    while match := _FIELD.search(template, start):
        start = match.end()
        if match[1] is not None:
            yield match
        elif start <= last_close:
            # An unclosed example must not hide unrelated fields later in the prompt.
            start = template.index("}}", start) + 2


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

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
JSX_STRING_CHILD = re.compile(
    r">\s*\{\s*(?P<q>['\"])(?P<text>(?:\\.|(?!(?P=q)).)*)(?P=q)\s*\}",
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


def _starts_jsx_tag(source: str, index: int) -> bool:
    if index >= len(source) or source[index] != "<":
        return False
    if index > 0 and (source[index - 1].isalnum() or source[index - 1] in "_$."):
        return False
    nxt = index + 1
    if nxt >= len(source):
        return False
    if source[nxt] in "/>":
        return True
    return source[nxt].isalpha() or source[nxt] in "_$"


def _preceded_by_name(expr: str, index: int) -> bool:
    prev = index - 1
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
    while index < size:
        char = expr[index]
        if char in "'\"":
            index = _skip_quoted(expr, index)
            continue
        if char == "(" and _preceded_by_name(expr, index):
            end = _match_paren(expr, index)
            ranges.append((index + 1, max(index + 1, end - 1)))
            index = end
            continue
        if char in "([{":
            boundaries.append(index + 1)
            questions.append([])
            index += 1
            continue
        if char in ")]}" and len(boundaries) > 1:
            boundaries.pop()
            questions.pop()
            boundaries[-1] = index + 1
            index += 1
            continue
        if char == ",":
            boundaries[-1] = index + 1
            index += 1
            continue
        if char == "?" and not (index + 1 < size and expr[index + 1] in ".?"):
            ranges.append((boundaries[-1], index))
            questions[-1].append(index)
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
        if char in "'\"":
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
        if expr[index] not in "'\"":
            index += 1
            continue
        end = _skip_quoted(expr, index)
        if end <= index or end > size or expr[end - 1] != expr[index]:
            break
        if any(start < end and index < stop for start, stop in blocked):
            index = end
            continue
        if _COMPARISON_BEFORE.search(expr[:index]) or _COMPARISON_AFTER.search(
            expr[end:]
        ):
            index = end
            continue
        literals.append(expr[index + 1 : end - 1])
        index = end
    return literals


def _jsx_text_end(source: str, index: int) -> int:
    size = len(source)
    while index < size:
        if source.startswith("{/*", index):
            end = source.find("*/}", index + 3)
            index = size if end < 0 else end + 3
            continue
        if _starts_jsx_tag(source, index):
            return index
        index += 1
    return size


def _opening_tags(
    source: str,
) -> tuple[set[int], list[tuple[int, int]], list[tuple[int, int]]]:
    """Opening-tag ends, tag spans, and the JSX text that follows each tag."""
    ends: set[int] = set()
    spans: list[tuple[int, int]] = []
    texts: list[tuple[int, int]] = []
    size = len(source)

    def parse_tag(start: int) -> int:
        cursor = start + 1
        quote = ""
        braces = 0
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
            if char in "'\"":
                quote = char
                cursor += 1
                continue
            if char == "{":
                braces += 1
                cursor += 1
                continue
            if char == "}" and braces:
                braces -= 1
                cursor += 1
                continue
            if (
                braces
                and _starts_jsx_tag(source, cursor)
                and cursor + 1 < size
                and source[cursor + 1] != "/"
            ):
                cursor = parse_tag(cursor)
                continue
            if char == ">" and braces == 0:
                spans.append((start, cursor))
                if source[cursor - 1] != "/":
                    ends.add(cursor)
                    texts.append((cursor + 1, _jsx_text_end(source, cursor + 1)))
                return cursor + 1
            cursor += 1
        return size

    index = 0
    while index < size:
        if source[index] in "'\"":
            index = _skip_quoted(source, index)
            continue
        if _starts_jsx_tag(source, index) and not (
            index + 1 < size and source[index + 1] == "/"
        ):
            index = parse_tag(index)
            continue
        index += 1
    return ends, spans, texts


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


def _copy_jsx_text(source: str, index: int, out: list[str]) -> int:
    """Copy text between tags, including ``//`` that the reader sees."""
    size = len(source)
    while index < size:
        if source.startswith("{/*", index):
            end = source.find("*/}", index + 3)
            out.append(" ")
            index = size if end < 0 else end + 3
            continue
        if _starts_jsx_tag(source, index):
            return index
        out.append(source[index])
        index += 1
    return index


def _strip_comments(source: str) -> str:
    """Drop source comments while leaving strings and JSX text intact."""
    out: list[str] = []
    index = 0
    size = len(source)
    while index < size:
        if source[index] in "'\"`":
            end = _skip_quoted(source, index)
            out.append(source[index:end])
            index = end
            continue
        skipped = _drop_comment(source, index, out)
        if skipped is not None:
            index = skipped
            continue
        if (
            _starts_jsx_tag(source, index)
            and index + 1 < size
            and source[index + 1] != "/"
        ):
            index, self_closing = _copy_opening_tag(source, index, out)
            if not self_closing:
                index = _copy_jsx_text(source, index, out)
            continue
        out.append(source[index])
        index += 1
    return "".join(out)


def label_occurrences(source: str) -> list[tuple[str, str]]:
    """Return ``(kind, text)`` for hardcoded labels in one component source."""
    code = _strip_comments(source)
    found: list[tuple[str, str]] = []
    tag_ends, tag_spans, text_spans = _opening_tags(code)

    def in_tag(position: int) -> bool:
        return any(start < position < end for start, end in tag_spans)

    def in_jsx_text(position: int) -> bool:
        return any(start <= position < end for start, end in text_spans)

    for match in ATTR_LITERAL.finditer(code):
        if not in_tag(match.start()):
            continue
        text = _normalize(match.group("text"))
        if _is_label(text):
            found.append((match.group("attr"), text))
    for match in ATTR_EXPR_OPEN.finditer(code):
        if not in_tag(match.start()):
            continue
        expr = _read_braced(code, match.end() - 1)
        for literal in _result_literals(expr):
            text = _normalize(literal)
            if _is_label(text):
                found.append((match.group("attr"), text))
    for match in JSX_TEXT.finditer(code):
        text = _normalize(match.group(1))
        if _is_label(text) and match.start() in tag_ends:
            found.append(("text", text))
    for match in JSX_TEXT_BEFORE_EXPR.finditer(code):
        text = _normalize(match.group(1))
        if _is_label(text) and match.start() in tag_ends and not _is_code_text(text):
            found.append(("text", text))
    for match in JSX_TEXT_AFTER_EXPR.finditer(code):
        text = _normalize(match.group(1))
        if _is_label(text) and in_jsx_text(match.start()) and not _is_code_text(text):
            found.append(("text", text))
    for match in JSX_STRING_CHILD.finditer(code):
        text = _normalize(match.group("text"))
        if _is_label(text):
            found.append(("text", text))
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

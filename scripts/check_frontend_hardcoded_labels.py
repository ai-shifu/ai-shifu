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
ATTR_EXPR_LITERAL = re.compile(
    rf"(?<![-\w.])(?P<attr>{ATTR_PATTERN})\s*=\s*\{{\s*{QUOTED}\s*\}}",
)
# The "<" must open a tag (`<Icon`) or a closing tag (`</button`). A comparison
# such as `count, next < limit` is not visible text. `&` and `,` stay out of
# CODE_MARK so "Save & Continue" and "Hello, world!" are labels; a span that
# starts with those marks is a type continuation (`& VariantProps`).
JSX_TEXT = re.compile(
    r">([^<>{}]*[^\W\d_][^<>{}]*)<(?=/|[^\W\d_])",
    re.UNICODE,
)
BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
LINE_COMMENT = re.compile(r"(^|[^:\\])//.*?$", re.MULTILINE)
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
    return " ".join(text.replace("\\n", " ").replace("\\'", "'").split())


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


def label_occurrences(source: str) -> list[tuple[str, str]]:
    """Return ``(kind, text)`` for hardcoded labels in one component source."""
    without_blocks = BLOCK_COMMENT.sub("", source)
    code = LINE_COMMENT.sub(r"\1", without_blocks)
    found: list[tuple[str, str]] = []
    for pattern in (ATTR_LITERAL, ATTR_EXPR_LITERAL):
        for match in pattern.finditer(code):
            text = _normalize(match.group("text"))
            if _is_label(text):
                found.append((match.group("attr"), text))
    for match in JSX_TEXT.finditer(code):
        text = _normalize(match.group(1))
        if _is_label(text) and not _is_code_text(text):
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

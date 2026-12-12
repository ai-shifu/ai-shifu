#!/usr/bin/env python3
"""Check frontend tests for known weak assertions."""

from __future__ import annotations

import sys
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

from weak_test_shapes._support import Violation, iter_tests

if TYPE_CHECKING:
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = ROOT / "scripts" / "testdata" / "weak_test_shapes"
TEST_ROOTS = (ROOT / "src" / "web" / "src", ROOT / "src" / "web" / "e2e")
RULES_ROOT = ROOT / "scripts" / "weak_test_shapes"


def scan_file(path: Path, rules: list[ModuleType]) -> list[Violation]:
    """Run the installed rules against one frontend test or fixture."""
    relative = path.relative_to(ROOT).as_posix()
    text = path.read_text(encoding="utf-8")
    cases = iter_tests(text)
    return [
        violation for rule in rules for violation in rule.scan(relative, text, cases)
    ]


def repository_files() -> list[Path]:
    """Return frontend test and e2e spec files."""
    files: list[Path] = []
    for root in TEST_ROOTS:
        for path in root.rglob("*"):
            if path.suffix not in {".js", ".jsx", ".ts", ".tsx"}:
                continue
            if ".test." in path.name or ".spec." in path.name:
                files.append(path)
    return sorted(files)


def prove_fixtures(rules: list[ModuleType]) -> list[str]:
    """Check the expected rule IDs for each good and bad fixture."""
    errors: list[str] = []
    for rule in rules:
        for relative, expected in rule.FIXTURE_RULES.items():
            path = FIXTURE_ROOT / relative
            if not path.is_file():
                errors.append(f"missing fixture {relative}")
                continue
            found = {violation.rule_id for violation in scan_file(path, rules)}
            required = {expected} if expected else set()
            if found != required:
                errors.append(
                    f"{relative}: expected {sorted(required)}, found {sorted(found)}"
                )
    return errors


def main() -> int:
    """Prove the fixtures, then scan the frontend tests."""
    rules = [
        import_module(f"weak_test_shapes.{path.stem}")
        for path in sorted(RULES_ROOT.glob("rule_*.py"))
    ]
    if not rules:
        sys.stderr.write("Weak-test check failed: no rules found.\n")
        return 1

    errors = prove_fixtures(rules)
    violations = [
        item for path in repository_files() for item in scan_file(path, rules)
    ]
    if errors or violations:
        sys.stderr.write("Weak-test check failed.\n")
        for error in errors:
            sys.stderr.write(f"{error}\n")
        for violation in violations:
            sys.stderr.write(f"{violation.format()}\n")
        return 1
    sys.stdout.write(
        "OK: known weak-test shapes fail, the corrected shapes pass, "
        "and the frontend tests are clean.\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

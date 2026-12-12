#!/usr/bin/env python3
"""Regression tests for the frontend weak-test checker."""

from __future__ import annotations

import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import check_weak_test_shapes

SWIPE_RULE = "swipe-without-pointer-sequence"
RULES = [
    import_module(f"weak_test_shapes.{path.stem}")
    for path in sorted(check_weak_test_shapes.RULES_ROOT.glob("rule_*.py"))
]


class RepositoryFilesTest(unittest.TestCase):
    """Check which files the checker selects from its frontend test roots."""

    def test_repository_files_includes_javascript_tests_and_specs(self) -> None:
        """Discover JavaScript and JSX test files while ignoring helpers."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            expected = [root / "button.test.js", root / "toast.spec.jsx"]
            for path in [*expected, root / "helpers.js"]:
                path.touch()

            with patch.object(check_weak_test_shapes, "TEST_ROOTS", (root,)):
                assert check_weak_test_shapes.repository_files() == expected


def reported_rules(source: str) -> list[str]:
    """Return the rule ids the checker reports for one source file."""
    with TemporaryDirectory(dir=check_weak_test_shapes.ROOT) as directory:
        path = Path(directory) / "case.test.tsx"
        path.write_text(source, encoding="utf-8")
        violations = check_weak_test_shapes.scan_file(path, RULES)
    return [violation.rule_id for violation in violations]


def reported_fixture(relative: str) -> list[str]:
    """Return the rule ids the checker reports for one fixture."""
    path = check_weak_test_shapes.FIXTURE_ROOT / relative
    violations = check_weak_test_shapes.scan_file(path, RULES)
    return [violation.rule_id for violation in violations]


def expect_reported(relative: str, expected: list[str]) -> None:
    """Assert the checker report for one fixture."""
    actual = reported_fixture(relative)
    assert actual == expected, f"{relative}: {actual}"


class ParameterizedTestsTest(unittest.TestCase):
    """Find the callback that runs for each input row."""

    def test_input_table_mentioning_swipe_is_not_a_swipe_test(self) -> None:
        """A swipe mentioned only in the input table is not a swipe test."""
        tables = (
            "test.each(rows)",
            'it.each<Partial<{ run: () => void }>>(buildRows("swipe )"))',
            'test.each`variant\n${"swipe"}`',
        )
        for table in tables:
            with self.subTest(table=table):
                source = f"""{table}(
                    'displays the toast',
                    () => {{ expect(notice).toBeVisible(); }}
                );"""
                actual = reported_rules(source)
                assert actual == [], actual


class SwipeSequenceTest(unittest.TestCase):
    """Report swipe tests that lack a complete pointer sequence."""

    def test_existing_fixtures_keep_their_results(self) -> None:
        """Keep the original incomplete swipes failing and the complete one passing."""
        expect_reported("bad/swipe.test.tsx", [SWIPE_RULE])
        expect_reported("bad/swipe-each.test.tsx", [SWIPE_RULE])
        expect_reported("good/swipe.test.tsx", [])

    def test_commented_release_is_still_incomplete(self) -> None:
        """A commented pointerup does not finish a press and move."""
        expect_reported("bad/swipe-commented-release.test.tsx", [SWIPE_RULE])

    def test_commented_helper_is_not_a_swipe(self) -> None:
        """A commented performSwipe call does not swipe."""
        expect_reported("bad/swipe-commented-helper.test.tsx", [SWIPE_RULE])

    def test_event_names_in_strings_are_not_a_swipe(self) -> None:
        """Event names and a helper call stored in strings do not swipe."""
        expect_reported("bad/swipe-event-strings.test.tsx", [SWIPE_RULE])

    def test_listener_names_are_not_a_swipe(self) -> None:
        """Registering pointer listeners does not dispatch a swipe."""
        expect_reported("bad/swipe-listeners.test.tsx", [SWIPE_RULE])

    def test_expression_bodied_swipe_is_checked(self) -> None:
        """Check an expression-bodied swipe, and accept performSwipe there."""
        expect_reported("bad/swipe-expression.test.tsx", [SWIPE_RULE])
        expect_reported("good/swipe-expression.test.tsx", [])

    def test_commented_registration_is_not_checked(self) -> None:
        """Ignore a registration inside a comment, and still check a real one."""
        expect_reported("good/swipe-commented-registration.test.tsx", [])
        expect_reported("bad/swipe-registration.test.tsx", [SWIPE_RULE])


if __name__ == "__main__":
    unittest.main()

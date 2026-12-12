#!/usr/bin/env python3
"""Regression tests for the frontend weak-test checker."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import check_weak_test_shapes
from weak_test_shapes._support import iter_tests
from weak_test_shapes.rule_swipe import claims_swipe, scan

SWIPE = "swipe-without-pointer-sequence"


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


class ParameterizedTestsTest(unittest.TestCase):
    """Find the callback that runs for each input row."""

    def test_iter_tests_uses_registration_after_input_table(self) -> None:
        """Read the title and callback after each supported input table."""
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
                [case] = iter_tests(source)
                assert "'displays the toast'" in case.header
                assert "expect(notice).toBeVisible()" in case.body
                assert not claims_swipe(case)


def reported_swipe(source: str) -> list[str]:
    """Return the swipe violations the checker reports for one test file."""
    return [item.rule_id for item in scan("case.test.tsx", source, iter_tests(source))]


class SwipeEvidenceTest(unittest.TestCase):
    """A mentioned swipe still needs a press, a move, and a release."""

    def test_only_an_executed_swipe_passes(self) -> None:
        """Ignore comments, strings, and listeners, and check one-line callbacks."""
        blocked = (
            "fireEvent.pointerDown(notice); fireEvent.pointerMove(notice);\n"
            "// fireEvent.pointerUp(notice);\n"
        )
        listeners = (
            "addEventListener('pointerdown', record); "
            "addEventListener('pointermove', record); "
            "addEventListener('pointerup', record); "
            "expect(seen).toEqual(['pointerdown', 'pointermove', 'pointerup']);"
        )
        samples = (
            (
                "commented release",
                f"it.each(['validation'])('swipe on the %s toast', () => {{ {blocked} }});",
                [SWIPE],
            ),
            (
                "comment claims swipe",
                f"test('keeps the toast', () => {{ // swipe across the toast\n{blocked} }});",
                [SWIPE],
            ),
            (
                "commented swipe is complete",
                "test('keeps the toast', () => { // swipe across the toast\n"
                "fireEvent.pointerDown(notice); fireEvent.pointerMove(notice); "
                "fireEvent.pointerUp(notice); });",
                [],
            ),
            (
                "listeners are not a swipe",
                "test('a swipe dispatches pointerdown, pointermove, and pointerup', "
                f"() => {{ {listeners} }});",
                [SWIPE],
            ),
            (
                "helper call is a swipe",
                "test('a swipe dispatches pointerdown, pointermove, and pointerup', "
                f"() => {{ {listeners} performSwipe(target, {{ x: 10 }}, {{ x: 80 }}); }});",
                [],
            ),
            (
                "expression misses the release",
                "test('swipe', () => fireEvent.pointerMove(notice));",
                [SWIPE],
            ),
            (
                "expression calls the helper",
                "test('swipe', () => performSwipe(notice, { x: 4 }, { x: 90 }));",
                [],
            ),
            (
                "commented registration",
                "// test('swipe', () => { fireEvent.pointerMove(notice); });\n"
                "/* test('swipe', () => { fireEvent.pointerMove(notice); }); */",
                [],
            ),
            (
                "registration in a string",
                "const sample = \"test('swipe', () => { fireEvent.pointerMove(notice); });\";",
                [],
            ),
            (
                "executable registration",
                "test('swipe', () => { fireEvent.pointerMove(notice); });",
                [SWIPE],
            ),
            (
                "commented helper",
                "test('swipe', () => { /* performSwipe(notice, from, to) */ "
                "fireEvent.pointerMove(notice); });",
                [SWIPE],
            ),
            (
                "event names in strings",
                "test('reads a swipe from event name strings', () => { "
                "const expected = ['pointerdown', 'pointermove', 'pointerup']; "
                "const note = 'performSwipe(notice, from, to)'; "
                "fireEvent.pointerMove(notice); });",
                [SWIPE],
            ),
        )
        for name, source, expected in samples:
            with self.subTest(name=name):
                actual = reported_swipe(source)
                assert actual == expected, actual


if __name__ == "__main__":
    unittest.main()

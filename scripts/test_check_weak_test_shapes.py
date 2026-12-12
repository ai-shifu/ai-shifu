#!/usr/bin/env python3
"""Regression tests for the frontend weak-test checker."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import check_weak_test_shapes
from weak_test_shapes._support import iter_tests
from weak_test_shapes.rule_swipe import claims_swipe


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


if __name__ == "__main__":
    unittest.main()

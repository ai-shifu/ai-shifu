#!/usr/bin/env python3
"""Regression tests for the frontend weak-test checker."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import check_weak_test_shapes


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


if __name__ == "__main__":
    unittest.main()

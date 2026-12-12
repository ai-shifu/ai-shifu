#!/usr/bin/env python3
"""Prove the margin rule judges executable layout checks."""

from __future__ import annotations

import unittest
from pathlib import Path

from weak_test_shapes._support import Violation, iter_tests
from weak_test_shapes.rule_margins import scan

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "scripts" / "testdata" / "weak_test_shapes"
FULLSCREEN = ROOT / "src" / "web" / "e2e" / "classroom-fullscreen-layout.spec.ts"


def scan_text(text: str, path: str = "example.spec.ts") -> list[Violation]:
    return scan(path, text, iter_tests(text))


def read_fixture(relative: str) -> str:
    return (FIXTURES / relative).read_text(encoding="utf-8")


class MarginRuleTest(unittest.TestCase):
    """One-sided margin checks are the violations callers can see."""

    def test_trailing_comma_on_a_peer_coordinate_is_not_one_sided(self) -> None:
        text = read_fixture("good/relative-position.spec.ts")
        assert "toBeGreaterThanOrEqual(\n    first.x,\n  )" in text
        assert "toBeGreaterThanOrEqual(first.x,)" in text
        violations = scan_text(text)
        assert violations == [], violations

    def test_relative_position_without_trailing_comma_is_not_one_sided(self) -> None:
        text = """
test('orders adjacent controls', async ({ page }) => {
  expect(second.x).toBeGreaterThanOrEqual(first.x);
  expect(first.y).toBeLessThanOrEqual(second.y);
});
"""
        assert "first.x," not in text
        violations = scan_text(text)
        assert violations == [], violations

    def test_commented_lower_bound_does_not_complete_the_check(self) -> None:
        self.assert_missing_lower_bound(read_fixture("bad/commented-margin.spec.ts"))

    def test_string_lower_bound_does_not_complete_the_check(self) -> None:
        text = read_fixture("bad/string-margin.spec.ts")
        assert '"expect(box.x).toBeGreaterThanOrEqual(0)"' in text
        assert "'expect(box.x).toBeGreaterThanOrEqual(0)'" in text
        assert "`expect(box.x).toBeGreaterThanOrEqual(0)`" in text
        self.assert_missing_lower_bound(text)

    def test_bare_margin_names_with_one_bound_are_flagged(self) -> None:
        text = read_fixture("bad/bare-margin.spec.ts")
        violations = scan_text(text)
        assert len(violations) == len(iter_tests(text)), violations
        reported = [text.splitlines()[item.line - 1] for item in violations]
        for name in ("margin", "marginTop", "marginRight"):
            with self.subTest(name=name):
                assert any(f"expect({name})" in line for line in reported), reported
        for violation in violations:
            assert violation.rule_id == "one-sided-margin"
            assert "one bound" in violation.message

    def test_prefixed_margin_name_with_one_bound_is_still_flagged(self) -> None:
        text = """
test('checks the left margin', () => {
  const leftMargin = -20;
  expect(leftMargin).toBeGreaterThanOrEqual(0);
});
"""
        violations = scan_text(text)
        assert [item.rule_id for item in violations] == ["one-sided-margin"]
        assert "upper" in violations[0].message

    def test_unrelated_names_and_a_complete_margin_stay_clean(self) -> None:
        text = read_fixture("good/named-margin.spec.ts")
        assert "expect(manager)" in text
        assert "expect(imaging)" in text
        assert "styles['margin-left']" in text
        violations = scan_text(text)
        assert violations == [], violations

    def test_numeric_bound_with_a_trailing_comma_stays_one_sided(self) -> None:
        text = """
test('checks only the left edge', () => {
  expect(box.x).toBeGreaterThanOrEqual(
    0,
  );
});
"""
        violations = scan_text(text)
        assert [item.rule_id for item in violations] == ["one-sided-margin"]
        assert "upper" in violations[0].message

    def test_fullscreen_left_and_right_edges_stay_complete(self) -> None:
        text = FULLSCREEN.read_text(encoding="utf-8")
        assert "expect(buttonBox.x).toBeGreaterThanOrEqual(0);" in text
        assert (
            "expect(buttonBox.x + buttonBox.width).toBeLessThanOrEqual("
            "viewport.width);" in text
        )
        violations = scan_text(text, "src/web/e2e/classroom-fullscreen-layout.spec.ts")
        assert violations == [], violations

    def assert_missing_lower_bound(self, text: str) -> None:
        violations = scan_text(text)
        cases = iter_tests(text)
        assert len(violations) == len(cases), violations
        assert len(cases) >= 1
        lines = text.splitlines()
        for violation in violations:
            assert violation.rule_id == "one-sided-margin"
            assert "lower" in violation.message
            reported = lines[violation.line - 1]
            assert "box.x + box.width" in reported
            assert "toBeGreaterThanOrEqual(0)" not in reported


if __name__ == "__main__":
    unittest.main()

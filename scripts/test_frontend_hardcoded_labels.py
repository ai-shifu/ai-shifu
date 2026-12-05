#!/usr/bin/env python3
"""The reorder handle's hardcoded English name must fail this check."""

from __future__ import annotations

import unittest

import check_frontend_hardcoded_labels as labels

PAST_MISTAKE = """
export function Row() {
  return <div role="button" aria-label='reorder' tabIndex={-1} />;
}
"""

TRANSLATED = """
export function Row() {
  const { t } = useTranslation();
  return (
    <div
      role="button"
      aria-label={t('component.outlineTree.reorder')}
      tabIndex={-1}
    />
  );
}
"""


class FrontendHardcodedLabelTest(unittest.TestCase):
    """The old reorder name is the mistake this ratchet must still catch."""

    def test_past_reorder_label_is_a_new_one_language_label(self) -> None:
        found = labels.label_occurrences(PAST_MISTAKE)
        assert ("aria-label", "reorder") in found
        regressions, _removed = labels.compare(
            {"src/web/src/components/Row.tsx": {"aria-label\treorder": 1}},
            {},
        )
        assert len(regressions) == 1
        assert "aria-label 'reorder'" in regressions[0]
        assert "t()" in regressions[0]
        assert "src/i18n/" in regressions[0]

    def test_translated_reorder_label_is_not_hardcoded(self) -> None:
        assert labels.label_occurrences(TRANSLATED) == []

    def test_visible_button_word_is_a_one_language_label(self) -> None:
        found = labels.label_occurrences("<button>Reorder</button>")
        assert ("text", "Reorder") in found

    def test_data_attribute_is_not_a_title_label(self) -> None:
        source = "<div data-lesson-print-lesson-title='true' />"
        assert labels.label_occurrences(source) == []

    def test_baseline_refuses_to_grow(self) -> None:
        regressions, removed = labels.compare(
            {"src/web/src/Row.tsx": {"aria-label\treorder": 1}},
            {"src/web/src/Row.tsx": {"aria-label\tchapter-settings": 1}},
        )
        assert regressions
        assert removed

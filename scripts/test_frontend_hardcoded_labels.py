#!/usr/bin/env python3
"""Hardcoded one-language labels must fail this check."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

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
    """One-language labels fail this ratchet, including the old reorder name."""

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

    def test_punctuated_label_is_a_new_one_language_label(self) -> None:
        samples = (
            ("<button>Save & Continue</button>", "Save & Continue"),
            ("<p>Hello, world!</p>", "Hello, world!"),
            ("<button>Save & Continue <Icon /></button>", "Save & Continue"),
        )
        for source, text in samples:
            found = labels.label_occurrences(source)
            assert ("text", text) in found, found
            regressions, _removed = labels.compare(
                {"src/web/src/components/Row.tsx": {f"text\t{text}": 1}},
                {},
            )
            assert len(regressions) == 1
            assert f"text {text!r}" in regressions[0]
            assert "t()" in regressions[0]
            assert "src/i18n/" in regressions[0]

    def test_punctuation_in_types_or_comparisons_is_not_a_label(self) -> None:
        source = """
        export interface ButtonProps
          extends React.ButtonHTMLAttributes<HTMLButtonElement>,
            VariantProps<typeof buttonVariants> {}

        export interface LabelProps
          extends React.ComponentProps<'label'> &
            VariantProps<typeof labelVariants> {}

        export function range() {
          return items.length > count, next < limit;
        }
        """
        assert labels.label_occurrences(source) == []

    def test_update_refuses_to_grow_for_a_punctuated_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            web = root / "src" / "web" / "src"
            web.mkdir(parents=True)
            (web / "Row.tsx").write_text(
                "<button>Save & Continue</button>\n",
                encoding="utf-8",
            )
            baseline = root / "baseline.json"
            baseline.write_text("{}\n", encoding="utf-8")
            found = labels.scan(web)
            stdout = StringIO()
            with (
                mock.patch.object(labels, "BASELINE_PATH", baseline),
                mock.patch.object(labels, "scan", return_value=found),
                mock.patch.object(
                    sys,
                    "argv",
                    ["check_frontend_hardcoded_labels.py", "--update"],
                ),
                redirect_stdout(stdout),
            ):
                code = labels.main()
            output = stdout.getvalue()
            assert code == 1, output
            assert "Refusing to update" in output
            assert json.loads(baseline.read_text(encoding="utf-8")) == {}

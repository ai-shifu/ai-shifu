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

    def test_rendered_punctuation_and_number_are_labels(self) -> None:
        samples = (
            ("<button>Save &amp; Continue</button>", "Save & Continue"),
            ("<button>Save (optional)</button>", "Save (optional)"),
            ("<span>Order number</span>", "Order number"),
        )
        for source, text in samples:
            found = labels.label_occurrences(source)
            assert ("text", text) in found, found

    def test_text_beside_an_expression_is_a_label(self) -> None:
        samples = (
            ("<button>Delete {name}</button>", "Delete"),
            ("<button>Save {count}</button>", "Save"),
            ("<button>{'Reorder'}</button>", "Reorder"),
        )
        for source, text in samples:
            found = labels.label_occurrences(source)
            assert ("text", text) in found, found
        assert (
            labels.label_occurrences("<button>{t('common.core.save')}</button>") == []
        )

    def test_comment_markers_inside_labels_stay_labels(self) -> None:
        source = """
        // placeholder="Secret label"
        <button>Shown</button>
        <input placeholder="Search // comments" />
        <button>Save // draft</button>
        """
        found = labels.label_occurrences(source)
        assert ("placeholder", "Search // comments") in found, found
        assert ("text", "Shown") in found
        assert ("text", "Save // draft") in found
        assert all("Secret" not in text for _kind, text in found)

    def test_attribute_fallback_branches_are_labels(self) -> None:
        source = """
        <button aria-label={showPassword ? 'Hide password' : 'Show password'} />
        <button aria-label={ready ? t('module.auth.password') : 'Reveal password'} />
        <button aria-label={mode === 'edit' ? 'Hide password' : 'Show password'} />
        <button aria-label={name || 'Guest'} />
        <button
          onClick={() => setShowPassword(!showPassword)}
          aria-label={showPassword ? 'Hide passphrase' : 'Show passphrase'}
        />
        <input placeholder={tOperations('module.auth.password')} />
        """
        found = labels.label_occurrences(source)
        assert ("aria-label", "Hide password") in found
        assert ("aria-label", "Reveal password") in found
        assert ("aria-label", "Show password") in found
        assert ("aria-label", "Hide passphrase") in found
        assert ("aria-label", "Show passphrase") in found
        assert ("aria-label", "Guest") in found
        assert all(
            "module.auth.password" not in text and text != "edit"
            for _kind, text in found
        )

    def test_child_expression_results_are_labels(self) -> None:
        source = """
        <button>{busy ? 'Saving draft' : 'Save draft now'}</button>
        <button>{busy ? t('module.child.saving') : tOperations('module.child.saved')}</button>
        """
        found = labels.label_occurrences(source)
        assert ("text", "Saving draft") in found, found
        assert ("text", "Save draft now") in found, found
        assert all(
            "module.child.saving" not in text and "module.child.saved" not in text
            for _kind, text in found
        )

    def test_object_and_class_strings_inside_jsx_are_not_labels(self) -> None:
        source = """
        export function Panel() {
          return (
            <section>
              {[{ id: 'menu-opened-id' }].map(item => item.id)}
              {ready ? (
                <img
                  alt="Panel portrait"
                  className={
                    shape === 'square' ? 'tile-square-class' : 'tile-wide-class'
                  }
                />
              ) : (
                <span>Shown after image</span>
              )}
            </section>
          );
        }
        """
        found = labels.label_occurrences(source)
        assert ("alt", "Panel portrait") in found, found
        assert ("text", "Shown after image") in found, found
        assert all(
            text not in {"menu-opened-id", "tile-square-class", "tile-wide-class"}
            for _kind, text in found
        ), found

    def test_template_html_is_a_label_only_inside_markup(self) -> None:
        source = """
        const markup = `<img alt="Ask icon" /><button>{'Keep template changes'}</button>`;
        const note = `>{'Save changes'}`;
        """
        found = labels.label_occurrences(source)
        assert ("alt", "Ask icon") in found, found
        assert ("text", "Keep template changes") in found, found
        assert all("Save changes" not in text for _kind, text in found), found

    def test_nested_tag_text_is_a_label(self) -> None:
        source = "<div>Read aloud<strong>more details</strong></div>"
        found = labels.label_occurrences(source)
        assert ("text", "Read aloud") in found, found
        assert ("text", "more details") in found, found

    def test_apostrophe_in_jsx_text_keeps_later_labels(self) -> None:
        source = """
        <button>Don't wait</button>
        // placeholder="Secret search"
        <input placeholder="Find lessons" />
        """
        found = labels.label_occurrences(source)
        assert ("text", "Don't wait") in found, found
        assert ("placeholder", "Find lessons") in found, found
        assert all("Secret search" not in text for _kind, text in found)

    def test_text_after_a_child_element_is_a_label(self) -> None:
        source = """
        <button><Icon /> Continue later</button>
        <div><span>Inner word</span> After the span</div>
        <Spinner />
        const note = 'After spinner';
        """
        found = labels.label_occurrences(source)
        assert ("text", "Continue later") in found, found
        assert ("text", "Inner word") in found, found
        assert ("text", "After the span") in found, found
        assert all(text != "After spinner" for _kind, text in found)

    def test_static_template_attribute_is_a_label(self) -> None:
        source = """
        <input placeholder={`Find courses`} />
        <input placeholder={t(`module.search.courses`)} />
        """
        found = labels.label_occurrences(source)
        assert ("placeholder", "Find courses") in found, found
        assert all("module.search.courses" not in text for _kind, text in found)

    def test_attribute_inside_handler_is_not_a_label(self) -> None:
        source = """
        <button
          onClick={() => { const title = 'Menu opened'; log(title); }}
          title="Open menu"
        />
        """
        found = labels.label_occurrences(source)
        assert ("title", "Open menu") in found, found
        assert all(text != "Menu opened" for _kind, text in found)

    def test_generic_call_argument_is_not_a_label(self) -> None:
        source = """
        <input title={format<string>('ready now')} placeholder="Type a query" />
        <input title={format('plain ready')} />
        """
        found = labels.label_occurrences(source)
        assert ("placeholder", "Type a query") in found, found
        assert all(text not in {"ready now", "plain ready"} for _kind, text in found)

    def test_grouped_condition_does_not_hide_results(self) -> None:
        source = """
        <input title={(mode === ('sketch')) ? 'Draft mode' : 'Live mode'} />
        <input title={(mode === ('edit')) ? t('editing') : t('viewing')} />
        """
        found = labels.label_occurrences(source)
        assert ("title", "Draft mode") in found, found
        assert ("title", "Live mode") in found, found
        assert all(
            text not in {"sketch", "edit", "editing", "viewing"}
            for _kind, text in found
        )

    def test_nullish_fallback_is_a_label(self) -> None:
        source = "<input title={name ?? 'Guest name' ?? t('profile.title')} />"
        found = labels.label_occurrences(source)
        assert ("title", "Guest name") in found, found
        assert all("profile.title" not in text for _kind, text in found)

    def test_type_arguments_are_not_jsx_text(self) -> None:
        source = """
        type Props = Record <string, string> & Partial<Base>;
        <em>Cats & dogs</em>
        """
        found = labels.label_occurrences(source)
        assert ("text", "Cats & dogs") in found, found
        assert all("Partial" not in text for _kind, text in found)

    def test_string_child_outside_jsx_is_not_a_label(self) -> None:
        assert (
            labels.label_occurrences("""const example = ">{'Save changes'}";""") == []
        )
        found = labels.label_occurrences("<button>{'Keep changes'}</button>")
        assert ("text", "Keep changes") in found, found

    def test_assignment_is_not_a_jsx_label_attribute(self) -> None:
        source = """
        const title = 'common.core.save';
        return <button title={t(title)}>Go</button>;
        """
        found = labels.label_occurrences(source)
        assert ("text", "Go") in found
        assert ("title", "common.core.save") not in found
        assert all(text != "common.core.save" for _kind, text in found)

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

        export function pending(count: number, limit: number) {
          return count > limit ? <Spinner /> : null;
        }

        export function gate(ready: boolean) {
          if (!ready) {
            return <Spinner />;
          }
          return <Page />;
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

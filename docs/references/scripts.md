# Scripts Overview

This repository includes a small set of scripts focused on internationalization consistency and code quality. Here’s what each script does and when to use it.

- scripts/check_translation_usage.py
  - Scans the backend (Flask) and web frontend to find all translation key usages and ensures they exist in shared JSON under `src/i18n/`.
  - Excludes generated TypeScript declarations and test files from runtime usage.
  - Recognizes key constants, dotted relative keys in namespaced or typed forwarded
    translator arguments, dynamic key templates, and shared backend namespace
    aliases. Conditional arguments and forwarded literal-union key contracts are
    included; unrelated dotted strings and translation options are excluded.
    Dynamic templates, including multiline interpolations, conservatively retain
    defined keys matching their fixed segments.
  - Existing messages listed in the backend runtime error-code registry are
    retained as compatibility contracts even without a current literal caller.
  - Persisted configuration can supply arbitrary keys; inspect those consumers
    before deleting a reported candidate. This checker reports usage and does not
    edit translation files.
  - Regression tests: `python -m unittest discover -s scripts -p 'test_translation_usage.py'`.
  - Options:
    - `--fail-on-unused`: exit non‑zero if there are defined keys that are not referenced anywhere (helps keep JSON clean).
  - Resilient to legacy allowlist paths and treats missing allowlists as empty.

- scripts/check_translations.py
  - Validates that every locale has the same files and JSON structure, and that values are strings.
  - Prevents shape drift across all supported locales.

- scripts/create_translation_namespace.py
  - Scaffolds a new namespace across locales with the correct `__namespace__` header.
  - Use this when introducing a new i18n domain.

- scripts/generate_languages.py
  - Generates/refreshes `src/i18n/locales.json` from existing locale folders.
  - CI ensures this file stays in sync.

- scripts/generate_i18n_keys.js
  - Generates a TypeScript union of translation keys for Cook Web at `src/web/src/types/i18n-keys.d.ts`.
  - Helps with editor autocomplete and prevents typos.

- scripts/list_python_i18n_modules.py
  - Lists Python modules expected to reference shared translations; used to keep migration checklists tidy.

- scripts/update_i18n.py
  - Batch update helper for moving keys between namespaces while preserving structure; advanced usage during large refactors.

- scripts/check_backend_hardcoded_cn.py
  - Fails if Chinese (CJK) characters are found hardcoded in backend Python. All user‑facing text must use i18n keys.

- scripts/check_frontend_hardcoded_labels.py
  - Ratchet for hardcoded frontend labels. It counts one-language `aria-label`, `alt`, `title`, `placeholder`, and visible tag text in `src/web/src` production components and compares them with `docs/generated/frontend-hardcoded-label-baseline.json`.
  - Fails when a file gains a label, and also when a grandfathered label disappears without shrinking the baseline. `--update` refuses to grow the baseline. New wording goes through `t()` and `src/i18n/`.
  - `&` and `,` inside visible text still count (`Save & Continue`, `Hello, world!`). The same marks in a type continuation or a comparison do not.
  - Text beside an expression counts (`Delete {name}`, `{count} logs captured`), including a quoted string child (`{'Reorder'}`). A label attribute counts only on a JSX tag. Ternary and fallback result strings count (`Hide password` / `Show password`); a condition, a comparison operand, and an argument to `t()` or another call do not.
  - A child expression reports only the strings it can render, such as `{busy ? 'Saving draft' : 'Save draft now'}` or `{children || 'Previous'}`. Object fields and class names inside that expression do not count. Nested tag text counts when the tag follows a word (`Read<strong>more</strong>`), and text after a child element counts (`<Icon /> Continue`). An apostrophe in JSX text does not hide a later label.
  - A static template literal counts as a label attribute, just as `placeholder={'Find courses'}` does, including a label attribute in HTML stored in a template literal. The attribute must be a top-level token of the opening tag. A call with type arguments, a grouped condition, and `??` stay code. A TypeScript type argument is not a JSX tag, and a quoted child outside JSX is not a label.
  - Parentheses, an HTML entity, or the word `number` do not by themselves make JSX text code (`Save (optional)`, `Save &amp; Continue`, `Order number`). A `>` starts visible text only when it closes a JSX tag.
  - `//` and `/* */` are removed only outside strings and JSX text, so `placeholder="Search // comments"` still counts and a real source comment does not.
  - Runs in lefthook pre-commit and in the `Static Checks` workflow. Tests live in `scripts/test_frontend_hardcoded_labels.py`.

- scripts/check_uow_commit_sites.py
  - Ratchet for the backend unit-of-work migration (`src/api/flaskr/dao/uow.py`): counts `db.session.commit()` call sites under `src/api/flaskr/` outside `dao/` and compares them with `docs/generated/uow-commit-baseline.json`.
  - Fails when any file gains call sites, and also when sites disappear without shrinking the baseline; run with `--update` after a migration so the baseline only ratchets down.
  - Runs in lefthook pre-commit and in the `Static Checks` workflow; the migration plan lives in `docs/exec-plans/completed/uow-commit-site-migration.md`.

Notes
- Legacy allowlists for unused/missing translations have been removed; CI enforces clean state by default.
- See `docs/references/i18n.md` for the complete i18n workflow and conventions.

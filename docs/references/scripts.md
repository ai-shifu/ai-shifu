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
  - Generates a TypeScript union of translation keys for Web frontend at `src/web/src/types/i18n-keys.d.ts`.
  - Helps with editor autocomplete and prevents typos.

- scripts/list_python_i18n_modules.py
  - Lists Python modules expected to reference shared translations; used to keep migration checklists tidy.

- scripts/update_i18n.py
  - Batch update helper for moving keys between namespaces while preserving structure; advanced usage during large refactors.

- scripts/check_backend_hardcoded_cn.py
  - Fails if Chinese (CJK) characters are found hardcoded in backend Python. All user‑facing text must use i18n keys.

- scripts/check_naive_utc.py
  - Rejects `replace(tzinfo=None)` under `src/api/flaskr/` outside `to_naive_utc()` in `src/api/flaskr/util/datetime.py`. That call keeps the wall clock and drops the offset.
  - Regression tests: `python -m unittest discover -s scripts -p 'test_check_naive_utc.py'`.

- scripts/check_weak_test_shapes.py
  - Checks TypeScript unit and browser tests in lefthook and Static Checks.
  - In direct `test`, `it`, `test.each`, and `it.each` callbacks, a layout
    with a two-line minimum and a positive `fits` assertion needs a positive
    `fitsVertically` assertion for that same measured value on the same
    execution path, or a local helper whose `fits` predicate checks all four
    edges. A later assertion does not cover a path that `continue`s or
    `return`s, a conditional remeasurement leaves the original value on the
    other path, and a wrapping assertion in one branch does not wrap the
    other branch.
  - Rule modules live under `scripts/weak_test_shapes/`. Their fixtures under
    `scripts/testdata/weak_test_shapes/` show which assertions fail and pass.
  - Run `python scripts/check_weak_test_shapes.py` to verify the fixtures and scan the repository.

- scripts/check_uow_commit_sites.py
  - Ratchet for the backend unit-of-work migration (`src/api/flaskr/dao/uow.py`): counts `db.session.commit()` call sites under `src/api/flaskr/` outside `dao/` and compares them with `docs/generated/uow-commit-baseline.json`.
  - Fails when any file gains call sites, and also when sites disappear without shrinking the baseline; run with `--update` after a migration so the baseline only ratchets down.
  - Runs in lefthook pre-commit and in the `Static Checks` workflow; the migration plan lives in `docs/exec-plans/completed/uow-commit-site-migration.md`.

- scripts/check_utc_iso_serialization.py
  - Fails when backend production code joins `isoformat()` or `strftime()` to a `Z` suffix, including across lines and inside an f-string, or replaces `+00:00` with `Z`.
  - The only allowed implementation is the body of `to_utc_iso()` in `src/api/flaskr/util/datetime.py`. Code after that function is checked. `fmt()` calls the helper.
  - Runs in lefthook pre-commit and in the lint workflow.

Notes
- Legacy allowlists for unused/missing translations have been removed; CI enforces clean state by default.
- See `docs/references/i18n.md` for the complete i18n workflow and conventions.

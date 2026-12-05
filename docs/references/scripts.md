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

- scripts/frontend-label-check/
  - Reports Web frontend wording that bypasses the language picker. With the repository's frontend Node version, run `npm ci --ignore-scripts`, `npm test`, and `npm run check` from this directory. The checker installs its pinned compiler independently.
  - Check out the proposed revision to evaluate it locally. The candidate CI workflow runs the same `npm run check` command. To use a separate checkout or fixture, pass `npm run check -- --root /path/to/src/web`.
  - Each report includes the UI use, category, and source expression. Wording findings return a successful exit status during evaluation. A source read or syntax failure returns a nonzero status.
  - The candidate traces JSX labels and text, common toast and confirmation calls, helper returns, and imports. Unresolved expressions need triage. See the [rollout plan](../exec-plans/active/frontend-label-checker.md) for remaining coverage.

- scripts/check_uow_commit_sites.py
  - Ratchet for the backend unit-of-work migration (`src/api/flaskr/dao/uow.py`): counts `db.session.commit()` call sites under `src/api/flaskr/` outside `dao/` and compares them with `docs/generated/uow-commit-baseline.json`.
  - Fails when any file gains call sites, and also when sites disappear without shrinking the baseline; run with `--update` after a migration so the baseline only ratchets down.
  - Runs in lefthook pre-commit and in the `Static Checks` workflow; the migration plan lives in `docs/exec-plans/completed/uow-commit-site-migration.md`.

Notes
- Legacy allowlists for unused/missing translations have been removed; CI enforces clean state by default.
- See `docs/references/i18n.md` for the complete i18n workflow and conventions.

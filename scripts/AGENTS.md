# Repository Scripts Rules

This file owns engineering rules for shared maintenance and generation scripts
under `scripts/`, including translation utilities and AI-doc tooling.

## Scope

- Apply this file to `scripts/`, including Python and JavaScript generators,
  validation scripts, translation helpers, and repo-maintenance utilities.

- Script engineering conventions live in the
  [engineering baseline](../docs/engineering-baseline.md), especially:
  [Testing Expectations](../docs/engineering-baseline.md#testing-expectations),
  [CI/CD And Release Workflow](../docs/engineering-baseline.md#cicd-and-release-workflow),
  [Environment Configuration](../docs/engineering-baseline.md#environment-configuration),
  and [Internationalization Rules](../docs/engineering-baseline.md#internationalization-rules).

- This directory owns repeatable repo maintenance, translation validation, and
  knowledge-index generation and instruction validation used locally and in CI.

- Script changes can rewrite tracked files or change automation behavior, so
  keep ownership and side effects explicit.

## Do

- Inspect the script’s current call sites, declared outputs, and sibling
  checker or generator scripts before changing behavior.

- Keep script inputs, outputs, and file ownership explicit, repo-relative, and
  predictable so local runs and CI jobs behave the same way.

- Prefer idempotent behavior for maintenance and generation scripts that may
  be rerun in CI or by multiple contributors.

- Keep generator and checker pairs aligned whenever generated artifacts,
  validation markers, or expected file inventories change.

- Keep script-facing text, comments, and documentation English-only; user-
  facing translations still belong in shared i18n data rather than in scripts.

## Avoid

- Do not silently rewrite tracked files outside the script’s declared
  ownership.

- Do not hardcode machine-specific paths, secrets, or local-only assumptions
  into shared scripts.

- Do not let validation scripts drift from the artifacts or invariants they
  are supposed to verify.

- Do not mix unrelated responsibilities into one script when an existing
  generator, checker, or migration utility already owns the surface.

## Commands

- `python scripts/check_repo_harness.py` validates the AI-doc ownership,
  knowledge metadata, and generated-file model after doc-tooling changes.
- `python scripts/check_architecture_boundaries.py` validates the committed
  frontend/backend boundary baseline and fixture coverage.
- `python scripts/check_weak_test_shapes.py` checks frontend tests for known
  weak assertions. Keep each rule and its fixtures aligned so Static Checks
  and lefthook enforce the same behavior.
- `python -m unittest discover -s scripts -p 'test_rule_margins.py'` proves
  the margin rule accepts only executable bounds.

- `python scripts/build_repo_knowledge_index.py` regenerates the knowledge
  indexes, generated document inventory, and ignored harness health snapshot.
- `python scripts/build_repo_knowledge_index.py --health-only` refreshes only
  `docs/generated/harness-health.md`. This optional report is not a committed
  artifact or a prerequisite for harness validation; regenerate it after
  switching branches before relying on its contents. Committed indexes and
  enforcement baselines remain subject to their existing checks.

- `python scripts/check_translations.py && python scripts/check_translation_usage.py --fail-on-unused`
  is the shared translation validation pass after translation-tooling changes.

- `python scripts/generate_languages.py` refreshes locale metadata when
  translation inventory behavior changes.

## Tests

- Run the nearest checker after changing any generator or maintenance script.
- Run `python scripts/check_architecture_boundaries.py --run-fixture-tests`
  after changing the boundary checker or its fixture inventory.

- When a script writes tracked files, rerun it and review the resulting diff to
  confirm deterministic output.

- When translation scripts change, rerun translation parity, translation usage,
  and locale-metadata checks in the same task.

- When knowledge generation or validation changes, run
  `python -m unittest discover -s scripts -p 'test_repo_knowledge_index.py'`.
  Stage new Markdown/MDX before regeneration so Git-tracked discovery includes it.
  When any changes are staged, the harness rejects unstaged tracked Markdown/MDX,
  including referenced documents, because it reads the entire working-tree graph.
  Clear `assume-unchanged` and `skip-worktree` flags on tracked documents before
  pending-commit validation; these flags can hide edits from `git diff`.
  Finish staging intended document changes or set aside their unstaged edits;
  validation never changes the index for you. Local links must name indexed
  files/directories, including aliases and their destinations; a local-only
  target is not evidence that the link survives checkout.
- Gardening summaries are ignored reports produced by
  `python scripts/run_harness_gardening.py`; preserve UTC/HEAD provenance and
  keep them out of canonical inventories.
- When instruction validation changes, run its focused tests and
  `python scripts/check_repo_harness.py`. Regenerate knowledge indexes only
  when their source documents or metadata change, then run lefthook checks.

## Related Skills

- `SKILL.md` is the repository-level skill routing index.

- `src/api/SKILL.md` and `src/web/SKILL.md` remain the right entry points
  when a shared script change is tightly coupled to backend or frontend
  behavior.

- Keep durable script rules here, and create a focused skill only when the
  same multi-step maintenance workflow repeats often enough to justify it.

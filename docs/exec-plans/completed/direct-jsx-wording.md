# Check direct JSX wording in frontend CI

## Purpose / Big Picture

Catch untranslated captions and accessible names before a frontend change merges.
[Issue #16](https://github.com/LollaFox/ai-shifu/issues/16) defines the command's scope.

## Progress

- [x] 2026-12-08 UTC — Exercise the standalone command against temporary frontend projects.
- [x] 2026-12-08 UTC — Verify zero findings on the product wording revision and add the CI step.
- [x] 2026-12-08 UTC — Cover grouped literals, multiline diagnostics, and JSX syntax errors found during review.

## Surprises & Discoveries

The TypeScript parser accepts some TypeScript-only syntax in JSX files. Its public
syntactic diagnostics identify those cases without running project type checking.

## Decision Log

Keep discovery of JSX children and accessible-label attributes separate from
value inspection so later work can add call tracing. See the
[checker design](../../design-docs/direct-jsx-wording.md).

## Outcomes & Retrospective

The command scanned 313 product files on the product-fixes base with zero findings.
The frontend suite passed all 4,198 tests. The full frontend type-check reported
the same eight diagnostics on the base revision and the checker branch.

## Context and Orientation

The frontend package owns the command and the existing Frontend Tests workflow
selects relevant CI runs. Product fixes are tracked in
[PR #3487](https://github.com/ai-shifu/ai-shifu/pull/3487).

## Plan of Work

Specify the findings at the command boundary, add file selection and error
handling, then enable the full scan on the integrated product revision.

## Concrete Steps

From `src/web`, run `npm ci`, `node --test scripts/check-jsx-wording.test.ts`,
`npm run check:jsx-wording`, and `npm run test:ci`.

## Validation and Acceptance

The command must print each finding's location and text, identify scan errors,
and finish checking the other files. A complete clean scan exits successfully.

## Idempotence and Recovery

The command reads source files. Fix the reported wording or unreadable input and
rerun it. Recheck the full scan when changing the integration base.

## Interfaces and Dependencies

The command uses Node and the frontend's TypeScript compiler. The named-reference
table supplies character values for JSX markup. Frontend CI invokes the same
package command available to developers.

# Evaluate the TypeScript frontend label checker

## Purpose / Big Picture

Find product-authored UI wording that bypasses the lookup controlled by the language picker, including wording returned by an imported helper. Acceptance concerns the code path supplying the wording. The check stops once it identifies the source. Evaluate findings in report-only CI before enforcing them.

## Progress

- [x] 2026-12-05 12:56 UTC — Saved the Python gate and implemented an isolated, report-only TypeScript candidate with an exact compiler pin.
- [x] 2026-12-05 15:59 UTC — Ported the candidate to the current fork base and verified the compiler pin, helper-only change, unchanged catalog verdict, and production scan.
- [ ] Measure the complete candidate job on a hosted runner, triage findings, and add HTML-template coverage before enabling enforcement.

## Surprises & Discoveries

The full scan includes legitimate data expressions and React children in its unresolved count. Treating the entire count as localization defects would generate spurious failures.

On the candidate at `eb708e62e`, the local scan covered 592 source files. Its 73 literal reports map to 70 distinct source positions in 29 files. A conservative manual sample confirmed 22 product wording occurrences in seven files. These counts describe the current scan. The older gate also finds an image label inside an HTML string that the candidate misses.

The 1,624 unresolved reports are a separate analysis workload. For example, the billing screen uses a helper that returns the picker's lookup function. Replacing valid helpers to clear diagnostics would change application code unnecessarily. A scratch run on the real learning-mode helper produced no finding for its picker-backed label; changing only its listen branch to a literal produced a finding on the button with the helper's source line.

On base revision `143d58b15`, the ported candidate completed locally in about one second and reported 73 literal findings and 1,691 unresolved sources across 596 production files. The local scan time excludes installation and hosted job setup.

## Decision Log

Accept library-owned labels automatically and trace app-supplied wording or overrides. The provider registry used in the initial experiment has been removed. Use a tool-local compiler dependency. The [parser decision](../../adr/0002-trace-frontend-wording-with-typescript.md) and [baseline decision](../../adr/0001-preserve-the-original-label-baseline.md) define the target behavior.

## Outcomes & Retrospective

A helper-only edit is detectable without installing frontend dependencies. The candidate reports both the control and the source. Its findings require classification before enforcement.

## Context and Orientation

The candidate and its npm-generated lockfile live in `scripts/frontend-label-check/`. The earlier Python gate is available through the rollback reference below.

## Plan of Work

Record the candidate output on a pinned commit. Verify supported source patterns, identify genuine product copy, then fix confirmed findings before freezing the snapshot.

## Concrete Steps

In the candidate directory run `npm ci --ignore-scripts`, `npm run type-check`, `npm test`, and `npm run check`. The scan uses the proposed checkout's Web frontend by default. For a separate checkout or fixture, pass `npm run check -- --root /path/to/src/web`.

## Validation and Acceptance

Record the hosted job duration including setup against the ten-second budget. Before cutover, cover translated HTML-template attributes, distinguish user data from unexplained origins, and test PR comparison and exemption retirement on the trusted target branch.

## Idempotence and Recovery

The candidate scan is read-only. The original Python revision is `8925bae8d7f816fe5f3961b47bd0c0055955ab1a`. The local rollback branch `codex/frontend-label-gate-python-v1` preserves that exact tree for optional use.

## Interfaces and Dependencies

The candidate uses the frontend's Node version and its own exact `typescript` dependency. The workflow evaluates frontend and checker changes in pull requests, runs on pushes to the fork's `codex/picker-wording-gate` integration branch, and supports manual dispatch.

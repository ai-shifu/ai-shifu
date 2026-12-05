# Evaluate the TypeScript frontend label checker

## Purpose / Big Picture

Find product-authored UI wording that bypasses the lookup controlled by the language picker, including wording returned by an imported helper. Acceptance concerns the code path supplying the wording. The check stops once it identifies the source. Evaluate findings in report-only CI before enforcing them.

## Progress

- [x] 2026-12-05 12:56 UTC — Saved the Python gate and implemented an isolated, report-only TypeScript candidate with an exact compiler pin.
- [x] 2026-12-05 15:59 UTC — Ported the candidate to the current fork base and verified the compiler pin, helper-only change, unchanged catalog verdict, and production scan.
- [x] 2026-12-05 16:32 UTC — Integrated template coverage, source provenance, library prop tracing and trusted revision comparison.
- [x] 2026-12-05 16:45 UTC — Triaged the pinned upstream and launch scans, cleaned up product wording and froze a snapshot with zero exemptions.
- [ ] Measure the complete gate on a hosted runner before enabling enforcement.

## Surprises & Discoveries

The full scan includes legitimate data expressions and React children in its unresolved count. Treating the entire count as localization defects would generate spurious failures.

On the candidate at `eb708e62e`, the local scan covered 592 source files. Its 73 literal reports map to 70 distinct source positions in 29 files. A conservative manual sample confirmed 22 product wording occurrences in seven files. These counts describe the current scan. The older gate also finds an image label inside an HTML string that the candidate misses.

The 1,624 unresolved reports are a separate analysis workload. For example, the billing screen uses a helper that returns the picker's lookup function. Replacing valid helpers to clear diagnostics would change application code unnecessarily. A scratch run on the real learning-mode helper produced no finding for its picker-backed label; changing only its listen branch to a literal produced a finding on the button with the helper's source line.

On base revision `143d58b15`, the ported candidate completed locally in about one second and reported 73 literal findings and 1,691 unresolved sources across 596 production files. The local scan time excludes installation and hosted job setup.

### Pinned launch scan

Node 22.23.4 and TypeScript 5.8.3 ran the checker from
`c56e4ef563ace5e82ff35c33654531b7d6a406d5` on all three revisions. Coverage
includes the production JS and TypeScript sources under `src/web/src`.
Declarations, tests, specs and test-support files are outside the scan.
A report identifies a use and origin. One origin can supply multiple uses.

| Source revision | Files | Literal reports | Unresolved reports |
| --- | ---: | ---: | ---: |
| Upstream main `143d58b15af535415c64f4371d331997aced4f02` | 596 | 89 | 1,748 |
| Integrated checker work before the application cleanup `e9d71d5c1530d7f98f8ba9254bc6054d202e0243` | 597 | 66 | 1,748 |
| Launch sources `c56e4ef563ace5e82ff35c33654531b7d6a406d5` | 597 | 0 | 1,733 |

The 89 upstream literal reports point to 82 source positions. The earlier
application cleanup in `b82ab801c` covers 23 reports, including the crash
screen, classroom Ask controls and time select names. The separate application
commit `cfbb6f3722e76b2c9faaa060cc04398818c85f0d` resolves the remaining
labels, accessibility text and presentation formats. For example, it supplies
picker-backed names for four dashboard metric controls and marks redundant
artwork as decorative. The same commit marks six notification editor
placeholders as code. Their inserted values are the runtime template syntax,
and the adjacent descriptions come from the picker.

The checker follows the same binding for a printed address and its link
target, recognizes the editor's marked template tokens, and follows proven
early returns for pagination sentinels and translated billing provider
labels. Regression cases still report a literal link caption, plain text
marked as code, a page label that reaches the button, and a provider fallback
that can actually render. Course author titles, the verified localized
requeue message and library-owned defaults already have provenance checks.
Their app-owned fallbacks and overrides are covered by the CLI fixtures.

The launch's 1,733 unresolved reports refer to 1,032 source positions.
They remain diagnostic because the scan did not establish their provenance.
Grouping by the operation printed in each report gives this inventory.

| Reported operation | Reports | Examples |
| --- | ---: | --- |
| Call | 1,273 | React state and memo hooks, date part lookup, library formatter, or resize handle rendering |
| Property of a call result | 71 | Course follow-up content and ratings comments reached through API response collections |
| Identifier or property | 283 | Component props, children, dynamic menu text and error message fields |
| Syntax node | 85 | Arrow functions, array literals and spread elements |
| Other expressions | 20 | Computed message keys and third-party form prop spreads |
| Recursive value | 1 | Updating the course keyword collection from its current state |

The enforcing comparison against upstream passed with zero literal findings
and seven newly reported unresolved sources. These are two currency code
reads, two forwarded picker labels in the outline, one runtime error
diagnostic, and two MarkdownFlow link formatting expressions. New unresolved
paths remain visible in comparison output.

The product wording snapshot contains zero exemptions. The 46 checker tests,
strict checker and frontend type checks, 4,179 frontend tests across 321
suites, translation validation and repository hooks passed.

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

Compare the same checker against archived sources from the pinned revisions.
Run these commands from the repository root with Node 22.23.4.

```bash
npm --prefix scripts/frontend-label-check ci --ignore-scripts
audit_dir=$(mktemp -d)
upstream=143d58b15af535415c64f4371d331997aced4f02
launch=c56e4ef563ace5e82ff35c33654531b7d6a406d5
for revision in "$upstream" "$launch"; do
  mkdir "$audit_dir/$revision"
  git archive "$revision" src/web | tar -xf - -C "$audit_dir/$revision"
  node scripts/frontend-label-check/cli.mjs --root "$audit_dir/$revision/src/web" > "$audit_dir/$revision.txt"
done
node scripts/frontend-label-check/cli.mjs --snapshot "$launch" > "$audit_dir/baseline.json"
cmp "$audit_dir/baseline.json" scripts/frontend-label-check/baseline.json
```

## Validation and Acceptance

Record the hosted job duration including setup against the ten-second budget before cutover. The pinned launch scan and snapshot comparison are recorded above.

## Idempotence and Recovery

The candidate scan is read-only. The original Python revision is `8925bae8d7f816fe5f3961b47bd0c0055955ab1a`. The local rollback branch `codex/frontend-label-gate-python-v1` preserves that exact tree for optional use.

## Interfaces and Dependencies

The candidate uses the frontend's Node version and its own exact `typescript` dependency. The workflow evaluates frontend and checker changes in pull requests, runs on pushes to the fork's `codex/picker-wording-gate` integration branch, and supports manual dispatch.

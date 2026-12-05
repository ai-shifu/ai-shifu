# Roll out the TypeScript frontend wording checker

## Purpose / Big Picture

Find product-authored UI wording that bypasses the lookup controlled by the language picker, including wording returned by an imported helper. Acceptance concerns the code path supplying the wording. The check stops once it identifies the source. Review the launch wording and measure the enforcing command on a hosted runner before activating it in Frontend Tests.

## Progress

- [x] 2026-12-05 12:56 UTC — Saved the Python gate and implemented an isolated, report-only TypeScript candidate with an exact compiler pin.
- [x] 2026-12-05 15:59 UTC — Ported the candidate to the current fork base and verified the compiler pin, helper-only change, unchanged catalog verdict, and production scan.
- [x] 2026-12-05 16:32 UTC — Integrated template coverage, source provenance, library prop tracing and trusted revision comparison.
- [x] 2026-12-05 16:45 UTC — Triaged the pinned upstream and launch scans, cleaned up product wording and froze a snapshot with zero exemptions.
- [x] 2026-12-05 16:54 UTC — Verified staged-index enforcement, including a
  helper-only picker lookup, a literal and a syntax error with a fixed working
  copy. Verified that the PR path uses both event parents of the merge preview.
- [x] 2026-12-05 17:05 UTC — Verified the complete enforcing path on
  GitHub-hosted runners. All eight scenarios met the ten-second budget.
- [ ] Verify the required Frontend Tests job on the upstream pull request.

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

### Final review follow-up

The updated checker scanned 597 production files and reported zero literal
findings and 1,843 unresolved sources. The staged enforcing comparison
against upstream main `143d58b15af535415c64f4371d331997aced4f02` passed with
zero literals and 11 newly reported unresolved sources. Seven are listed
above. The four additional reports trace unresolved model multiplier
data through its shared display formatter. The frozen baseline still has
zero exemptions.

The review fixtures cover button input captions, native and library property
precedence, a fixed translation language, reassigned labels, and notification
wording. Mutating the referral validation toast, its shared form notification,
and the publish alert title produced three located findings in a production
scan. The strict tool doctor failed with the checker packages missing and passed
after the locked install. The crash-screen reload banner now renders from the
bundled catalog in all eight locales when the translation API is unavailable.
The shared catalog retains the previous key for clients on either version.

On the same local machine, three single scans each took approximately 1.2
seconds before and after review. The local staged comparison against upstream
took approximately 2.5 seconds. The hosted trials above refer to the original
cutover and the revised gate still needs hosted timing.

## Decision Log

Accept library-owned labels automatically and trace app-supplied wording or overrides. The provider registry used in the initial experiment has been removed. Use a tool-local compiler dependency. The [parser decision](../../adr/0002-trace-frontend-wording-with-typescript.md) and [baseline decision](../../adr/0001-preserve-the-original-label-baseline.md) define the target behavior.

## Outcomes & Retrospective

The hook and Frontend Tests enforce the same version-pinned CLI. The
learning-mode fixture changes only the helper supplying the control's accessible
name. The output identifies the literal and the unchanged control. Users can
prepare the checker independently of the Web application's dependencies.

## Context and Orientation

The checker and its npm-generated lockfile live in `scripts/frontend-label-check/`.
See the [script reference](../../references/scripts.md) for setup and usage.
The earlier Python gate remains in the historical revision below.

## Plan of Work

Apply the pinned launch snapshot. Run the enforcing command on the staged
index and an immutable PR merge preview. Measure the hosted setup and scan
together using the existing Frontend Tests checkout.

## Concrete Steps

In the checker directory run `npm ci --ignore-scripts`, `npm run type-check`, `npm test`, and `npm run check`. The scan uses the proposed checkout's Web frontend by default. For a separate checkout or fixture, pass `npm run check -- --root /path/to/src/web`.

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

The [hosted proof](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884)
checked out immutable merge-preview commits on four-vCPU `ubuntu-latest`
runners. The merge preview and target came from the same full-history checkout
that Frontend Tests already uses. Each timer includes event SHA verification,
path selection, the locked checker dependency install, and the full enforcing
comparison and scan. The cold trials start with an empty npm cache and use the
runner's Node 24.22.3. The ordinary application trial uses the existing
Node 22.23.4 setup and Web install, which took 17 seconds separately and made
the checker install take 254 milliseconds. The existing checkout, Node setup
and Web install are outside the added-time measurement.

| Scenario | Gate exit | Added time |
| --- | ---: | ---: |
| [Complete cutover, cold run 1](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753670115) | 0 | 4.829 s |
| [Complete cutover, cold run 2](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753669868) | 0 | 8.140 s |
| [Complete cutover, cold run 3](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753670032) | 0 | 6.510 s |
| [Ordinary application change, Web npm cache](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753669936) | 0 | 5.151 s |
| [Checker-only change, cold](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753670030) | 0 | 6.706 s |
| [Picker-backed helper, cold](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753670014) | 0 | 5.525 s |
| [Hardcoded helper fallback, cold](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753669687) | 1 | 6.507 s |
| [Malformed helper, cold](https://github.com/LollaFox/ai-shifu/actions/runs/47545685884/job/145753669940) | 1 | 6.362 s |

The three cutover trials scanned 597 production files, found zero literals and
reported the same seven unresolved sources as the pinned launch comparison.
The hardcoded fallback pointed to the unchanged accessible control at
`LearningModeSwitch.tsx:114:31` and its source at
`learning-mode-options.ts:50:51`. The incomplete scan named the malformed
helper. The full local pre-commit hook returned the same three outcomes when
the helper was the only staged file and the working copy retained the original
source. All 48 checker tests and the checker typecheck passed.

Earlier shallow-checkout trials had longer tails. The
[initial enforcing run](https://github.com/LollaFox/ai-shifu/actions/runs/47544531884)
reached 11.595 seconds. The
[serial optimization](https://github.com/LollaFox/ai-shifu/actions/runs/47544999056)
still reached 10.299 seconds, and the
[parallel trial](https://github.com/LollaFox/ai-shifu/actions/runs/47545356683)
reached 12.947 seconds. The required Frontend Tests job already checks out
full history and installs frontend dependencies for application changes. The
final gate uses that job and keeps serial scans with in-memory Git inputs.

## Idempotence and Recovery

The checker is read-only. A malformed revision fails without editing the
snapshot. The original Python revision is
`8925bae8d7f816fe5f3961b47bd0c0055955ab1a`, preserved in the local historical
branch `codex/frontend-label-gate-python-v1`.

## Interfaces and Dependencies

The checker uses Node 22.23.4 or later and TypeScript 5.8.3. The staged
hook checks the index against the current commit by default. Frontend Tests
compares GitHub's verified PR merge preview to the target SHA and checks
pushes to main against the prior SHA. The gate scopes both paths to Web
source, checker inputs and wiring, and shared locale changes. Frontend Tests reuses its full-history
checkout and can use the npm cache from its existing Web dependency install.
Checker-only changes install the independent checker package. The separate
checker test workflow runs the typecheck and fixtures when checker code changes.

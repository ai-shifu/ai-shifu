# Usage scenes and payment

## Purpose / Big Picture

Make usage reports answer what the caller did. Changing that label must
preserve admission, the payer, exemptions and debits.

## Progress

- [x] 2026-12-30 11:59 UTC: Traced recording, admission, settlement and reporting.
- [x] 2026-12-30 12:04 UTC: Separated seven reporting codes from the price catalog and account binding.
- [x] 2026-12-30 12:13 UTC: Verified current and historical reports, gateway charges and localized controls.
- [x] 2026-12-30 12:13 UTC: Made standalone payment decisions explicit and checked the legacy decoder.
- [x] 2026-12-30 12:28 UTC: Verified date-scoped details, refund context, the full teacher breakdown and operator filter adoption.
- [x] 2026-12-31 03:42 UTC: Split editor simulation and its audio from course preview as the eighth scene.

## Surprises & Discoveries

The old debug code was also the only account reference for some standalone
requests. The old production code includes gateway calls. Settings previews
have no lesson id. Filtering them to visible lesson ids hides their charges.

## Decision Log

Keep the database unchanged. Reserve 1201 for historical data. Keep 1202 for
previews and 1203 for learning. Separate the fixed catalog key in the rate
table from the usage codes. See the [contract](../../design-docs/billing-subscription-design.md#223-usage_scene).
Use the recorded producer only to refine historical reports. Preserve the
original coarse group when there is no evidence for a more precise label.

Editor debug uses 1209. A debug session and the dedicated editor speech
endpoint supply this label independently of the preview mode used to run
the lesson. Settings tests remain tryouts. Older simulations have no
reliable discriminator from other previews. Preserve their recorded
classification. Include debug, preview and tryout in the same authoring
share so changing the label leaves the operator alert threshold intact.

## Outcomes & Retrospective

The server binds account payment on gateway calls. It marks standalone
requests with an operator and no payment binding explicitly as unbound.
Course identity still takes precedence. Creator authoring limits stay on their original entry
points. Existing eligibility and prices remain in effect.

After integrating the updated base, the affected Web suites, locale checks,
type check and lint passed. The standalone payer regression tests first
reproduced ambiguous metadata, then passed with explicit payment decisions.
The editor split tests initially identified the published title and a
missing authoring alert for debug charges. They now verify the draft title,
the unchanged alert and distinct scene totals. Course debit tests exercise
the same price and payer across all eight labels.

Review identified mismatched detail dates, missing refund context and a
partial breakdown of the full amount spent. Focused regressions now cover
those cases. Teacher reports keep the learning share relative to the full
total and show each populated scene separately. Filter tests verify the
applied pair and failure isolation on both operator screens.

## Context and Orientation

The API metering service records the operation. Billing owns eligibility,
ownership, rate lookups and debits. Both operator detail queries and the
creator ledger need to interpret old snapshots.

## Plan of Work

Update producers, reporting adapters, filters and labels in the same release.
Keep usage modes such as reading or listening separate from scene names.
Maintain the original permission checks for course-level details.

## Concrete Steps

From src/api run the metering, billing, creator analytics, dashboard and
authoring tests and then the full suite. From src/web run the ledger and
operator tests, lint and type checks. Validate all shared locale keys.

## Validation and Acceptance

Exercise every label against identical course and account requests. Compare
the charged wallet, price, free requests and the ledger. Include missing
payers, old direct usage, incomplete historical data, aliases, empty lesson
ids, cross-course permissions, grouping and pagination.

## Idempotence and Recovery

Deploy settlement and reporting readers before producers. Drain old workers
before new gateway calls arrive. This avoids recording new codes
before all consumers can display them. Roll back writers first and keep
compatible readers until all pending usage has settled. No DDL, historical rewrite or balance replay.

## Interfaces and Dependencies

Keep numeric storage and wire field names. The current debug filter selects
1209. The retired 1201 and old literal debug snapshots keep their previous
meaning. Upgrade API readers before displaying the current labels in the Web
client. The course analytics CLI passes the numeric filters through to the API.
Billing eligibility and the price catalog take no reporting scene as input.

### Operator credit usage filters

Follow the [frontend analytics policy](../../references/frontend-product-analytics.md).
Which combinations do operators actually apply, and which filters should
remain prominent in the two reports? For each UTC week and surface, divide
the number of accepted applications of a given scene and mode by the number
of all accepted applications on that surface. Count actions, including
intentional reapplications after a change or reset. This measures selection
share, independent of whether the subsequent query succeeds.

- Emit `operator_credit_usage_filter_applied` for authorized operators
  viewing course credit usage or the user's consumption ledger. Exclude
  guests and all learner, preview-player and teacher-only screens. An
  operator filtering for the preview scene is included.
- On the course report a scene choice applies immediately with the committed
  mode. The course mode and user consumption filters apply on search.
  Compare the pair with the current applied state in the mounted report.
  Skip unchanged pairs, all/all, reset, drafts, date or text edits alone,
  initial loads, paging, rerenders and retries.
- Use the shared tracking path. Ignore synchronous failures and rejected
  deliveries. No joins or identifiers are needed. Exclude amounts, text,
  contacts, dates and course, user or usage IDs.
- The reporting team can group this additive event in Umami. There is no
  backfill, event rename or change to existing consumers. Verify applied
  transitions, exclusions, allowed payloads and failures in the course
  and user report tests.

| Field | Type | Allowed values | Cardinality | Privacy class | Purpose |
| --- | --- | --- | --- | --- | --- |
| `surface` | string | `course`, `user` | 2 | non-personal | Report denominator |
| `usage_scene` | string | `all`, `learn`, `preview`, `debug`, `tryout`, `publish`, `profile`, `gateway`, `system` | 9 | non-personal | Selected scene |
| `usage_mode` | string | `all`, `learn`, `listen`, `ask`, `audition`, `test_ask`, `other` | 7 | non-personal | Selected mode |

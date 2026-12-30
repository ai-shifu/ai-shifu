# Usage scenes and payment

## Purpose / Big Picture

Make usage reports answer what the caller did. Changing that label must
preserve admission, the payer, exemptions and debits.

## Progress

- [x] 2026-12-30 11:59 UTC: Traced recording, admission, settlement and reporting.
- [x] 2026-12-30 12:04 UTC: Separated seven reporting codes from the price catalog and account binding.
- [x] 2026-12-30 12:13 UTC: Verified current and historical reports, gateway charges and localized controls.
- [x] 2026-12-30 12:13 UTC: Made standalone payment decisions explicit and checked the legacy decoder.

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

## Outcomes & Retrospective

The server binds account payment on gateway calls. It marks standalone
requests with an operator and no payment binding explicitly as unbound.
Course identity still takes precedence. Creator authoring limits stay on their original entry
points. Existing eligibility and prices remain in effect.

All nine affected Web suites passed (185 tests), as did locale checks and
lint. The Web type check reports four navigation test errors reproduced on
the unmodified base in NavHeader.test.tsx. The backend suite passed with
125 skips. The standalone payer regression tests first reproduced ambiguous
metadata, then passed with explicit payment decisions.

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

Keep the same numeric storage and wire field names. Read old debug, learning
and production strings as aliases. Billing eligibility and the price catalog
take no reporting scene as input. All changes are local to the API, Web
client and shared translations.

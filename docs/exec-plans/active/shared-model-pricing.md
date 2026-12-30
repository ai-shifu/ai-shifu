# Shared model pricing

## Purpose / Big Picture

Use one operator-managed production price for each model across all new
LLM and TTS usage. Keep eligibility, the payer and the reported scene intact.

## Progress

- [x] 2026-12-30 13:01 CST: Trace rate selection, recording and operator updates.
- [x] 2026-12-30 13:06 CST: Check live rate parity using both API deployments and the settlement worker.
- [x] 2026-12-30 13:08 CST: Verify shared pricing, exemptions and historical replay.
- [x] 2026-12-30 13:21 CST: Reproduce the zero request placeholder masking TTS character rates and cover it with regression tests.
- [ ] 2026-12-30 13:21 CST: Verify production settlement after the application release.

## Surprises & Discoveries

Operators already edit only production rows. A separate preview or debug
wildcard can mask an exact production rate. A TTS request rate can also mask
a per-character price.

## Decision Log

Record the production rate source on all new usage in existing
server-owned metadata. An unmarked historical record retains its own rate
source. This avoids a global cutover date across independent installations.
Estimates use the shared catalog. Keep all effective windows and scene labels.
Only the zero-priced bootstrap request wildcard defers to character rates
for new usage. Keep explicit free prices and historical metric selection.

## Outcomes & Retrospective

The API and worker checks matched for each tested LLM and voice across all
three scenes. Tests reproduced stale prices and missing charges on the old
lookup. Operator changes now pass the effective-time and eligibility checks.
After release, check a fresh non-production record and compare its ledger
breakdown with the production price active when the record was created.

## Context and Orientation

The metering recorder persists usage. Billing settlement and daily rebuilds
share `billing/charges.py`. Operator configuration already versions production
rates. See [the pricing contract](../../design-docs/billing-subscription-design.md#37-credit_usage_rates).

## Plan of Work

Test conflicting legacy rates, operator changes and exemption boundaries.
Update recording, lookup, bootstrap and operator guidance together.

## Concrete Steps

Run `python -m pytest tests/service/billing tests/service/metering
tests/service/shifu/test_admin_config_rates.py tests/service/shifu/test_ask_preview_route.py -q`
from `src/api`. Run repository checks from the root.

## Validation and Acceptance

Compare identical LLM inputs and TTS output across all three scenes. Confirm
operator changes only affect subsequent usage, old records retain historical
amounts, and non-billable records still skip settlement.

## Idempotence and Recovery

Before rolling out writers, upgrade settlement workers or align legacy
catalogs to production using effective-dated rows. Compare all active keys
including wildcard rows. Keep old rows for historical lookups. Roll back
writers first and keep compatible readers for already recorded usage.
Never rerun bootstrap to synchronize live rates.

## Interfaces and Dependencies

No schema, operator API, credit ledger or queue changes. Existing deployments
can inspect the active windows in `credit_usage_rates` before deployment.

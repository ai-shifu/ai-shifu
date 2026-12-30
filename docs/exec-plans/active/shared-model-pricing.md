# Shared model pricing

## Purpose / Big Picture

Use one operator-managed production price for each model across all new
LLM and TTS usage. Keep eligibility, the payer and the reported scene intact.

## Progress

- [x] 2026-12-30 13:01 CST: Trace rate selection, recording and operator updates.
- [x] 2026-12-30 13:06 CST: Check live rate parity using both API deployments and the settlement worker.
- [x] 2026-12-30 13:08 CST: Verify shared pricing, exemptions and historical replay.
- [x] 2026-12-30 13:21 CST: Reproduce the zero request placeholder masking TTS character rates and cover it with regression tests.
- [x] 2026-12-30 13:33 CST: Check mixed-version settlement and document worker-first rollout.
- [x] 2026-12-30 14:02 CST: Verify the price source on new ORM inserts and preserve unmarked historical rows on update.
- [x] 2026-12-30 14:04 CST: Check production coverage before rollout with a read-only billing command.
- [ ] 2026-12-30 14:04 CST: Verify production settlement after the application release.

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

Both runtime writers use the metering recorder. The ORM stamps the price
source on insert only. Direct SQL and bulk inserts bypass this hook. Keep
runtime writes on the recorder. Billing settlement and daily rebuilds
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

Before upgrading an existing installation, run
`flask console billing audit-shared-rates` from the candidate release against
the target catalog. This read-only command checks active positive debug and
preview rates at one UTC instant. It uses the same production quotes as
settlement, including wildcards, aliases and the selected speech metric.
It checks where provider and model wildcards overlap. For example, a zero
price for `voice/*` can override a paid `*/special` rate for `voice/special`
even when the catalog has no explicit entry for that pair. Verify that each
flagged route is enabled before making any price changes. Run with the target
site's model settings so the audit checks rates such as `*/special` for each
configured provider of the same model.

Exit 1 lists each price that would be missing or zero. Reconcile these
entries before rollout. Confirm intentional free pricing with the operator,
and configure any missing paid prices in the production catalog with the
approved effective time. Rerun the check and review any remaining exceptions.
Do not copy a legacy price automatically. Different scenes can disagree.
Repeat the check after scheduled changes because it evaluates current rates.

In imported or manually maintained catalogs, reserve the request seed ID
`credit-rate-tts-production-request-d` for the bootstrap row. A zero price
on that wildcard always allows character pricing for new usage. Rewriting
the same row in place cannot express a deliberate free request. Give an
explicit free request its own rate ID and effective window. The operator
screen only edits output character prices for speech.

Upgrade all settlement workers before rolling out usage writers. Confirm
that every worker understands the new pricing marker before any writer
emits it. Keep legacy prices in place while old writers remain. On a fresh
installation with production-only seeds start only updated writers.
Even with identical catalogs, an old worker can select the zero
TTS request seed over a positive character price and finalize a zero debit.

When aligning prices ahead of release, use effective-dated rows. Compare
all active keys including wildcards and preserve historical windows.
Never rerun bootstrap to synchronize live rates. Roll back writers first
and keep compatible readers for already recorded usage.

## Interfaces and Dependencies

No schema, operator API, credit ledger or queue changes. Existing deployments
can inspect the active windows in `credit_usage_rates` before deployment.

# Shared model pricing

## Purpose / Big Picture

Use one effective-dated model price across usage scenes. Preserve all columns,
indexes and historical rows. Keep the eligibility rules, payer and actual
usage scene for each request.

## Progress

- [x] 2026-12-30 13:06 CST — Check production price coverage for both API deployments and the settlement worker.
- [x] 2026-12-30 16:47 CST — Remove pricing metadata and the transition audit. Preserve posted metrics in daily reports.
- [x] 2026-12-30 17:37 CST — Keep the schema unchanged and verify conflicting prices against the shared query.
- [x] 2026-12-30 18:38 CST — Match course quotes to settlement, respect active speech prices and add a read-only coverage check.
- [ ] 2026-12-30 17:37 CST — Verify the deployed application and worker versions and check actual debits after release.

## Surprises & Discoveries

A later preview or debug price can win a lookup that ignores the stored
scene column entirely. The same problem can cause a same-second operator
save to overwrite a price outside the shared catalog. Speech billed per
request in the past may now have a per-character price. Reconstructing the
original ledger metric from a fresh quote can hide a posted debit.

## Decision Log

Use the existing production rows as the shared catalog. Keep the database
schema, the other rows and their identifiers intact. Requests never supply
a scene for pricing. Historical calculations use the time of use. Existing
debits remain authoritative. There is no new migration or backfill.

## Outcomes & Retrospective

Nine conflict cases failed against an unrestricted query and passed with
the shared catalog. Tests compare all columns of the six existing debug
and preview rates across an operator edit. A model with only a preview price
cannot supply a billable price or a display multiplier.

## Context and Orientation

See [the pricing contract](../../design-docs/billing-subscription-design.md#37-credit_usage_rates).
`CreditUsageRate.shared_query()` scopes pricing, model lists and operator
edits to production rows. New rates and the four bootstrap defaults use the
same stored value. The raw model remains available for other uses.

## Plan of Work

Keep estimates, delayed settlement, historical recalculation and the
operator API on the same price catalog. Preserve posted quantities and
debits in daily reports, including settlements after midnight.

## Concrete Steps

From `src/api`, run `python -m pytest tests/service/billing tests/service/metering
tests/service/shifu/test_admin_config_rates.py tests/service/shifu/test_ask_preview_route.py
tests/test_llm.py tests/migrations/test_billing_migration_schema.py -q`.
Run the full API suite and the Web rate configuration tests.

### Pre-release price check

From `src/api`, use the candidate build with the site's model routing
configuration and read-only database access. Run
`flask console billing check-rate-coverage` at release. Use
`flask console billing check-rate-coverage --at 2026-05-01T00:00:00Z` with
the desired UTC instant to check earlier or scheduled price windows.

The command checks all active declarations, including free prices, and all
three metrics for every configured LLM slot, even if the model has no rows.
It probes the shared calculator without writing usage, rates or ledger entries.
A missing price or a zero quote for a previously paid metric produces exit
code 1 and a JSON `gaps` array. A declared free price counts for gateway
eligibility. Check the reported provider, model and metric before release.
A free request rate may mask a paid character rate. Confirm intentional free
overrides and unused wildcard intersections.
For a missing paid rate, obtain the approved production price and effective
window and repeat the check. Never copy an arbitrary price from another row.
Compare enabled routes against the approved catalog as well. Routes absent
from both the active catalog and slot settings cannot be discovered. Verify
intentional free prices against the approved list.

## Validation and Acceptance

Verify matching input, cache, output and speech prices across all scenes
before and at a price change. Verify that nonbillable usage remains exempt
and previously settled usage cannot debit twice. Confirm that a paid legacy
price cannot replace a missing or free shared price. The first applicable
speech metric wins, even when free or rounded to zero. Course estimates
and settlement use the same calculation. Existing active per-request prices
keep priority regardless of ID. To switch to character pricing, confirm the
scope of each applicable request price and close its effective window at
the intended switch time. Preserve its historical interval.

## Idempotence and Recovery

Check production prices and effective windows for enabled models before
release. Keep the existing database as is. Do not rerun bootstrap on an
existing catalog. Upgrade processes that settle usage together and verify
their versions before relying on shared prices. Older workers still consult
the individual scene rows. New sites start with the updated application and
workers and seed just the four shared defaults. The speech request wildcard
starts inactive on new sites so character prices can take effect. Reseeding
only inserts missing rates and never resets a site's existing prices.

To roll back, restore the previous application versions. Older workers resume
scene-based price selection, so verify each scene's coverage before allowing
them to settle usage. No schema downgrade or wallet replay is required.

## Interfaces and Dependencies

The rate API omits both scene fields. Usage records, ledger metadata and
reports keep the actual usage scene. Rebuilding a day preserves existing
ledger entries and prices pending usage at its original timestamp.

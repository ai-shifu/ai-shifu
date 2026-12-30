# Shared model pricing

## Purpose / Big Picture

Use one effective-dated rate catalog for estimates, new usage and historical
recalculation. Preserve the payer, exemptions and usage scene for every record.

## Progress

- [x] 2026-12-30 13:06 CST: Check live rate parity for both API deployments and the settlement worker.
- [x] 2026-12-30 16:43 CST: Review the rate schema, usage writers, operator contract and settlement paths.
- [x] 2026-12-30 16:47 CST: Remove scene selection, metadata stamping and the transition audit. Preserve posted metrics in daily reports.
- [x] 2026-12-30 16:50 CST: Verify schema upgrade, downgrade and re-upgrade on a local copy of the active rates.
- [ ] 2026-12-30 16:50 CST: Coordinate the schema cutover and verify actual debits after release.

## Surprises & Discoveries

The same provider, model, metric and start time can appear in all three
catalogs. Narrowing the unique key before removing those duplicates fails.
A speech request settled per request can be priced per character in the
shared catalog. Reconstructing the original ledger metric from a new
quote can hide a posted debit.

## Decision Log

Use the production versions for all time windows, including closed ones.
The usage scene remains available for eligibility, attribution and reporting.
Historical recalculation uses the usage timestamp. Ledger entries remain
authoritative for actual debits. No bulk replay runs during migration.

## Outcomes & Retrospective

The isolated MySQL rehearsal retained all 166 production rows from a
498-row active catalog. All 15 retained columns matched before and after
the round trip. Separate tests cover expired rates, equal start times,
missing production prices and the exact change boundary.

## Context and Orientation

See [the pricing contract](../../design-docs/billing-subscription-design.md#37-credit_usage_rates).
The billing models and operator configuration share the versioned key.
Settlement and daily reporting use the same charge calculator for pending
usage. Seed identifiers remain stable. The initial zero request wildcard
allows a configured speech character rate to apply. Give an intentionally
free request its own ID and effective window.

## Plan of Work

Update the catalog schema, estimates, operator API and Web types together.
Verify that old usage without metadata and new usage select the same price
at the same instant. Keep billing eligibility and recorded scenes intact.

## Concrete Steps

Run `python -m pytest tests/migrations/test_shared_credit_rate_migration.py
tests/service/billing tests/service/metering tests/service/shifu/test_admin_config_rates.py
tests/service/shifu/test_ask_preview_route.py -q` from `src/api`. Run the
full API suite, the MySQL migration smoke tests and the Web rate tests.

## Validation and Acceptance

Verify identical billable LLM and speech inputs across the three scenes
and compare amounts immediately before and at a price change. Check that
nonbillable usage remains exempt. Rebuild a day containing a debit posted
after midnight and confirm the actual amount and original metric survive.
Replaying an already settled usage must not debit the wallet again.

## Idempotence and Recovery

This release requires a coordinated cutover. Old processes query a column
that the migration removes. New processes reading the old table could select
an unintended price. Do not mix versions against the same database.

1. Confirm the production price windows for all enabled routes. Prices
   present only in other scenes will be discarded. Stop API, worker and
   scheduled jobs that access the catalog. Drain in-flight work.
2. Back up `credit_usage_rates` and verify the backup before upgrading.
   MySQL can commit row deletion before starting DDL. Run `flask db upgrade`
   once with the candidate image. Do not rerun bootstrap on an existing site.
3. Compare all retained rows with the production subset of the backup.
   Check the lookup and unique keys and the Alembic revision before starting
   any services. If DDL failed, keep processes stopped and inspect the table.
   The revision checks both MySQL keys and tolerates an already applied ALTER.
4. Start the matching API and workers together. Verify historical quotes,
   new debits and a nonbillable example. Reopen traffic after verification.

To roll back, stop the services again. Downgrade revision `66158b2ed659`
and restore the non-production rates from the backup before restarting
older code. Preserve any subsequent operator edits. Downgrade alone restores
the old column and keys with production values for the retained rows.

## Interfaces and Dependencies

The rate API drops both scene fields. Usage, ledger and reporting interfaces
still identify the actual scene. Fresh installations run migrations and seed
four shared default rates. No schema change applies to usage or wallets.

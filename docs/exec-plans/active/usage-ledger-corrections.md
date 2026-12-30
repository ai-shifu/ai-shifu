# Read corrected usage consistently

## Purpose / Big Picture
Report the net cost of a usage event while retaining its historical ledger and every adjustment.

## Progress
- [x] Verify uniform pricing on the API used by SIM.
- [x] Verify the reporting paths and adjustment filters.
- [ ] Release the reviewed readers, check production, then refresh the reconciliation.

## Surprises & Discoveries
The grant filter accepts every positive manual adjustment. Daily metrics read the stored metric breakdown independently of signed ledger amounts.

## Decision Log
Match the original business identifier, payer and wallet. A reversal links to its adjustment. Keep the original charge on the immutable chronological ledger and use net charges for consumption analytics.

## Outcomes & Retrospective
No change to settlement, rate selection, wallet writes or schema. Deployment must precede the first correction.

## Context and Orientation
Billing owns the shared projection. Creator analytics, dashboard and operator reports consume it.

## Plan of Work
Test apply, reversal, duplicate prevention and unrelated entries. Verify both usage-day reporting and posting-day audit views.

## Concrete Steps
Run the focused billing, creator analytics and operator tests from src/api. Compare the archived statement before and after reversal in isolation.

## Validation and Acceptance
Keep usage counts and units unchanged. Credits must match the signed difference. Do not include corrections in manual grants.

## Idempotence and Recovery
Reads have no side effects. Rebuild affected usage days after either direction. Stop on divergent evidence.

## Interfaces and Dependencies
The adjustment references the original ledger BID. A multi-metric debit requires the exact historical net metric breakdown. Reversal records reference the apply BID.

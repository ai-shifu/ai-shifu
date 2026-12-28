# Operator package timing

## Purpose / Big Picture

Operators can schedule a plan without consuming the remaining days of the
current plan. The [product spec](../../product-specs/operator-user-points-grant.md)
owns the UI, timing and analytics contracts.

## Progress

- [x] 2026-12-28 22:43 UTC: Traced manual grants, referral reservations,
  provider restrictions and renewal events. Defined analytics before UI work.
- [x] 2026-12-28 22:53 UTC: Implemented the three paths and verified the
  dialog, grant API, wallet and renewal event execution.

## Surprises & Discoveries

The grant worker distinguishes one-time payment providers from the manual
provider. Reserving credits alone does not defer subscription activation.
Already absorbed preorders must also be excluded from renewal selection.
If the expiry worker is late, retry the request after the queued period
activates to avoid opening a second subscription.

## Decision Log

Keep the existing provider-managed restriction. Treat an explicit immediate
grant as a period replacement, including for the same product. Queue repeated
grants after already committed renewals without overwriting a paid preorder.
Use server time and recompute eligibility at submission.

## Outcomes & Retrospective

Billing and operations regression tests passed with ten skips for the
optional SaaS config plugin. The dialog and user page tests passed, as
did desktop and mobile checks using mocked APIs. The web type check
reported the same four NavHeader test errors on the base revision.

## Context and Orientation

The operations dialog uses the grant bootstrap and package POST in
`shifu/admin_operations/user_credits.py`. The billing entry point is
`manual_plan_grants.py`. Renewal events already release reserved grants.

## Plan of Work

Extend both DTOs, the dialog, translations and analytics. Use paid manual
renewals for deferred grants and the existing start or upgrade path otherwise.
Check real event execution and replay in addition to form submission.

## Concrete Steps

1. Exercise the grant API with no subscription, an active subscription,
   an explicit immediate choice and retries.
2. Inspect reserved credits, then process expiry events in tests.
3. Run dialog, service and repository checks before opening a PR.

## Validation and Acceptance

The current period and usable balance survive scheduling. Exactly one new
cycle starts per boundary. Only available credits trigger notifications.
The dialog reflects eligibility, confirmation timing and server results.

## Idempotence and Recovery

Serialize grants to one account. Return persisted order windows on retry.
Use the existing transaction, event retry and ledger idempotency mechanisms.
Deploy the worker before enabling writes. Keep worker support when rolling
back the UI until outstanding reservations have been fulfilled.

## Interfaces and Dependencies

Reuse existing order metadata, wallets and lifecycle events. No migration,
new payment call or new scheduler is required.

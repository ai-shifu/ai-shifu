# Operator package timing

## Purpose / Big Picture

Operators can schedule a plan without using up the current plan's remaining
days or competing with a customer's purchase. The
[product spec](../../product-specs/operator-user-points-grant.md) owns the
timing rules, rollout and analytics contract.

## Progress

- [x] 2026-12-28 22:43 UTC. Traced the operator API, billing cycles and
  provider restrictions. Defined analytics before changing the dialog.
- [x] 2026-12-28 22:53 UTC. Verified all three timing choices and retries.
- [x] 2026-12-30 09:55 UTC. Reproduced a paid renewal and an operator gift
  competing for the same period. Evaluated existing renewal and preorder paths.
- [x] 2026-12-30 10:04 UTC. Replaced early reservation with a waiting order
  and an event in the current dispatcher. Removed changes to payment adapters,
  credit release, referrals and paid subscription activation.
- [x] 2026-12-30 10:10 UTC. Verified all nine checkout boundary cases and
  demonstrated that six of them catch a stale clock.
- [x] 2026-12-30 10:15 UTC. Checked delayed processing, provider takeover,
  fixed paid periods, notification rollback, dispatcher recovery and replay.

## Surprises & Discoveries

A future paid renewal can release another order's reserved balance at the
same boundary. The existing worker realigns a paid preorder when the term
changes. A regular paid renewal instead needs its original boundary. The
Stripe webhook fallback can select a recent unissued order unless filtered.

## Decision Log

Keep payment priority and defer all accounting until the gift starts.
Use one event per subscription boundary and process gifts in request order.
Reuse the current credit grant path. A fixed renewal that would lose its
boundary prevents immediate replacement. A managed plan needs review.
Keep a locked checkout recheck because the plan can expire during the request.

## Outcomes & Retrospective

The targeted backend tests, the operator dialog and user page tests passed.
An isolated dispatcher exercise rolled back a failed notification, recovered
a stale claim and issued credits once. Web type checking reported the same
four navigation test errors as the base revision. The API and worker tests
used local databases and mocked payment providers.

## Context and Orientation

The operations dialog loads grant bootstrap and submits the package through
`shifu/admin_operations/user_credits.py`. The manual grant service creates
the order. `plan_grant_schedule.py` computes estimates and schedules a wake-up.
`renewal.py` rechecks the live state at the boundary.

## Plan of Work

Deliver the timing choice, server validation, translated messages, analytics
and regression tests together. Keep the existing schema and dispatcher.

## Concrete Steps

1. Run the operator plan tests under `src/api/tests/service/billing/` and
   the grant routes in `src/api/tests/service/shifu/test_admin_users.py`.
2. Run the billing, referral and operator suites, including concurrent
   payment, conflicting ledger and replay cases.
3. Run the dialog and user page Jest suites, translation and repository checks.

## Validation and Acceptance

Before activation, the subscription, wallet and ledger stay unchanged.
A paid period always precedes an unissued gift. At an available boundary
one gift starts and triggers one credit notification. Replaying either the
request or the event never issues another grant. The dialog distinguishes
estimated dates from dates of an immediately issued order.

## Idempotence and Recovery

Lock the account before looking up the request ID. Recheck the event claim
in the same transaction as fulfillment. Follow the product spec for worker
deployment, manual review, safe retries and rollback.

## Interfaces and Dependencies

The contract adds optional timing and preview fields. Existing clients can
omit them. The renewal worker must understand event type `7507` before
operators can schedule gifts. No new scheduler, provider call or migration
is required.

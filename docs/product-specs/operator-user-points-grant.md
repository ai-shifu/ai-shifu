---
title: Operator User Points Grant
status: implemented
owner_surface: frontend
last_reviewed: 2026-12-29
canonical: true
---

# Operator User Points Grant

## Scope

An operator can issue credits from the row action in
`Admin -> Operations -> Users`. The grant dialog shows the target account,
current usable balance, and displayed expiry. The balance link still opens the
user detail credits section for ledger review.

The dialog separates ordinary reward and compensation credits, referral
reward credits, and package grants. A package grant follows the package
endpoint and its own lifecycle. The ordinary credit flow does not create a
commercial order.

## Package timing

Use the server's `package_deferred_start_at` in grant bootstrap, independent
of the balance and of any manual credit expiry. With no active subscription
there is no choice and the plan starts immediately. Otherwise default to
`after_current` and allow an explicit `immediate` override. Show the timing
again at confirmation. A deferred grant starts at the end of the last
committed period. Credits stay reserved until that boundary. Immediate
activation replaces the active period and carries available plan credits
into the new period. Keep independently granted credits on their own dates.

### Package timing analytics

The operations team uses the weekly Umami event breakdown to decide whether
to keep the default. Among attempts with `has_active_plan=true`, measure
the share with `timing=immediate`. Compare error rates by timing across all
submitted attempts.

In Operations > Users, count each confirmed package grant submitted to the
API as one attempt. Each retry counts separately, even if it reuses the
request ID. Emit `operator_package_grant_result` once when the call settles.
Record `success` for a successful response and `error` for a server rejection
(including a stale timing preview, code `7129`) or a network failure. Use the
timing and active-plan status shown at confirmation for both outcomes.

Exclude cancellations, local form validation failures and bootstrap failures
that prevent submission, along with other grant types, guests and previews.
Count raw events, with no identifiers, joins, backfill or billing reconciliation.
This is an additive event. Dialog tests check exact fields, exclusions,
deduplication, both outcomes, and independence from tracking failures.

| Field | Type | Allowed values | Cardinality | Privacy | Purpose |
| --- | --- | --- | --- | --- | --- |
| timing | string | after_current, immediate | low | non-personal | Confirmed choice or immediate for a new subscription |
| has_active_plan | boolean | true, false | low | non-personal | Select attempts with a choice |
| result | string | success, error | low | non-personal | Measure terminal errors |

## Ordinary Credit Grant

- Enter a positive decimal credit amount and choose reward or compensation.
- Enter a positive integer validity duration in days, months, or years. The
  amount of time starts blank and the unit defaults to days.
- An optional note records operator context in the ledger.
- Review the amount, source, and estimated expiry in the confirmation step.
  After a successful request, the dialog reports the server's expiry and the
  user list refreshes with its filters and pagination intact.

Ordinary credits take effect immediately. Days are 24-hour periods. Months
and years clip to the destination month end when needed. The server computes
expiry from its UTC clock. The dialog refreshes its estimate at confirmation
and formats the persisted expiry for display after success.

## API

`POST /shifu/admin/operations/users/{user_bid}/credits/grant` requires an
operator and an eligible target account. An ordinary grant request includes:

```json
{
  "request_id": "grant-request-1",
  "amount": "100",
  "grant_source": "reward",
  "validity_value": 1,
  "validity_unit": "month",
  "note": "Campaign reward"
}
```

The route rejects the former `validity_preset` field. The result includes the
resolved UTC `expires_at`, grant and ledger identifiers, and the refreshed
credit summary. Reusing a request ID returns the original persisted grant and
expiry without writing or notifying again. Legacy rows can return null
duration fields.

The referral-reward variant uses `grant_type=referral_reward` and
`grant_source=reward`. Omit both duration fields. It uses the referral grant
service's own one-calendar-month rule. Package grants use
`POST /shifu/admin/operations/users/{user_bid}/packages/grant`.

The package request accepts `request_id`, `product_bid`, an optional `note`,
and optional `effective_mode` (`after_current` by default or `immediate`).
The server rechecks the active subscription at submission. The response
reports the resolved `effective_mode`, `current_period_start_at` and
`current_period_end_at` for the granted order. Retries return its stored
window. The existing restriction on provider-managed plans still applies.

The dialog echoes the bootstrap date as `expected_deferred_start_at`,
including an explicit null when there was no plan. A changed date, including
a change to or from null, returns `manualPlanGrantTimingChanged` before a
grant is saved. Reopen the dialog to confirm the new dates. Clients that omit this
field still use the current server state. An idempotent replay returns the
original order even when its creation changed the queue.

If the server response is lost, keep the package, timing and note locked
for a retry in the same dialog with the original request ID. Closing the
dialog ends that retry path. Check the account before issuing a fresh grant.

The bootstrap field `package_deferred_start_at` is null without an active
plan. It includes consecutive paid preorders and scheduled grants. A later
paid preorder takes priority, and an immediate change resets the boundary
for the remaining grants. Their reserved credits follow the revised dates.
When a paid preorder and an existing referral grant share one start, the
preview includes both full durations. Saving the operator grant puts the
preorder first, followed by the reward and the new package.

A Stripe upgrade would transfer renewal control to Stripe. Block that
checkout and any reopen until all scheduled operator plans have started.
Check for unresolved Stripe upgrades across the account, including orders
from an expired plan. A late payment can reactivate that plan. Return
`subscriptionCheckoutBusy` for either grant timing while an upgrade is
payable or its payment status is uncertain. If a locally timed-out order
has a checkout session, verify that Stripe reports it expired and unpaid
before granting. A provider-managed subscription returns
`adminPlanGrantProviderManagedConflict`. Native one-time upgrades can keep
the queue.

## Credit Accounting and Display

Ordinary grants create a credit bucket and corresponding ledger entry under
the subscription credit display family. They remain consumable within their
effective window without an active subscription. Top-up credits require an
active subscription to be consumable and can still appear in the top-up
breakdown.

The operator summary counts currently consumable credits in
`available_credits`. It displays the active subscription expiry when present,
or the earliest qualifying manual-grant expiry otherwise. The operator ledger
labels manual grants by source and displays any explicit note.

See [operator credit reads](operator-user-points-columns.md) and
[manual credit validity and analytics](../design-docs/billing-subscription-design.md#manual-operator-credit-validity)
for the related contracts.

## Verification

- `src/api/flaskr/service/shifu/admin_operations/user_credits.py` owns the
  operator write entry. `test_admin_users.py` covers API dispatch, summary
  refresh, and ledger classification.
- `src/api/tests/service/billing/test_manual_credit_validity.py` covers expiry,
  input rejection, persisted metadata, and retry behavior.
- `src/api/tests/service/billing/test_operator_plan_schedule.py` exercises
  real renewal events, release notifications, preorders and referral grants.
- `UserCreditGrantDialog.tsx` and its adjacent test cover input, confirmation,
  expiry estimates, and the submitted request.

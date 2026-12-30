---
title: Operator User Points Grant
status: implemented
owner_surface: frontend
last_reviewed: 2026-12-30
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
again at confirmation. A deferred grant starts at the next available
boundary. Credits are issued at activation. An explicit immediate grant can
replace the same plan or switch to a higher or lower tier. The dialog warns
that unused days are lost. For example, switching from a yearly plan to a
monthly plan starts the month now. Available plan credits carry over.
Independently granted credits keep their own dates.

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
For a scheduled grant, success means the server accepted the request.
Use the billing ledger to verify actual issuance.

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
`current_period_end_at` for the granted order. Retries return the same order
with an updated estimate while pending and the actual window once issued.

**Migration for existing callers.** Previously, a successful grant applied
immediately. If a user has an active plan, omitting `effective_mode` now
schedules the grant. Scripts that require an immediate switch must send
`"effective_mode": "immediate"` and check the returned mode before reporting
that credits are available. A user without an active plan still gets
immediate access.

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
plan. The preview accounts for paid renewals, preorders, referral rewards
and earlier gifts. The operator confirms estimated dates. Later payments
take priority, so repeated renewals can keep a gift waiting. A replacement
can also shorten the wait. The service leaves existing orders and ledger
entries unchanged.

A scheduled grant creates a zero-amount manual renewal order in `INIT`.
Only `scheduled_cycle_*` estimates are recorded. No payment, ledger entry,
reserved credit, lifetime credit or notification is created at scheduling.
The existing renewal dispatcher handles one `operator_plan_grant` event
(type `7507`) at the current boundary. The worker rechecks the account,
subscription and payments under lock. When the period is free it marks the
oldest eligible gift paid, sets the actual renewal window, and runs the same
credit grant and notification path as immediate issuance. Further gifts
wait for the next boundary.

An inactive or deleted plan, a plan with no credits, or an invalid cycle
does not delay later gifts. The order stays unissued. Estimates skip it
and a replay returns its original order ID with null dates. The dialog
omits the date range. Each boundary rechecks availability. If no gift can
be issued, the event fails for review. Restore the product configuration
and retry the original event as described below.

A renewal reminder can still open a checkout during its payment window.
After expiry, an order with no payment attempt no longer blocks a grant.
A local timeout alone cannot close an issued payment link. The service
uses stored payment evidence to ignore closed native trades and expired
unpaid Stripe sessions for the matching attempt. An open or unconfirmed
payment still requires reconciliation.

An outstanding gift allows customer upgrades, renewals and preorders.
At expiry a checkout that sees a due gift and no active cycle returns
`subscriptionCheckoutBusy` until the worker catches up. An immediate
grant also waits for unresolved payments. The existing renewal worker
can realign preorders. If a replacement would strand a fixed renewal or
reward, the operator receives `manualPlanGrantRenewalConflict` (7130) and
can choose to start after expiry. Provider-managed plans continue to return
`adminPlanGrantProviderManagedConflict`.

If a paid renewal or preorder has missing, already released or mismatched
reserved credits, both modes return `manualPlanGrantLedgerConflict` (7132).
Reconcile the order and credit records before granting a plan. Retrying
alone cannot repair the mismatch.

Scheduling requires an active subscription with no pending cancellation.
If the user has already scheduled cancellation or the plan is paused or
past due, the server returns `manualPlanGrantScheduleUnavailable` (7131)
without creating an order or changing the subscription. After the user
resumes the plan, the operator can schedule the gift again.

### Deployment and recovery

Deploy the worker first and verify that `BILL_RENEWAL_TASK_CONFIG.enabled`
and the existing renewal dispatcher are enabled before accepting schedules.
A failed claim is recoverable through the existing stale-claim mechanism.
Unresolved payments wait for the normal lifecycle worker. If the payment
remains uncertain past the order timeout after that worker finishes, or
if a third party takes over renewal or the user cancels after scheduling,
the event fails for manual review.
The gift remains unissued. Check failed events of type `7507`, reconcile
the payment or subscription, then run `console billing run-renewal-event`
with the original `--renewal-event-bid`. Avoid creating a replacement order.
During rollback keep the worker running until existing gifts are handled.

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
  real renewal events, activation notifications, preorders and referral grants.
- `src/api/tests/service/billing/test_operator_plan_stripe_checkout.py` covers
  checkout at expiry and simultaneous changes to the active plan.
- `UserCreditGrantDialog.tsx` and its adjacent test cover input, confirmation,
  expiry estimates, and the submitted request.

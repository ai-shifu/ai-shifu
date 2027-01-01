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

With no active subscription, the plan starts immediately. With an active
subscription, the dialog defaults to a free plan that waits behind everything
the user already holds and offers immediate activation. It shows the timing
again at confirmation.

A waiting plan joins the same queue as a purchased or rewarded one. Any tier
can wait and any number of plans can wait; each starts when the one before it
ends and its credits become available then. The customer can still buy
another waiting plan, or upgrade through a native payment provider, while a
granted plan waits.

An immediate grant can start the same plan or a higher or lower tier. The
running period is never cut short: the period ends on the later of its
current end and the end of the granted plan, and the dialog previews that
date. The credits of the running plan stay usable until then, and every
waiting plan moves behind the new period end with its credits still
reserved. Independently granted credits keep their own dates.

### Package timing analytics

The operations team uses the weekly Umami event breakdown to decide whether
to keep the default. Among attempts with `has_active_plan=true`, measure
the share with `timing=immediate`. This includes users who cannot preorder,
so the share measures how often operators use immediate grants.
Compare error rates by timing across all submitted attempts.

In Operations > Users, count each confirmed package grant submitted to the
API as one attempt. Each retry counts separately, even if it reuses the
request ID. Emit `operator_package_grant_result` once when the call settles.
Record `success` for a successful response and `error` for a server rejection
(including a stale timing preview, code `7129`) or a network failure. Use the
timing and active-plan status shown at confirmation for both outcomes.
For a preorder, success means the server reserved the next period.
Use the billing ledger to verify actual issuance.

Exclude cancellations, local form validation failures and bootstrap failures
that prevent submission, along with other grant types, guests and previews.
Count raw events, with no identifiers, joins, backfill or billing reconciliation.
This is an additive event. Dialog tests check exact fields, exclusions,
deduplication, both outcomes, and independence from tracking failures.

| Field | Type | Allowed values | Cardinality | Privacy | Purpose |
| --- | --- | --- | --- | --- | --- |
| timing | string | after_current, immediate | low | non-personal | Confirmed choice or immediate for a new subscription |
| has_active_plan | boolean | true, false | low | non-personal | Identify attempts with an existing plan |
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

The package request takes `request_id`, `product_bid`, an optional `note`
and optional `effective_mode`. On an active plan, omitting the mode now
requests a free preorder (`after_current`). Clients requiring immediate
activation must explicitly send `immediate`. The response reports the
resolved mode and the order's `current_period_start_at` and
`current_period_end_at` in UTC.

Older versions of the Operations dialog send only `request_id`, `product_bid`
and `note`. Without an active plan these requests still start the plan now.
With an active plan that takes a waiting plan they place one behind it,
whatever its tier.

Bootstrap also reports `package_grant_restriction`, which is
`provider_managed`, `renewal_pending`, `immediate_only` or null. For `immediate_only` the
subscription takes no waiting plan (it is scheduled to cancel, is not active
or has no current plan), so the operator must explicitly choose immediate
activation. Both choices are blocked for `provider_managed` and for
`renewal_pending`. The latter applies only if no subscription is running
and plan credits are still reserved. A blocked choice
makes no request and produces no grant result event. The server rechecks the
account on submission.

Bootstrap reports `package_running_period_end_at`, the end of the running
period or null without a subscription. The dialog uses it to preview the
expiry of an immediate grant. Older servers omit it and the dialog then shows
the plan's own end.

The dialog echoes `package_deferred_start_at` from bootstrap as
`expected_deferred_start_at`. This is the end of the last plan the user
already holds, the current period end when nothing waits, or an explicit
null if there is no active subscription. The server checks this value for
`after_current`, including the default request when there was no plan.
For an immediate grant the dialog also echoes `package_running_period_end_at`
as `expected_running_period_end_at` when the server provided it. Only this
end affects the immediate preview. A reward added to the queue in the
meantime leaves that preview valid. If the relevant date changed, the server
returns `manualPlanGrantTimingChanged` (7129) before writing anything.
Reopen the dialog to confirm the current dates. Older clients can omit
the preview. An explicit null asserts that there was no running plan.

If a response is lost, retry the unchanged request in the same dialog.
The original request ID returns the original order and period even after
activation. Closing the dialog ends this retry path. Check the account
before submitting a fresh request.

### Preorder and activation

- The server places the plan through the shared placement rules
  (`billing/plan_placement.py`). A trial product cannot be granted to a user who holds a plan, and a
  subscription managed by Stripe cannot receive a granted plan. A subscription that is scheduled
  to cancel or is not active takes no waiting plan. A running trial does: a
  plan granted to wait starts when the trial ends, and the operator chooses
  the immediate grant to replace the trial at once. A rejected waiting plan
  never switches the user immediately.
- Resolve a checkout that can still settle first. An already paid plan keeps
  its place in the queue; when it is due to start, wait for it to activate
  before granting. Referral rewards wait in the same queue. Immediate
  activation moves every waiting plan behind the new period end and cannot
  override a Stripe-managed plan.
- When no subscription runs but the user still holds reserved plan credits,
  a plan is stuck on a subscription that ended. The grant is refused with
  the pending renewal or reward message until that plan is resolved, because
  a new subscription beside it would strand those credits. The `grant-plan`
  command refuses the same state.
- A successful preorder is a zero-amount paid renewal order with provider
  `manual` and checkout type `subscription_preorder`. No payment request is sent.
  The normal renewal worker makes the reserved credits available and stages
  the notification at activation. If a paid plan is due to start, new
  purchases and grants must wait for activation. Use the normal renewal retry process
  for failed events. No new event type, job or schema migration is needed.

The account cancellation preview lists pending plans. Only amounts actually
paid trigger a refund warning. Stopping renewals alone preserves the order.
Completing account cancellation voids the free plans that wait, whether an
operator or the CLI granted them, removes their reserved credits and names
the next plan that stays, if any. Paid orders remain available
for manual refund review.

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
- `src/api/tests/service/billing/test_operator_plan_stripe_checkout.py` covers
  free preorder eligibility, reservation, activation, retries, payment conflicts
  and the nine checkout cases at expiry.
- `UserCreditGrantDialog.tsx` and its adjacent test cover input, confirmation,
  expiry estimates, and the submitted request.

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
subscription, the dialog defaults to one free preorder for the next period
and offers immediate activation. It shows the timing again at confirmation.

A free preorder occupies the same slot as a customer preorder. The plan
must qualify for a regular preorder at the same or a lower tier. Only one
can be pending. Credits become available when the next period starts.
Until then the customer cannot place another preorder or upgrade because
a platform-issued order cannot be offset against a customer payment.

An immediate grant can replace the same plan or switch to a higher or
lower tier. Unused days are lost and available plan credits carry over.
For example, replacing a yearly plan with a monthly plan starts the month
now. Independently granted credits keep their own dates.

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
With an eligible active plan they preorder the same or a lower tier.
An upgrade from a cached dialog now fails without changing the account.
Refresh the dialog and choose immediate activation to confirm an upgrade.

Bootstrap also reports `package_grant_restriction`. For `immediate_only`,
the operator must explicitly choose immediate activation. Both choices are
blocked for `provider_managed`, `preorder_pending` and `renewal_pending`.
If a plan expired with reserved credits, `renewal_pending` prompts the
operator to check the renewal or reward before starting a new plan. A
blocked choice makes no request and produces no grant result event.
Checkout validates the target and rechecks the account on submission.

The dialog echoes `package_deferred_start_at` from bootstrap as
`expected_deferred_start_at`. This is the current period end or an explicit
null if there is no active subscription. If that value changed, the server
returns `manualPlanGrantTimingChanged` (7129). Reopen the dialog to confirm
the current dates. Older clients can omit the preview.

If a response is lost, retry the unchanged request in the same dialog.
The original request ID returns the original order and period even after
activation. Closing the dialog ends this retry path. Check the account
before submitting a fresh request.

### Preorder and activation

- The server checks the current plan, payment provider, currency, tier,
  existing preorders and same-plan prepayment limit through the ordinary
  checkout code. Trial plans, platform-issued subscriptions and subscriptions
  managed by Stripe cannot receive a free preorder. A rejected preorder never
  switches the user immediately.
- Resolve pending cancellations and outstanding payments first. An already
  paid renewal keeps its purchased period. Wait for it to activate before
  making a free preorder. Referral credits follow the normal preorder rules.
  Immediate activation cannot move the boundary of a reserved renewal or
  reward, replace an outstanding preorder, or override a Stripe-managed plan.
- A successful preorder is a zero-amount paid renewal order with provider
  `manual` and checkout type `subscription_preorder`. No payment request is sent.
  The normal renewal worker makes the reserved credits available and stages
  the notification at activation. If a paid preorder is due, new purchases
  and grants must wait for activation. Use the normal renewal retry process
  for failed events. No new event type, job or schema migration is needed.

The account cancellation preview lists pending plans. Only amounts actually
paid trigger a refund warning. Stopping renewals alone preserves the order.
Completing account cancellation voids a pending operator preorder, removes
its reserved credits and clears the next plan. Paid orders remain available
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

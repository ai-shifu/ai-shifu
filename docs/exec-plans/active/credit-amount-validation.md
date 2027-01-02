# Reject credit inputs that would change on write

## Purpose / Big Picture

An operator must be able to tell whether the requested credit amount was
accepted exactly. Preserve the configured precision, existing balances,
settlement, and previously completed grants.

## Progress

- [x] 2027-01-02 09:04 UTC: Traced adjustments, deductions, grant retries,
      referral rewards, campaigns and product setup.
- [x] 2027-01-02 09:06 UTC: Reproduced ten failures in 27 focused cases
      on the original branch and passed all 27 after validation changes.
- [x] 2027-01-02 09:10 UTC: Verified the grant and campaign dialogs, localized
      feedback and runtime precision. Confirmed saved grants replay unchanged.
- [x] 2027-01-02 09:48 UTC: Verified ICU formatting for all eight locales,
      grant submission during config outages and round trips of small bonuses.
- [x] 2027-01-02 09:57 UTC: Preserved stored bonus digits across the campaign
      detail response and edits. Tested the serializer directly with a Decimal
      because SQLite converts large decimal values to floating point on insert.
- [ ] 2027-01-02 09:57 UTC: Merge the validated changes and archive the plan.

## Surprises & Discoveries

The web client receives billingCreditPrecision but did not use it. Converting
bonus text to a JavaScript number can discard digits before submission.

## Decision Log

Keep the two-place adjustment and deduction limits and whole referral rewards.
Use the configured precision for the other paths. Reuse the existing invalid
input states and localized feedback. A blocked submit is still a validation
failure, excluded from grant attempts. No new operator action is introduced.

If the browser lacks the configured precision, it checks the storage scale
and leaves any narrower limit to the server. Format saved numeric bonuses
as plain decimals when editing. Keep the operator's typed digits intact.

## Outcomes & Retrospective

The billing, referral and operator suites passed locally. All 149 related
web tests passed. The new tests include a stored grant of 10.01 retried as
10.005, a four-place grant and a rejected product update. No deployment,
schema update or external payment is needed to exercise these checks.

## Context and Orientation

Billing primitives own decimal conversion. The billing API exposes the check
to user operations. Wallets own saved grant results and duplicate protection.

## Plan of Work

Validate individual amounts before writes. Reuse existing form error paths.
Leave runtime configuration, storage, usage rates and settlement unchanged.

## Concrete Steps

Run the billing route, product CLI, grant validity and user operation tests
under src/api. Run package campaign, grant dialog and runtime config Jest
tests under src/web. Run the repository checks from the root.

## Validation and Acceptance

Exercise lower and higher configured precision, non-finite inputs, the
exclusive column limit, extra trailing zeros and replay of an old grant.
Rejected requests leave the ledger, wallet and product unchanged.

## Idempotence and Recovery

A repeated request for the same creator and grant key returns the saved result.
Revert the patch to restore prior input rules. There is no data migration.

## Interfaces and Dependencies

Keep parameter errors, existing request fields and the runtime config response.
The admin campaign product adds an exact text amount alongside the number.
See [operator credit amounts](../../design-docs/billing-subscription-design.md#operator-credit-amounts).
The limit applies per input. Aggregate wallet capacity remains a separate concern.

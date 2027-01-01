# Show spendable credits and frozen packs to teachers

## Purpose / Big Picture

Teachers should be able to reconcile the sidebar balance with credit details
when an expired plan leaves both an independent grant and a frozen pack.

## Progress

- [x] 2027-01-01 08:23 UTC: Checked wallet eligibility, the billing overview,
  current client grouping, and the plan queue on the current main branch.
- [x] 2027-01-01 08:26 UTC: Reproduced the missing breakdown and truncated
  balance with failing route and component tests.
- [x] 2027-01-01 08:36 UTC: Verified the read projection and both teacher
  views, including the older bucket response and localized display.

## Surprises & Discoveries

The UI floors the total but rounds the rows. Runtime categories describe
spending priority, so an independent grant can share the plan category.

## Decision Log

- Project the breakdown alongside the existing total. Keep wallet writes,
  admission, order state, and the ledger unchanged.
- Keep older overview responses usable with the existing bucket endpoint.
- Keep whole numbers in the sidebar. Show `<1` for positive balances below
  one credit and preserve the precise amounts in the details panel.

## Outcomes & Retrospective

The sidebar and credit details use the same spendable total. Independent
grants retain their expiry and held packs show a reason for exclusion.
The overview route tests and Web billing tests passed. The two components
were checked in Chromium at desktop and phone widths with synthetic data.
This check did not exercise a payment or change a real wallet.

## Context and Orientation

The billing service calculates available credit from active buckets at a UTC
instant. The sidebar and details share the overview cache. See the
[billing design](../../design-docs/billing-subscription-design.md) for the
API and measurement contract.

## Plan of Work

Group credits from one snapshot by display category, availability and expiry.
Use the result in both teacher views. Localize labels in every shared locale.

## Concrete Steps

Run the billing route tests and the sidebar, details and layout Jest tests
against the previous behavior, then implement the projection and UI.
Run the wider billing, type, lint, translation and repository checks.

## Validation and Acceptance

An expired plan with a 0.25 independent grant and a frozen pack shows `<1`
available in the sidebar and 0.25 in details. A current plan restores eligible
packs. Keep separate expiry dates, hide empty gifts and exclude future grants.
Revalidation must preserve navigation and avoid duplicate telemetry.

## Idempotence and Recovery

The additive overview can ship first. Roll back the UI or API independently.
There is no migration or balance repair.

## Interfaces and Dependencies

The teacher overview exposes an optional credit breakdown to Web. The old
bucket category and order APIs remain compatible.

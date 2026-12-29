# Billing Subscription Refactor

## Purpose / Big Picture

The creator billing and subscription-plan code grew feature by feature. The
backend module `src/api/flaskr/service/billing/` is about 47,000 lines in more
than 60 files, with two god modules (`checkout.py`, `subscriptions.py`),
verbatim-copied helpers, and business rules that exist only as repeated string
literals. The web billing surface repeats the same constants, types and pure
helpers across pages and still carries code for views that no longer exist.

This plan raises the quality of that code **without changing behavior**. Every
batch is a separate pull request that a reviewer can verify as
behavior-preserving. Anything that would change what a user, an operator, an
API client or an analytics consumer observes is out of scope and is listed
under "Out of scope" so it can be decided separately.

## Progress

- [x] 2026-12-29 12:29 CST: Audited the billing backend, the plan-grant side
      paths and the web billing surface, recorded the baseline
      (`tests/service/billing`: 1870 passed, 11 skipped, 1 failed on an
      unmodified checkout, see Surprises), and wrote this plan. The owner
      chose batch 1 (web cleanup) as the first batch.
- [x] 2026-12-29 12:36 CST: Batch 1 implemented and validated locally (web
      Jest: 4298 passed and the same 7 failures before and after;
      `type-check`: the same 4 baseline errors; ESLint: no new finding;
      translation usage check clean; architecture boundary check passed).
      18 files, 138 insertions, 808 deletions. Committed on
      `sunner/subscription-plan-refactor-f6b2db`.
- [ ] 2026-12-29 13:01 CST: Batch 1: PR #3593 is open; review and merge
      pending.
- [ ] 2026-12-29 12:29 CST: Batch 2: backend de-duplication (verbatim
      copies, dead code, plain imports in `referral_plan_rewards.py`). Not
      started; needs owner go-ahead and should wait for or stack on PR #3590.
- [ ] 2026-12-29 12:29 CST: Batch 3: name the implicit contracts (status
      sets, `checkout_type` values, metadata keys, provider names) as
      constants. Not started.
- [ ] 2026-12-29 12:29 CST: Batch 4: one home for cycle arithmetic and for
      product, wallet and ledger loaders; factories for manually created
      subscription rows and orders. Not started.
- [ ] 2026-12-29 12:29 CST: Batch 5: split `checkout.py` and
      `subscriptions.py` by responsibility and remove the three-layer alias
      pattern. Not started.
- [ ] 2026-12-29 12:29 CST: Batch 6: layering (writes to subscriptions from
      outside the billing module, the write in `read_models.py`,
      orchestration in `routes.py`). Not started.
- [ ] 2026-12-29 12:29 CST: Batch 7: web structure (pure CTA decision
      function, checkout state hooks). Not started.

## Surprises & Discoveries

- `tests/service/billing/test_renewal_uow_failure_paths.py::test_subscription_lifecycle_cancel_skips_processing_events`
  fails on an unmodified `main` checkout on Windows with a unique-constraint
  error on `bill_renewal_events (subscription_bid, event_type, scheduled_at)`.
  The seed helper creates three events with `now_utc() - 1 minute`; the
  likely cause is coarse clock resolution on Windows. Not verified on Linux.
  It is the comparison baseline, not something this plan fixes.
- On Windows, Jest finds no tests when the checkout lives under a
  dot-directory (a worktree under `.claude/`): the `<rootDir>`-prefixed
  `testMatch` globs do not match. Passing
  `--testMatch "**/*.{test,spec}.{js,jsx,ts,tsx}"` on the command line
  restores discovery without touching the config.
- `npm run type-check` reports four errors in
  `src/app/c/[[...id]]/components/navigation/NavHeader.test.tsx` on an
  unmodified checkout. They are unrelated to billing and are the type-check
  baseline.
- `registerBillingTranslationUsage` in `src/web/src/lib/billing.ts` lists
  several hundred keys only so that
  `scripts/check_translation_usage.py --fail-on-unused` treats them as used.
  The capability and renewal-event keys are referenced nowhere else once the
  dead label helpers are removed. Removing those i18n keys is copy work in
  every locale and is left out of batch 1.
- `BillingOverviewCards.tsx` reads `styles.topupCardFeatured`, which the
  stylesheet never defined, so the class is always `undefined`. Left as is.
- `resolveBillingPlanCreditsLabel` in `src/web/src/lib/billing.ts` has unit
  tests but no production caller. Left for an owner decision.

## Decision Log

- 2026-12-29: One pull request per batch, each behavior-preserving. Batch 1
  goes first because it does not overlap the open PR #3590
  (`feat/operator-package-timing`), which rewrites the same backend files the
  later batches touch.
- 2026-12-29: Shared web runtime constants and pure helpers live in
  `src/web/src/lib/billing.ts`, and shared types in
  `src/web/src/types/billing.ts`. `@/hooks/use-billing-data` is mocked with
  allowlist factories in several suites, so a constant exported from the hook
  module is `undefined` for any component rendered under those mocks;
  `@/lib/billing` is a leaf module that consumers mock with
  `...jest.requireActual`.
- 2026-12-29: Batch 1 does not merge near-duplicates whose rules differ: the
  subscription-active rule in `BillingCreditDetailsPanel`, the domestic and
  global checkout flows, and `BillingOrderSyncStatus` in the Stripe result
  page.
- 2026-12-29: Batch 1 changes no test assertion. Its only test edit removes
  `BILLING_WALLET_BUCKETS_SWR_KEY` from the `@/hooks/use-billing-data` mock in
  `BillingOverviewTab.test.tsx`, because that export moved to `@/lib/billing`.
  A helper that is unused in production but still unit-tested stays.
- 2026-12-29: The footnote markers are owned by `BillingOverviewFootnote.tsx`
  and imported by the two tables that anchor rows to it, so a marker cannot
  drift from its footnote.

## Outcomes & Retrospective

- Batch 1 (implemented, not merged): one definition each for the passive
  request config (was 8 copies), the billing SWR base keys, the translator
  type (4), the catalog type (2), the subscription-active rule (2), the
  first-available-provider rule (3), the interval-label shortener (2) and the
  footnote markers (3). Removed 9 unreferenced label helpers with 5 key
  tables, 13 unreferenced types and 23 unused style rules.

## Context and Orientation

- Backend: `src/api/flaskr/service/billing/` and its `AGENTS.md`; design in
  `docs/design-docs/billing-subscription-design.md`.
- Web: `src/web/src/components/billing/`, `src/web/src/app/admin/billing/`,
  `src/web/src/app/payment/stripe/billing-result/`,
  `src/web/src/lib/billing*.ts`, `src/web/src/hooks/use-billing-data.ts`,
  `src/web/src/types/billing.ts`.
- Related active plans that touch billing: `payment-attempt-lifecycle.md`,
  `remove-pingxx.md`, `custom-credit-validity.md`,
  `operator-user-account-cancellation.md`,
  `creator-brand-domain-payments.md`.

## Plan of Work

Work from the lowest-risk, most mechanical changes to the structural ones, so
that later batches move code that is already de-duplicated and named:

1. Web cleanup.
2. Backend de-duplication.
3. Named constants for implicit contracts, values and formats unchanged.
4. One home for cycle arithmetic and shared loaders; row and order factories.
   Add a regression test for trial expiry first, because trial expiry depends
   on an implicit branch in `cycle_transitions.resolve_order_effective_to`.
5. Split the god modules.
6. Layering.
7. Web structure. Add characterization tests for the plan CTA decision first.

Out of scope for every batch, because each changes observable behavior or
needs a product decision: merging the "active subscription" status sets,
unifying the two upgrade rules (`plan_tier` against bare `sort_order`),
unifying metadata timestamp formats, unifying notification side effects across
grant paths, merging the domestic and global checkout flows, merging the CLI
and operator grant flows, and the suspected defects found during the audit.
These are transferred to
[Billing subscription audit follow-ups](../tech-debt-tracker.md#billing-subscription-audit-follow-ups)
in the tech debt tracker, which stays their destination after this plan
closes.

## Concrete Steps

Batch 1, web cleanup:

1. `src/web/src/lib/billing.ts`: export `BILLING_PASSIVE_REQUEST_CONFIG`, the
   SWR base keys (`BILLING_OVERVIEW_SWR_KEY`,
   `BILLING_WALLET_BUCKETS_SWR_KEY`, `BILLING_CATALOG_SWR_KEY`,
   `BILLING_RECENT_LEDGER_SWR_KEY`), `isBillingSubscriptionActive`,
   `resolveFirstAvailableBillingProvider` and `shortenBillingIntervalLabel`.
2. `src/web/src/types/billing.ts`: export `BillingTranslator` and
   `BillingCatalog`.
3. Replace the local copies in the eight request-config sites, the four
   translator-type sites, the three provider-selection sites, the two catalog
   type sites, the two subscription-active sites and the two interval-label
   sites. The Stripe result page uses the shared keys and
   `BILLING_CENTER_HREF`.
4. Share the footnote markers between `BillingOverviewFootnote`,
   `BillingPlanComparisonTable` and `GlobalBillingPricing`.
5. Delete exports with no reference in production or tests: the capability,
   usage-type, metric, renewal-event and product-description label helpers in
   `lib/billing.ts` with their key tables, and the unreferenced types in
   `types/billing.ts` (repeat until no export becomes newly unreferenced).
6. Delete the `planShowcaseCard*` and `planFeature*` rules from
   `BillingOverviewCards.module.scss`; only `BillingOverviewCards.tsx` imports
   the module and it uses only the `topupCard*` classes.

## Validation and Acceptance

Batch 1 is accepted when, compared with the unmodified checkout:

- The full web Jest suite has the same pass and fail set, with no test
  assertion changed.
- `npm run type-check` reports only the four baseline errors.
- `npm run lint` is clean for the touched files.
- `python scripts/check_translation_usage.py --fail-on-unused` still reports
  no missing and no unused keys.
- The values of every moved constant are byte-identical, so the SWR cache keys
  and request options that the suites assert are unchanged.

Backend batches are accepted against the `tests/service/billing` baseline
above plus the repository checks named in the root `AGENTS.md`.

## Idempotence and Recovery

Every batch is code-only: no schema change, no data migration, no i18n value
change and no analytics contract change. Reverting the batch's commit restores
the previous state.

## Interfaces and Dependencies

- Batch 1 adds exports to `@/lib/billing` and `@/types/billing`, removes
  `BILLING_OVERVIEW_SWR_KEY` and `BILLING_WALLET_BUCKETS_SWR_KEY` from
  `@/hooks/use-billing-data` (now exported from `@/lib/billing`), and removes
  unreferenced exports. No API request, response, route, cache key, event
  name or event payload changes.
- Backend batches must respect PR #3590, which changes `checkout.py`,
  `subscriptions.py`, `renewal.py`, `manual_plan_grants.py`, `queries.py`,
  `preorders.py`, `referral_plan_rewards.py`,
  `reserved_renewal_activation.py` and `cli.py`.

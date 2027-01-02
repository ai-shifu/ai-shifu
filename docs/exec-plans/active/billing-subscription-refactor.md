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
- [x] 2026-12-29 13:12 CST: Batch 1 merged to `main` as PR #3593.
- [x] 2026-12-29 14:25 CST: Batch 2 (backend de-duplication) implemented on
      `sunner/billing-backend-dedup`, cut from `main`, and validated locally
      (`tests/service/billing` plus `tests/service/referral`: 1994 passed,
      11 skipped and the same 1 failure before and after; every billing
      module and every module that imports billing still imports in a fresh
      interpreter; Ruff and the architecture boundary, unit-of-work, UTC
      serialization, naive-UTC and Ruff policy checks pass). 13 files, 155
      insertions, 423 deletions. `check_repo_harness.py` and
      `check_translations.py` cannot pass on the Windows development
      machine (see Surprises) and were left to CI.
- [x] 2026-12-29 14:35 CST: Batch 2: PR #3594 opened against `main`. CI
      on commit `cd3994f46` passed `static-checks`, which runs
      `check_repo_harness.py` and `check_translations.py` on Linux, and
      `Run backend tests`.
- [x] 2026-12-29 15:53 CST: Batch 2 merged to `main` as PR #3594.
- [x] 2026-12-29 16:21 CST: Batch 3 (named contracts) implemented on
      `sunner/billing-named-contracts`, cut from `main` after batch 2 merged,
      and validated locally. The syntax-tree comparison matches for all 26
      changed Python files. `tests/service/billing`, `tests/service/referral`
      and `tests/service/shifu` give 3288 passed, 15 skipped and the same 5
      failures on `main` and on the branch.
      `tests/service/order`, `tests/service/user` and `tests/service/common`
      give 2428 passed, 9 skipped and 1 failure, the Ping++ retirement guard,
      which also fails on `main` on Windows because its allowlist uses
      forward-slash paths. The import probe, Ruff and the architecture
      boundary, unit-of-work, UTC serialization, naive-UTC and Ruff policy
      checks pass. `check_repo_harness.py` and `check_translations.py` were
      left to CI.
- [x] 2026-12-29 16:27 CST: Batch 3: PR #3597 opened against `main`.
- [x] 2026-12-29 18:02 CST: Batch 3: regression tests added to PR #3597
      for the status sets and the three changed branches no test ran.
      `tests/service/billing/test_named_status_set_contracts.py` holds 96
      cases and `test_admin_users.py` gains one assertion. They pass on
      `main` without the refactor and on the branch. Removing one status
      from a set, at its definition or at any single site that uses it,
      fails the test written for that site (35 mutations, all caught).
      `tests/service/billing`, `tests/service/referral` and
      `tests/service/shifu` now give 3384 passed, 15 skipped and the same 5
      failures.
- [x] 2026-12-29 18:14 CST: Batch 3 merged to `main` as PR #3597.
- [x] 2026-12-29 18:57 CST: Batch 4 (cycle arithmetic and data access)
      implemented on `sunner/billing-cycle-and-loaders`, cut from `main`
      after batch 3 merged, and validated locally.
      The syntax-tree comparison matches for all 27 changed Python files.
      `tests/service/billing`, `tests/service/referral`,
      `tests/service/shifu`, `tests/service/order`, `tests/service/user`
      and `tests/service/common` give 5812 passed, 24 skipped and 6 failed
      on `main`, and 5830 passed, 24 skipped and the same 6 failures on
      the branch; the 18 added cases are the new tests. The import probe
      (96 modules), Ruff and the architecture boundary, unit-of-work, UTC
      serialization, naive-UTC and Ruff policy checks pass.
      `check_repo_harness.py` was left to CI.
- [x] 2026-12-29 19:12 CST: Batch 4: PR #3598 opened against `main`.
- [x] 2026-12-30 07:27 CST: Batch 4: tests added to PR #3598 for the call sites
      the batch touched, after a change was made at each call site to see
      whether a test fails. 15 new cases and new assertions in four
      existing tests, in eleven test files; no production code changes.
      The six-directory run gives 5845 passed, 24 skipped and the same 6
      failures. Ruff check and format pass.
- [x] 2026-12-30 07:40 CST: Batch 4: review follow-up in PR #3598, tests only.
      Every catalog fixture is priced in CNY, so a builder that stored a
      fixed CNY passed the new currency assertions; the builder test and
      the CLI, operator and referral grant tests now use a plan priced in
      USD. The retry-by-order test adds a newer unsettled order that the
      event points to, so it fails when the order id given by the caller
      is ignored. Each of the two deliberate changes fails those tests.
- [x] 2026-12-30 10:05 CST: Batch 4: PR #3598 merged into `main`.
- [x] 2026-12-30 11:08 CST: Batch 5: `checkout.py` (3358 lines) is split into
      nine modules and `subscriptions.py` (2447 lines) into five; the 34
      alias assignments at the end of `checkout.py`, `subscriptions.py`,
      `provider_state.py` and `trials.py` are gone, with the private
      import aliases that pointed at them. 99 definitions move unchanged
      and 61 names lose a leading underscore. 30 test files follow the new
      homes of the names they import and patch. The six-directory run
      gives 5902 passed, 24 skipped and the same 6 failures as `main`.
      Ruff check and format pass.
- [x] 2026-12-30 11:35 CST: Batch 5: PR #3602 opened against `main`.
- [x] 2026-12-30 14:49 CST: Batch 5: follow-up in PR #3602, tests only.
      The Ping++ retirement guard lists `checkout_replacement.py` and
      `order_sync.py`, which now hold the Ping++ branches that
      `checkout.py` held. Every patch of a name that several of the new
      modules bind goes through a helper in
      `tests/service/billing/module_patches.py` that patches all of them,
      and `test_module_patch_targets.py` (10 cases) fails when a helper's
      module list goes stale. The six-directory run gives 5912 passed, 24
      skipped and the same 6 failures; no production code changes.
- [x] 2026-12-30 16:32 CST: Batch 5 merged to `main` as PR #3602.
- [x] 2026-12-30 17:19 CST: Batch 6 (layering) implemented on
      `sunner/billing-layering`, cut from `main` after batch 5 merged, and
      validated locally. 56 characterization cases were
      written first and passed on the unchanged code. Then: account
      cancellation and the operator credit summary read and stop
      subscriptions through `flaskr.service.billing.api`; the one write
      in `read_models.py` moved to `admin_ledger_adjustments.py`; the
      entitlement grant flow moved out of `routes.py` into
      `admin_entitlement_grants.py`. The six-directory run gives 5970
      passed, 24 skipped and the same 6 failures as `main`. The 327
      tests around the changed code emit the same 5329 SQL statements as
      on `main`. Ruff and the architecture boundary, unit-of-work, UTC
      serialization, naive-UTC and Ruff policy checks pass; the boundary
      baseline loses one entry.
- [x] 2026-12-30 17:45 CST: Batch 6 committed and opened as PR #3605.
- [x] 2026-12-30 18:43 CST: Batch 6 merged to `main` as PR #3605.
- [x] 2026-12-30 19:43 CST: Batch 7 (web structure) implemented on
      `sunner/billing-web-structure`, cut from `main` after batch 6 merged,
      and validated locally. 44 characterization cases for the plan
      button of the comparison table were written first and passed on the
      unchanged component. Then: the button decision of both pricing
      surfaces moved to pure functions in `lib/billing-plan-actions.ts`;
      the domestic checkout state machine moved from
      `BillingOverviewTab.tsx` to the hook `use-billing-checkout.ts` and
      the global one from `GlobalBillingPricing.tsx` to
      `use-global-billing-checkout.ts`; the checkout keys and the other
      pure checkout helpers moved to `lib/billing-checkout.ts`. 116 test
      cases are added. The billing suites give 33 suites and 395 tests
      passed, and the whole Jest run 325 suites and 4442 tests passed,
      with the same failing suites as `main`. The old and the new
      decision agree on 12,955,456 generated inputs. Type-check and lint
      report nothing new.
- [x] 2026-12-30 19:50 CST: Batch 7 committed and opened as PR #3606.
- [ ] 2026-12-30 19:50 CST: Batch 7: PR #3606 CI, review and merge pending.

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
- Ruff does not report a `from .module import name` whose name no longer
  exists in that module. Batch 2 moved `load_billing_product_by_bid` to
  `queries.py` and Ruff stayed clean while `renewal.py` still imported it
  from `subscriptions.py`. Importing every billing module, and every module
  that imports billing, as the first import of a fresh interpreter caught
  it; that probe also proves a moved import did not create a cycle. Run it
  after any batch that moves a name between modules.
- `flaskr.service.billing.auth_hooks` cannot be imported on its own
  (`RuntimeError: Plugin manager is not enabled`) on an unmodified checkout.
  It is the import-probe baseline.
- `tests/service/billing/test_manual_payment_review_regressions.py::test_paid_upgrade_reloads_state_before_spending_preorder_offset`
  fails intermittently on Windows with and without batch 2: 3 of 25 isolated
  runs on an unmodified `main` checkout against 1 of 25 with the batch. It
  passed in both full runs used for the batch 2 comparison. The cause is not
  investigated; a single failure of this test is not a regression signal.
- On Windows, `scripts/check_ruff_policies.py` and the Alembic-based
  migration tests need `PYTHONUTF8=1`; without it they fail while decoding
  files with the system code page.
- On Windows, `scripts/check_repo_harness.py` fails on an unmodified
  checkout (the `GEMINI.md` link check and permission errors in the Codex
  asset fixtures), and `scripts/check_translations.py` fails because a
  backslash path separator keeps one exempted key from matching. Both pass
  in the CI `static-checks` job on Linux, so local commits on Windows skip
  those two hooks and rely on CI for them.
- `trials.py` defined a private `_ACTIVE_SUBSCRIPTION_STATUSES` with four
  statuses, while `consts.ACTIVE_SUBSCRIPTION_STATUSES`, which `queries.py`
  aliases under the same private name, has five (it includes `draft`). One
  name stood for two rules. Batch 3 gives the four-status rule its own name,
  `LIVE_SUBSCRIPTION_STATUSES`, and does not merge the two.
- The `checkout_type` contract has readers outside the billing module:
  `service/shifu/admin_user_credits.py` and
  `service/shifu/admin_operations/user_credits.py` compare it with string
  literals, and `service/referral/reward_queue.py` reads the
  `renewal_cycle_*` metadata keys. Batch 3 points them at the billing
  constants.
- The tests did not protect all of the sets batch 3 names. With coverage on,
  201 of the 206 changed lines inside functions ran; the other five sit in
  the native-provider branch of the provider reference type, the Stripe
  lookup of an order by checkout session id, and the operator credit filter
  for subscription grants that are not trials. Changing each of the 16 new
  string constants and dropping each member of the four sets, one at a
  time, was noticed for 22 of 26 changes. Dropping `past_due`, `paused` or
  `cancel_scheduled` from `LIVE_SUBSCRIPTION_STATUSES`, or `pending` from
  `UNSETTLED_RENEWAL_ORDER_STATUSES`, left about 5,700 tests green. These
  gaps existed before batch 3.
- Two results of the first mutation run were wrong because six test runs
  shared the machine: they reported a fixture error, not a failed
  assertion. Run alone, one change was caught and the other (`paused`) was
  not. A mutation result counts only when a test assertion fails.
- No test stated when trial credits expire. The trial length comes from
  the trial offer, and `cycle_transitions.resolve_order_effective_to`
  applies it only through a branch on the order type and the
  `trial_bootstrap` metadata flag. Batch 4 first adds a test that compares
  the subscription period end, the bucket expiry and the ledger expiry
  with the paid time plus the offer's days; it fails when that branch is
  disabled.
- Two route test fixtures replaced `queries.datetime` with a frozen clock.
  No function in `queries.py` calls `datetime` at run time, on `main`
  either, so the patch never had an effect. Batch 4 moves the cycle
  functions out, the import becomes type-only, and `monkeypatch.setattr`
  then fails because the attribute is gone (146 fixture errors in four
  test files). The two dead patch lines are removed; the frozen `now_utc`
  patches stay.
- Calendar month and year arithmetic was tested only for a start on the
  16th. Clamping `add_months` to day 28 left the cycle tests green. Batch
  4 adds six cases for month ends, leap days and the year boundary.
- Every key the five row loaders filter on has a unique constraint
  (`bill_order_bid`, wallet `creator_bid`, `wallet_bucket_bid`, ledger
  `creator_bid` with `idempotency_key`), so at most one row matches and
  the `order_by(id.desc())` they keep cannot change the result. A test
  cannot tell "newest" from "oldest" there.
- The tests reached most rewritten call sites but asserted little about
  them. One change at a time was made at each of the 48 loader calls, the
  8 builder calls and the 6 wallet creation calls in `subscriptions.py`
  (112 changes: a lookup that returns nothing, a lookup that ignores the
  owning creator or the active-only filter, a wrong value for a builder
  argument, a wallet that is never created), and only the tests that
  execute the changed line were run. 75 changes failed a test, 36 did not
  and one line, the wallet lookup for a usage record without any charge
  in `settlement.py`, was never executed. Among the 36: no test synced
  an order as another creator, granted a plan that is not active,
  captured a reservation after its release, replayed a cycle expiry, or
  staged a grant notification by order for a real grant; the manual
  flows did not assert currency, paid time or billing anchor. Statement
  coverage of the changed lines was 184 of 192 and did not show any of
  this.
- Activation overwrites the product and the period start and end that a
  manual subscription is built with, so a wrong value passed to the
  builder for those fields cannot be seen afterwards. `billing_anchor_at`
  is the one builder-only field that survives activation.
- `tests/common` has three cases that fail on the Windows machine used
  here (one needs `time.tzset`, two fail in a subprocess they spawn).
  The six-directory run uses `tests/service/common`, which has none.
- A test patch reaches only the module it names. On `main` one
  `monkeypatch.setattr(checkout, "get_payment_provider", fake)` covered
  checkout creation, replacement of a pending order, order sync and
  refund, because all four lived in `checkout.py`. After the split four
  modules read that name, and a patch left on `checkout` would let the
  code under test reach the real provider factory. The baseline run
  recorded 2954 patches; 232 tests in 24 files patch one of the four
  modules of this batch.
- Three patches go through `function.__globals__`
  (`monkeypatch.setitem(create_billing_order_checkout.__globals__,
  "get_payment_provider", fake)`). A search for `setattr` or for the
  module name does not find them. Two of them name a `checkout.py`
  function and would after the split patch `checkout.py` only, without
  an error.
- Two route test files reach `checkout` and `subscriptions` through the
  names `billing_checkout_module` and `billing_subscriptions_module` that
  `billing_write_routes_test_helpers.py` re-exports. The rewrite did not
  follow that indirection and five tests failed on the first run.
- `subscriptions.now_utc` was patched at ten sites. The clock is now
  read in `paid_order_grants.py` and `subscription_activation.py`; three
  sites run both and patch both, the others patch the one their test
  reaches.
- Some patches were already dead on `main`: seven `get_payment_provider`
  sites, one `now_utc` site and the `subscriptions.datetime` site patch a
  name their test never reads. They are kept and point at the module the
  name now lives in.
- The architecture boundary baseline keys an entry by file and imported
  module. A function that imports `order.payment_providers` and moves to
  a new file is reported as a new violation plus a stale entry, though no
  dependency was added.
- A function that loses its underscore falls under Ruff D103. 49
  functions needed a docstring for that reason alone.
- Nine of the 34 alias assignments had no user or only renamed a
  `queries` function: `load_subscription_by_bid` and
  `load_latest_subscription_renewal_order` are now imported from
  `queries.py` by their users, and
  `load_subscription_renewal_order_by_cycle` and
  `void_reserved_preorder_grant` had no user at all.
- A green pull request did not mean the whole suite passes. The Ping++
  retirement guard reads the source files as text and keeps a list of the
  files allowed to mention Ping++, keyed by path. The split moved two
  Ping++ branches out of `checkout.py`, so the guard fails on Linux. It
  went unnoticed twice: on the Windows development machine the guard
  fails on `main` as well, because it compares paths with backslashes,
  and comparing the names of failing tests hid that it now failed for a
  second reason; and the pull request run selects tests with testmon,
  which follows executed code and does not see a test that only reads
  files. The run on `main` after a merge selects nothing and would have
  failed.
- The tests outside the six directories had not been run for this batch.
  Run on the branch and on `main`, both give 11150 passed, 96 skipped, 44
  failed and 11 errors with the same names; none of the failing files
  refers to a module of this batch.
- Each of the three layering leaks of batch 6 was narrower than its
  headline. Outside the billing package only two modules touch
  `bill_subscriptions`: `service/user/account_cancellation.py` (the same
  query twice and one write) and `service/shifu/admin_user_credits.py`
  (a page-sized copy of the primary subscription rule, whose comment
  says it mirrors `load_primary_active_subscription`). `read_models.py`
  holds one write, `adjust_admin_billing_ledger`. `routes.py` has one
  handler that runs a flow of several steps, the entitlement grant, and
  a second handler that repeats its validation.
- The write in account cancellation was not a copy of
  `cancel_billing_subscription`. That function refuses a manually
  granted subscription, so account cancellation scheduled such a
  subscription to end by writing the row and cancelling its renewal
  events itself. The rule existed only outside billing.
- The code that moved had almost no tests. One test covered what account
  cancellation does to a subscription, for the manual case only. No test
  ordered two subscriptions of one creator for the page-sized pick. The
  entitlement grant endpoint had tests for accepted requests only: none
  for a rejected field, for the rollback of a newly made account, for
  the cleared draft or for post-auth.
- The flag parser of the entitlement endpoints and of boolean query
  arguments reads the number `1` as true and rejects the number `0`: it
  turns a falsy value into an empty string before comparing. A
  characterization test pins this; it is listed in the tech debt
  tracker.
- The entitlement grant handler parsed the flags by iterating a `set`,
  so with two invalid flags the field named in the error depended on the
  hash seed of the process.
- `api.cancel_billing_subscription` and
  `api.cancel_subscription_renewal_events` had one caller outside
  billing, the code that moved.
- The architecture boundary check already defines the entrance of a
  service: modules named `api`, `dtos`, `models` and `consts`. The import
  of `billing.queries` by `admin_user_credits.py` was one of its
  baseline entries.
- `test_settle_usage_task_serializes_same_creator_concurrent_usage` in
  `test_billing_tasks.py` passes in the six-directory run and fails when
  the file runs alone, on `main` as well. It is not counted among the six
  failures and this batch does not touch it.
- The same "latest row that is not deleted" query was written inline 35
  times in 13 billing modules for five keys: wallet by creator (6), ledger
  entry by creator and idempotency key (11), bucket by bid (6), order by
  bid (8) and order by creator and bid (4). Three private functions that
  only wrapped one of these queries had 12 more callers.
- The comparison table had a "current subscription" state that no input
  reaches: the generated comparison of batch 7 hit it 0 times in
  12,955,456 inputs.
- In the same table the button was disabled exactly when no provider was
  resolved, in every one of those inputs.
- The domestic and the global checkout both go on after a `failed`
  result. The result event is sent, and the Stripe page or the QR code
  still opens when the response carries one. Listed in the tech debt
  tracker as a suspected defect.
- An order reports its `pending` status once. Switching the QR channel
  sends no second `pending` event unless the switch returns another
  order.
- An order without a QR code is not a terminal result: it sends the
  `confirmation_failed` status, and the confirmation dialog stays open.
- `scripts/check_translation_usage.py` counts a translation key as used
  only when the whole key is one literal. The first draft of the pure
  function built its keys from a shared prefix, which would have marked
  them unused.
- Jest finds no test in a worktree under `.claude/`: the `<rootDir>`
  globs of `testMatch` do not match a path with a dot directory. The
  runs of batch 7 pass `--testMatch "**/*.{test,spec}.{ts,tsx,js,jsx}"`,
  which also collects the Playwright specs under `e2e/` and one script
  test. Those 15 suites and 6 more unrelated ones fail on `main` in this
  environment as well.
- Dumping the rendered table for about 69,000 input combinations did not
  finish in ten minutes and was stopped. The comparison of batch 7 calls
  the old decision code and the new function directly instead.
- `npm run type-check` reports four errors in
  `src/app/c/[[...id]]/components/navigation/NavHeader.test.tsx` on
  `main` in this environment. Batch 7 does not touch that file.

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
- 2026-12-29: Batch 2 is based on `main`, not stacked on PR #3590. The owner
  decided that #3590 may not land, so the refactor must not depend on it. If
  #3590 does land later it merges `main` and resolves the overlap in
  `referral_plan_rewards.py`, `subscriptions.py`, `checkout.py` and
  `renewal.py` on its side.
- 2026-12-29: A helper that existed as identical copies keeps the definition
  in the lowest module both callers can already import, so no import cycle
  is added: `queries.py` for the product loader and the attention rule,
  `primitives.py` for JSON object parsing, `reserved_renewal_activation.py`
  for the two helpers it shared with `subscriptions.py`, `subscriptions.py`
  for provider metadata merging (`provider_state.py` imports
  `subscriptions.py`, not the reverse), `checkout.py` for the native payment
  status mapping (`webhooks.py` imports `checkout.py`) and `serializers.py`
  for the order payment mode.
- 2026-12-29: Batch 2 does not merge the two `_load_or_create_credit_wallet`
  functions in `subscriptions.py` and `wallets.py`: one strips the creator
  bid and the other does not, so merging would change behavior. It goes to
  batch 4 with the other loaders.
- 2026-12-29: `flaskr.service.billing.api.is_billing_enabled` has no caller
  but stays. It is part of the billing service facade, and batch 6
  (layering) decides whether callers outside the module go through it.
- 2026-12-29: The four unreferenced DTOs removed in batch 2 were registered
  with `register_schema_to_swagger`, so the generated OpenAPI document loses
  four component schemas that no endpoint referenced. No request or response
  shape changes.
- 2026-12-29: Batch 3 puts status sets, metadata keys and `checkout_type`
  values in `consts.py`, and payment provider names in `payment_policy.py`,
  which already owned `LEGACY_PINGXX_PROVIDER` and `MANUAL_PAYMENT_PROVIDERS`
  and imports nothing. Both are leaf modules, so no import cycle is possible.
- 2026-12-29: Batch 3 names a set only where every site states the same
  rule. Sets that are equal by coincidence stay separate: the order statuses
  `pending, failed, timeout` (reusable checkout order in `checkout.py`,
  needs-attention flag in `serializers.py`), the renewal event statuses
  `pending, failed` (claimable in `renewal.py`, cancelable in
  `renewal_event_transitions.py`) and `pending, processing, failed`
  (`cli.py`, `queries.py`), and the three-status set in
  `service/user/account_cancellation.py`.
- 2026-12-29: Batch 3 leaves these string literals alone because they are
  other contracts that happen to share a spelling: the boolean metadata flags
  `trial_bootstrap`, `referral_invitation_reward` and
  `admin_manual_plan_grant`; the `checkout_type` field of the checkout result
  payload; the credit origin labels `manual` and `paid` in `wallets.py`; the
  `manual` fallback of the order type and credit source label tables; and
  the operator grant type labels returned by `service/shifu`. Other metadata
  keys used by more than one module (`applied_cycle_*`, `grant_source`,
  `bucket_credit_state`) are not named in this batch.
- 2026-12-29: Batch 3 does not touch provider name literals outside the
  billing module (`service/common/payment_channels.py` and the learner order
  service). They belong to the shared payment layer, not to this plan.
- 2026-12-29: Tests keep their string literals in batch 3. A test that
  spells the persisted value checks the constant independently; importing
  the constant would make the assertion follow any accidental change.
- 2026-12-29: Batch 3 adds regression tests although it changes no
  behavior. The syntax-tree comparison proves the refactor itself, but it
  cannot stop a later edit of a shared set from changing five call sites at
  once, and a mutation check showed that the existing tests would not
  notice. The tests spell out, for every subscription and order status,
  what each call site must do, and do not import the sets they protect.
- 2026-12-29: Three sites change collection kind in batch 3, with the same
  members: `notifications.py` passed a set to `status.in_()` and now passes
  the `LIVE_SUBSCRIPTION_STATUSES` tuple, so the order of the SQL `IN` list
  for that one query is now fixed; `serializers.py` tested membership in a
  set and now in the tuple; inline two-status sets became the
  `ENDED_SUBSCRIPTION_STATUSES` and `NATIVE_PAYMENT_PROVIDERS` frozensets.
  No result changes.
- 2026-12-29: Batch 4 puts cycle arithmetic in a new leaf module,
  `cycles.py`, which imports only `consts.py` and the datetime helper.
  Every caller imports from `cycles.py`; `queries.py` does not re-export
  the moved names, so there is one import path. Test files change only
  that import path.
- 2026-12-29: The five new row loaders in `queries.py` compare the bid
  exactly as given and do not trim it, because the inline queries they
  replace did not. `load_plan_product_by_bid` trims and returns `None`
  for an empty bid, because all three functions it replaces did.
- 2026-12-29: Wallet creation keeps two names with two rules.
  `wallets.load_or_create_credit_wallet` uses the creator bid as given
  (the rule of the copy removed from `subscriptions.py`);
  `wallets._load_or_create_credit_wallet` trims the bid first and then
  calls it (the rule its seven callers already had). Making the two rules
  one would change which wallet row a padded bid finds.
- 2026-12-29: Batch 4 leaves these alone:
  `cycle_transitions.resolve_order_effective_to`, whose callback
  parameters are pinned by `test_billing_cycle_transitions.py` and change
  with the module split in batch 5;
  `subscriptions._calculate_billing_cycle_end`, which chooses a rule by
  payment provider and is policy, not arithmetic;
  the cycle wrappers in `manual_plan_grants.py` and
  `referral_plan_rewards.py`, which raise different error codes;
  `cli._load_active_plan_product`, which builds its query from optional
  arguments, and the two product loaders in `referral_plan_rewards.py`,
  which have no empty-bid guard;
  three product lookups by untrimmed bid (`entitlements.py`,
  `notifications.py` twice), where `load_billing_product_by_bid` would
  change the result for an empty or padded bid;
  wrappers that add a lock, an error or an idempotency key format, or that
  tests patch by name (`operation_credits._load_wallet`,
  `notifications._load_notification_product`, the grant ledger loaders in
  `reserved_renewal_activation.py`);
  and the same queries outside the billing module
  (`route/model_gateway.py`, `service/user/account_cancellation.py`,
  `service/shifu/admin_user_credits.py`), which belong to batch 6.
- 2026-12-29: The two builders in `manual_records.py` fix only the fields
  that all four call sites set to the same value. A constructor call was
  replaced only when its keyword order and its fixed fields matched the
  builder exactly, so the rows written are unchanged. Metadata, period
  dates, order type and currency stay with the caller.
- 2026-12-29: Batch 4 adds unit tests for the shared loaders, wallet
  creation and the two builders although it changes no behavior, for the
  reason given for batch 3: one definition now serves many call sites, and
  the tests that existed reach it only through those call sites.

- 2026-12-30: The call-site tests go into PR #3598 rather than a separate
  one, at the user's request: batches 5 and 6 move exactly these call
  sites, and the tests describe behavior this batch claims to keep. They
  state what the product does today and change no production code.
- 2026-12-30: 14 of the 120 call-site and cycle changes still pass every
  test and are left that way, because none of them can change a result:
  a generated order or subscription id replaced by a constant (5), the
  subscription product at the builder, which activation overwrites (4),
  a wallet that already exists whenever the three call sites in
  `subscriptions.py` run (3), the bucket lookup by id that falls back to
  the creator's primary subscription bucket (1), and the trial order
  lookup whose order id is derived from the creator id (1).

- 2026-12-30: Batch 5 reads "three-layer alias" as this pattern: a
  module defines `_f`, assigns `f = _f` at its end, and the user writes
  `from .m import f as _f`. Four modules had 34 such assignments. The
  definition now carries the public name and the user imports and calls
  it by that name. The other imports of the form `import x as _x` in the
  billing package (about 200) alias a name that is already public at its
  definition. They are left for a change of their own, because removing
  them touches every billing module and no module boundary depends on it.
- 2026-12-30: A name another module uses is public; a name used only in
  its own module keeps its underscore. A private function that the split
  leaves on the far side of a module boundary from its caller therefore
  loses the underscore, and nothing else is renamed.
- 2026-12-30: `checkout.py` is divided by what a function does to an
  order: `order_expiry.py` (when a pending order expires),
  `checkout_pricing.py` (payable amount, provider price and campaign
  discount), `provider_checkout.py` (the request sent to the provider and
  the response returned to the client), `checkout_replacement.py` (what
  happens to an existing pending order), `provider_snapshots.py` (raw
  provider payloads), `order_sync.py` (order status from the provider),
  `refunds.py`, and `provider_event_lookups.py` (the order or subscription
  a webhook event refers to). `checkout.py` keeps the three
  `create_billing_*_checkout` entry points and what only they use.
- 2026-12-30: `subscriptions.py` is divided into
  `subscription_activation.py` (a paid order moves the subscription
  cycle), `paid_order_grants.py` (credits for a paid order),
  `credit_grant_windows.py` (the validity window of a bucket) and
  `subscription_repairs.py` (the two repair commands). `subscriptions.py`
  keeps cancel, resume, the renewal order and the renewal events.
- 2026-12-30: The three loaders that find the row behind a webhook event
  go to their own module, not to `provider_state.py`. Only `webhooks.py`
  calls them, and they would bring a cross-service import of
  `order.raw_snapshots` into a module that has none.
- 2026-12-30: `checkout.py` still has 1268 lines. The three checkout
  entry points and their preparation steps share private helpers and a
  lock, and separating the domestic flow from the global one is the
  merge of the two flows that this plan lists as out of scope.
- 2026-12-30: Tests replace the payment provider through one helper,
  `tests/service/billing/module_patches.patch_order_payment_provider`,
  which patches `get_payment_provider` in the four modules that read it.
  That keeps what each test said on `main`: every order flow gets this
  provider. Patching only the module a test reaches today would make the
  test depend on the call path.
- 2026-12-30: The same rule now holds for every patched name, replacing
  the first version of this batch, which sent the other names to the
  module in which the test read them on `main`. That left 46 of 318
  pairs of test and name narrower than on `main`: correct today, but a
  call that later moves to a sibling module would run unpatched without
  an error, and for the payment provider that means the real provider
  factory. `sync_billing_order`, `now_utc`, `datetime` and
  `persist_credit_wallet_snapshot` each get a helper that patches every
  module of the group that binds the name. A module binds a name if it
  has it as an attribute, so an import kept only for annotations does
  not count. `test_module_patch_targets.py` derives that set from the
  modules and compares it with each helper's list.
- 2026-12-30: The Ping++ guard is not changed to compare POSIX paths on
  Windows. That would have exposed the stale list, but it is a fix to
  the guard on `main`, not part of the split.
- 2026-12-30: The architecture boundary baseline is regenerated for
  batch 5. Three `checkout.py` entries leave and seven entries for the
  new files enter; the imported modules are the same three
  (`order.payment_providers`, `order.raw_snapshots`, `user.repository`).
- 2026-12-30: Batch 5 does not change the callback parameters of
  `cycle_transitions.resolve_order_effective_to`, although the batch 4
  entry above expected it to. Its one caller moved to
  `credit_grant_windows.py` with the function body unchanged. Replacing
  the five callbacks by imports changes a signature that
  `test_billing_cycle_transitions.py` pins, which is more than moving and
  renaming; it is left as a follow-up.
- 2026-12-30: Batch 5 adds no test of billing behavior. It moves and
  renames definitions without changing a statement, and the syntax tree
  comparison below shows that for every definition; the existing tests
  already describe the behavior, once they patch the modules that now
  read the patched names. The 10 cases of
  `test_module_patch_targets.py` test the patch helpers, not the
  product.
- 2026-12-30: Batch 6 reads "the billing entrance" as
  `flaskr.service.billing.api`, the module the boundary check accepts
  for an import from another service.
- 2026-12-30: "Subscriptions outside billing" means the
  `bill_subscriptions` table. Account cancellation also queries billing
  orders, products and the wallet and writes ledger entries and buckets
  when it forfeits credits. Twelve more modules outside billing import
  billing models for their own queries, and one of them,
  `shifu/admin_operations/config_rates.py`, writes usage rates. Moving
  those is not part of this batch: the credit forfeiture is a flow of
  its own that needs its own characterization tests. The comparison of
  `billing_provider` with the literal `"manual"` in the cancellation
  preview also stays, because `MANUAL_PROVIDER` lives in
  `payment_policy.py`, which is not an entrance module.
- 2026-12-30: The rule for a manually granted subscription moves into
  billing unchanged, as `subscriptions.cancel_creator_subscription_renewals`.
  It is not merged into `cancel_billing_subscription`, which a creator
  calls and which must keep refusing a manual subscription.
- 2026-12-30: The three statuses of a subscription that still renews get
  the name `RENEWING_SUBSCRIPTION_STATUSES`. Account cancellation held
  them as a private set.
- 2026-12-30: `api.cancel_billing_subscription` and
  `api.cancel_subscription_renewal_events` leave the entrance with their
  last outside caller. `api.is_billing_enabled` stays without a caller:
  the one module that could use it, `route/config.py`, is a root route
  module, imports one more name from `primitives`, and has nothing to
  do with subscriptions.
- 2026-12-30: The page-sized pick moves to `queries.py` next to
  `load_primary_active_subscription`, and both build their join, their
  conditions and their plan ranking from three private helpers, so the
  copy can no longer drift. The SQL text of both queries is unchanged.
- 2026-12-30: The moved write and the moved flow each get a module named
  like the existing `admin_ops_state.py` and `admin_provider_prices.py`
  (`admin_ledger_adjustments.py`, `admin_entitlement_grants.py`) instead
  of growing `wallets.py` (3214 lines) or `entitlements.py`.
- 2026-12-30: Both entitlement grant handlers move, not only the one
  with several steps, so the list of flags and its parsing exist once.
  The service function parses the flags in declared order: with two
  invalid flags the error names the first, which is one of the outcomes
  the handler could produce before.
- 2026-12-30: The flag parser becomes `primitives.parse_bool_param`,
  because both the routes (query arguments) and the service function
  need it and a service module must not import `routes.py`.
- 2026-12-30: `routes.py` keeps what belongs to a request: the access
  checks, reading arguments and the body, resolving the creator an
  operator names for the other admin endpoints, the unit of work around
  the one service call of each of the five provider price handlers, and
  for those and the four campaign discount handlers the translation of
  a provider error into the response. None of those runs a flow of
  several steps.
- 2026-12-30: `serializers.py` runs queries while it serializes. The
  audit listed that next to the three items of batch 6, but it is not
  one of them, and removing it changes when queries run on every read
  path. It stays.
- 2026-12-30: Batch 6 writes its tests before the change and keeps them
  unchanged across it, apart from the module a test patches or imports
  from. A test that replaces a helper of the grant flow names the module
  that reads it in one constant.
- 2026-12-30: Batch 7 moves the plan button decision of both pricing
  surfaces into one module, `lib/billing-plan-actions.ts`, as two
  functions. They are not merged: the domestic one preorders and
  upgrades through several providers, the global one only upgrades
  through Stripe, and merging them is a product decision.
- 2026-12-30: `resolveBillingPlanAction` returns the label key, the
  tone, the tooltip key and `checkout`, which is null for a plan that
  cannot be bought now. The component had four more variables for the
  same facts (provider, action, disabled, checkout key); the generated
  comparison shows they never disagreed. The unreachable "current
  subscription" state is not carried over.
- 2026-12-30: The clock is the third argument of
  `resolveBillingPlanAction` and defaults to `new Date()`. The component
  does not pass it.
- 2026-12-30: The translation keys stay whole literals in the pure
  functions, so the translation usage check keeps seeing them.
- 2026-12-30: The checkout hooks take the statements of the handlers
  unchanged. `use-billing-checkout.ts` differs from lines 199 to 281 and
  335 to 691 of the old `BillingOverviewTab.tsx` in two places: the
  loading key and the description key come from
  `lib/billing-checkout.ts`. The domestic handlers stay plain functions
  that are rebuilt on every render, as they were; the global one keeps
  its `useCallback` and its three dependencies. Deduplication, the order
  of the state updates and the events are untouched.
- 2026-12-30: `refreshBillingData` stays in `BillingOverviewTab.tsx`
  and is passed to the hook, because it mutates the overview that the
  tab loads. The dialog texts stay in the tab too: they are
  presentation.
- 2026-12-30: The two checkout flows keep their own hooks. Their
  analytics, deduplication and cache refresh differ (see the tech debt
  tracker).
- 2026-12-30: The key that marks the button of a running checkout was
  built from a template string in three files and matched by string
  equality. `buildBillingPlanCheckoutKey`, `buildBillingTopupCheckoutKey`
  and `buildGlobalBillingCheckoutKey` in `lib/billing-checkout.ts` are
  now the only places that build it. The formats are unchanged.
- 2026-12-30: The action of the free column stays in the comparison
  table. `BillingOverviewTab.tsx` never renders that column.
- 2026-12-30: The characterization tests of batch 7 drive the comparison
  table, because that is the level that exists before and after the
  change. The tests next to the pure functions cover what a rendered
  table cannot state exactly: the clock and the checkout key. The two
  hooks get their own tests for the branches the page tests never
  reached; they describe code that moved unchanged.
- 2027-01-02: The unpublished `POST /api/admin/billing/entitlements/<creator_bid>`
  and its `grant_admin_entitlements_to_creator` are removed. Only
  `POST /api/admin/billing/entitlements/grants` is listed in
  `capabilities.py` and called by the Web console.

## Outcomes & Retrospective

- Batch 1 (merged): one definition each for the passive
  request config (was 8 copies), the billing SWR base keys, the translator
  type (4), the catalog type (2), the subscription-active rule (2), the
  first-available-provider rule (3), the interval-label shortener (2) and the
  footnote markers (3). Removed 9 unreferenced label helpers with 5 key
  tables, 13 unreferenced types and 23 unused style rules. Merged as
  PR #3593.
- Batch 2 (merged as PR #3594): one definition each for eight helpers
  and one lookup table that existed as identical copies in two or three
  billing modules, and no identical top-level function is left across
  files in the billing module.
  Removed one unused subscription loader, two unused lookup tables, four
  unreferenced DTOs, four unused trailing aliases and a duplicated return
  branch. `referral_plan_rewards.py` imports at module level and lost two
  module accessors, two Protocols and six pass-through wrappers.
- Batch 3: 207 replacements in 24 files refer to
  one of 20 new names: three status sets (11 sites), three metadata keys, nine
  `checkout_type` values, four payment provider names and the native
  provider set. Six private module constants that repeated a shared rule
  are gone, among them the four-status `_ACTIVE_SUBSCRIPTION_STATUSES` in
  `trials.py` that contradicted the five-status constant of the same name.
  No stored value, metadata key, SQL filter or response field changes.
  The PR also adds 97 regression test cases for the sites that use the
  status sets and for three changed branches no test ran. Merged as
  PR #3597.
- Batch 4 (merged as PR #3598): cycle arithmetic lives in
  `cycles.py` (nine functions moved unchanged out of `queries.py`).
  Six loaders in `queries.py` replace 35 inline queries in 13 modules and
  six private loader functions with 16 callers. One wallet creation
  routine replaces two. Two builders in `manual_records.py` replace eight
  hand-written constructor calls in the four flows that issue a plan
  without payment (trial, CLI grant, operator grant, referral reward).
  Production code under `flaskr/service/billing` shrinks by about 160
  lines net, the two new modules included. No query, written row, route or
  response changes. 33 test cases are added: trial expiry (1), the shared
  loaders, wallet creation and the builders (11), calendar month-end
  arithmetic (6), and 15 for the rewritten call sites and the cycle
  branches no test ran (order sync by another creator, a plan that is not
  active, capture after release, cycle expiry replay, grant notification
  by order, a repeated manual grant, usage without any charge, retry by
  order id, yearly renewal after a boundary, an unusable billing
  interval, a day end without offset). Four existing tests of the manual
  flows now also assert currency, paid time, billing anchor and metadata.
- Batch 5 (merged as PR #3602): `checkout.py` has 1268 lines,
  down from 3358, and `subscriptions.py` has 570, down from 2447. Twelve
  new modules hold between 98 and 932 lines each and import one another
  in one direction. A function is defined under the name its
  callers use: 34 alias assignments and the private import aliases that
  pointed at them are gone from four modules. No statement inside a
  function changes, so no query, written row, route or response changes.
  Left for later: the private import aliases of names that were already
  public, and the size of `checkout.py` (see the Decision Log). The
  plan never covered `credit_notifications.py` (4885 lines),
  `wallets.py` (3214) and `cli.py` (2719), which are now the three
  largest billing modules.
- Batch 6 (merged): no module outside billing refers to the
  `BillingSubscription` model; `read_models.py` only reads; the two entitlement
  grant handlers in `routes.py` check access and call one function.
  `routes.py` has 1037 lines, down from 1109. The copy of the primary
  subscription rule is gone, and one boundary baseline entry with it.
  No query, written row, route or response changes. 58 test cases are
  added. Left for later: the other billing tables that account
  cancellation and twelve more modules reach directly, the queries in
  `serializers.py`, and `api.is_billing_enabled`, which has no caller.
- Batch 7 (PR #3606, not merged): what a plan button says and does is decided
  by two pure functions that need no React and no translator, and the two
  checkout flows are hooks that a test can drive without rendering a
  page. `BillingOverviewTab.tsx` has 406 lines, down from 952;
  `BillingPlanComparisonTable.tsx` 508, down from 727;
  `GlobalBillingPricing.tsx` 776, down from 1014. No markup,
  event or request changes. 116 test cases are added. Left for
  later: the two checkout flows and the two decision functions are still
  separate (a product decision), and both flows go on after a `failed`
  result.

## Context and Orientation

- Backend: `src/api/flaskr/service/billing/` and its `AGENTS.md`; design in
  `docs/design-docs/billing-subscription-design.md`.
- Web: `src/web/src/components/billing/`, `src/web/src/app/admin/billing/`,
  `src/web/src/app/payment/stripe/billing-result/`,
  `src/web/src/lib/billing*.ts`, `src/web/src/hooks/use-billing-data.ts`,
  `src/web/src/hooks/use-billing-checkout.ts`,
  `src/web/src/hooks/use-global-billing-checkout.ts`,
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

Batch 2, backend de-duplication:

1. Keep one definition and point every caller at it for:
   `merge_provider_metadata` (`subscriptions.py`),
   `subscription_has_attention` (`queries.py`),
   `resolve_billing_order_payment_mode` (`serializers.py`),
   `load_billing_product_by_bid` (`queries.py`),
   `build_bucket_metadata_from_order` and `is_referral_invitation_renewal`
   (`reserved_renewal_activation.py`), the native payment state to order
   status mapping with its lookup table (`checkout.py`) and
   `parse_json_object` (`primitives.py`).
2. Delete code with no reference in production, tests or scripts:
   `checkout._load_owned_subscription`, `queries._SUBSCRIPTION_STATUS_SORT`,
   `queries._DOMAIN_BINDING_STATUS_CODES_BY_LABEL`, the DTOs
   `BillingOrderDetailDTO`, `BillingOrdersPageDTO`,
   `BillingDailyUsageMetricsPageDTO` and `BillingDailyLedgerSummaryPageDTO`,
   and four trailing aliases nothing imports.
3. `referral_plan_rewards.py`: import `consts`, `models`, `queries` and
   `subscriptions` at module level, remove the module accessors, their
   Protocols and the pass-through wrappers, and collapse the two return
   branches of `_resolve_order_shape` that returned the same tuple.
4. Before moving a function, check that no test patches a module attribute
   the function reads (`monkeypatch.setattr(module, "name")`, including
   calls split across lines), because the patch stops applying once the
   function reads the name from another module.

Batch 3, named contracts:

1. Add to `consts.py`: `LIVE_SUBSCRIPTION_STATUSES`,
   `ENDED_SUBSCRIPTION_STATUSES`, `UNSETTLED_RENEWAL_ORDER_STATUSES`, the
   three `BILLING_METADATA_*_KEY` names and the nine
   `BILLING_CHECKOUT_TYPE_*` values. Add to `payment_policy.py`:
   `STRIPE_PROVIDER`, `ALIPAY_PROVIDER`, `WECHATPAY_PROVIDER`,
   `MANUAL_PROVIDER` and `NATIVE_PAYMENT_PROVIDERS`.
2. Replace each literal with its name. Locate every replacement through the
   syntax tree, so that comments, docstrings, f-strings and annotations stay
   untouched. Replace an unambiguous value (`"stripe"`, `"checkout_type"`,
   `"renewal_cycle_start_at"`) everywhere in the billing module, and an
   ambiguous one (`"manual"`, `"subscription"`, `"topup"`,
   `"trial_bootstrap"`) only at sites listed by file and line after reading
   each one.
3. Delete the private module constants that restate a shared name
   (`_MANUAL_PROVIDER_NAME` twice, `_CHECKOUT_TYPE`,
   `_COUNTED_SUBSCRIPTION_STATUSES`,
   `_RUNTIME_EXPIRABLE_SUBSCRIPTION_STATUSES` and the `trials.py`
   `_ACTIVE_SUBSCRIPTION_STATUSES`). Keep `preorders.PREORDER_CHECKOUT_TYPE`
   and `provider_price_mappings.PROVIDER_STRIPE` as names bound to the new
   constants, because other modules and tests import them.
4. Let Ruff sort the imports and drop the ones that became unused, then
   format.
5. Measure how well the tests protect the new names: run the related tests
   with coverage and list the changed lines no test executes, then change
   each new string constant and drop each member of each new set, one at a
   time, and rerun the tests. Add a test for every site where a change
   goes unnoticed, and repeat the change at that site to see the test fail.

Batch 4, cycle arithmetic and data access:

1. Add `test_trial_credits_expire_at_the_end_of_the_trial_period` to
   `test_billing_trial_credits.py` before touching any code, and see it
   fail when the trial branch of `resolve_order_effective_to` is disabled.
2. Create `cycles.py` and move into it, unchanged, the nine cycle functions
   and the self-managed time zone from `queries.py`:
   `calculate_billing_cycle_end`,
   `calculate_self_managed_billing_cycle_end`,
   `calculate_self_managed_billing_cycle_end_after_boundary`,
   `to_self_managed_cycle_local_time`,
   `self_managed_local_day_end_to_utc_naive`, `end_of_day`, `add_months`,
   `add_years` and `add_self_managed_years`. Point the eight production
   modules and six test files that import them at `cycles.py`.
3. Add to `queries.py`: `load_billing_order_by_bid`,
   `load_creator_billing_order`, `load_credit_wallet`,
   `load_credit_bucket_by_bid`, `load_ledger_entry_by_idempotency_key` and
   `load_plan_product_by_bid` (with `active_only`). Replace an inline query
   only when its syntax tree is exactly the loader's query: the same
   filters in the same order, `order_by(id.desc())` and `first()`.
4. Delete the private functions that only wrapped one of these queries
   (`checkout._load_billing_order_by_bid`,
   `operation_credits._load_ledger_by_idempotency`,
   `settlement._load_credit_wallet`) and the three plan product loaders in
   `cli.py` and `manual_plan_grants.py`, and rename their calls.
5. Keep one wallet creation routine in `wallets.py` and delete the copy in
   `subscriptions.py`.
6. Create `manual_records.py` with `build_manual_subscription` and
   `build_manual_paid_order`, and use them in `cli.py`,
   `manual_plan_grants.py`, `referral_plan_rewards.py` and `trials.py`.
7. Search the tests for patches of a module attribute that a moved or
   merged function used to read, and for model classes patched in a module
   whose query moved. Add `test_shared_loaders_and_manual_records.py`.

Batch 5, module split and aliases:

1. Record the baseline on `main` in a second worktree: the six-directory
   test run with per-test coverage of `flaskr/service/billing`, and a
   pytest plugin that logs every `monkeypatch.setattr` and `mock.patch`
   with the test, the module, the attribute and the test line.
2. Write one manifest per module that says where each top-level
   definition goes and which names change. A script moves the source
   text of each definition as it is, applies the renames, derives the
   imports of every module from the names it uses, leaves the rest of the
   source file untouched, rewrites the imports of the other billing
   modules, refuses an import cycle and records every move and rename in
   a ledger.
3. Rename in place in `provider_state.py` and `trials.py`, where nothing
   moves.
4. Add a one-line docstring to each function that became public, and let
   Ruff move annotation-only imports under `TYPE_CHECKING`, sort and
   format.
5. Compare with `main` (see Validation).
6. Rewrite the tests from the ledger and the baseline: imports and
   attribute access follow the new home of a name; a patch goes to every
   new module of the group that binds the name, through a helper in
   `tests/service/billing/module_patches.py` when there is more than one.
7. Run the tests with the same plugin and coverage and check that no
   test reads a patched name in a module where it is not patched.
8. Regenerate the architecture boundary baseline and update the file
   lists in the design documents and the active plans that named
   `checkout.py` or `subscriptions.py` for a function that moved.

Batch 6, layering:

1. Write the characterization tests against the unchanged code and run
   them: `tests/service/user/test_account_cancellation_subscriptions.py`
   (16), `tests/service/billing/test_primary_subscription_end_map.py`
   (22) and `tests/service/billing/test_admin_entitlement_grant_routes.py`
   (18).
2. Record, with a pytest plugin, the SQL statements each test of 13 test
   files around the changed code emits.
3. Subscriptions: add `RENEWING_SUBSCRIPTION_STATUSES` to `consts.py`,
   `load_renewing_subscriptions` and
   `load_primary_active_subscription_end_map` to `queries.py`, and
   `cancel_creator_subscription_renewals` to `subscriptions.py`; export
   them and `load_primary_active_subscription` from `api.py`; call them
   from `account_cancellation.py` and `admin_user_credits.py` and delete
   the inline queries, the private status set and the copied function.
4. Move `adjust_admin_billing_ledger` from `read_models.py` to the new
   `admin_ledger_adjustments.py`.
5. Move the bodies of the two entitlement grant handlers to the new
   `admin_entitlement_grants.py` and the flag parser to `primitives.py`.
6. Point the tests at the new homes: imports, the constant that names
   the module of the grant flow, and the fixtures that replace
   `clear_admin_creator_customization_draft`, which now go through
   `module_patches.patch_admin_draft_clear`.
7. Record the SQL again and compare; run the checks under Validation.
8. Regenerate the architecture boundary baseline.

Batch 7, web structure:

1. Write `BillingPlanComparisonTable.test.tsx` (44 cases) against the
   unchanged component and run it.
2. Generate, from the unchanged component, a module that holds its
   decision code as one function, to compare decisions later.
3. Record, for 12 subscription states of the global pricing page in both
   cycles, the markup of the action cells and what a click on each
   enabled button calls and tracks.
4. Add `lib/billing-checkout.ts` (the checkout target type, the three
   checkout key builders, the QR provider helpers and the description
   keys) and `lib/billing-plan-actions.ts` (`resolveBillingPlanAction`
   and `resolveGlobalBillingPlanAction`).
5. Call `resolveBillingPlanAction` from `BillingPlanComparisonTable.tsx`
   and `resolveGlobalBillingPlanAction` from the `PlanColumn` of
   `GlobalBillingPricing.tsx`; delete the helpers and the branches they
   replace.
6. Move the checkout state, the three report functions, the QR polling
   and the two handlers of `BillingOverviewTab.tsx` to
   `hooks/use-billing-checkout.ts`, and the checkout handler of
   `GlobalBillingPricing.tsx` to `hooks/use-global-billing-checkout.ts`.
7. Build the top-up key in `BillingOverviewShowcase.tsx` with
   `buildBillingTopupCheckoutKey`.
8. Add `lib/billing-plan-actions.test.ts`, `lib/billing-checkout.test.ts`,
   `hooks/use-billing-checkout.test.tsx` and
   `hooks/use-global-billing-checkout.test.tsx`.
9. Compare the generated old decision with the new function, record the
   global page again and compare, and run the checks under Validation.
10. Put deliberate defects into the moved and the new code one at a time,
    and add a case for each one no test notices.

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

Batch 2 is accepted when, compared with an unmodified `main` checkout:

- `cd src/api && pytest tests/service/billing tests/service/referral -q`
  has the same pass and fail set, with no test changed.
- Every module under `flaskr/service/billing/` and every module that
  imports billing imports as the first import of a fresh interpreter, except
  the `auth_hooks` baseline above.
- `ruff check` and `ruff format --check` are clean for
  `flaskr/service/billing`, and the architecture boundary, unit-of-work,
  UTC serialization, naive-UTC and Ruff policy checks pass.

Batch 3 is accepted when:

- For every changed Python file, the syntax tree on `main` equals the syntax
  tree of the change once import statements are dropped, each new constant
  and each deleted private constant is replaced by its value, and every
  literal collection of status names or provider strings is reduced to its
  member set. This proves each name stands for exactly the literal it
  replaced. Changing one constant's value on purpose must make the
  comparison fail (it failed for 10 files when `STRIPE_PROVIDER` was set to
  another string).
- `cd src/api && pytest tests/service/billing tests/service/referral
  tests/service/shifu -q` has the same pass and fail set as `main` for
  every test that exists on `main`.
- The tests added in this batch pass on `main` without the refactor, which
  shows they describe the behavior before the change, and each one fails
  when the status set at its site loses a member.
- The import probe and the repository checks listed for batch 2 pass.

Batch 4 is accepted when:

- For every changed Python file, the syntax tree on `main` equals the syntax
  tree of the change once import statements are dropped and every call of a
  shared loader, a builder or a removed wrapper is expanded into the query
  or constructor it stands for. Separately, each function in `cycles.py`
  equals its `queries.py` definition on `main`, each loader and builder
  equals the expression its calls expand to, each removed wrapper was
  exactly its loader, and the removed wallet creation copies equal the
  kept routine, with and without the trim. The only differences allowed
  are the added tests and the two dead patch lines. Ten deliberate
  changes (a builder field, a loader's ordering, swapped arguments at a
  call site, a dropped `active_only`, the wrong loader at a call site, a
  changed cycle function, a dropped trim) each made the comparison fail.
- The six-directory test run above has the same fail set as `main`, and
  every test that exists on `main` still passes.
- Each added test fails when the code it describes is changed: 20 of 21
  single changes to the loaders, wallet creation, the builders and the
  cycle functions failed a test. The one that did not, returning the
  oldest row instead of the newest, cannot change a result (see
  Surprises).
- A change at a rewritten call site fails a test: of 112 single changes
  at the loader, builder and wallet creation calls and 8 to the cycle
  functions, 106 fail a test, and every test that fails passes on the
  unchanged code. The 14 that do not are listed in the Decision Log with
  the reason each cannot change a result.
- The import probe and the repository checks listed for batch 2 pass.

Batch 5:

- For each of the 29 production files that differ from `main`, every
  top-level definition is found at the place the ledger gives and its
  syntax tree equals the one on `main` after the recorded renames: 494
  definitions, of which 99 moved to another module and 61 were renamed.
  The only difference allowed inside a definition is a docstring added to
  a function that had none (49). Every reference to a module-level name
  (5595) resolves to the same definition as on `main`, no module gains a
  definition, and the statements outside imports and definitions are the
  same. The 34 alias assignments are the only statements removed. Four
  deliberate changes (an import taken from another module, twice; a
  changed literal; an added definition) each made the comparison fail.
- The six-directory run gives 5912 passed, 24 skipped and 6 failed, the
  same six failures as `main` at `ef73ddd74`, which gives 5902 passed; the 10
  added cases are `test_module_patch_targets.py`. The failure output of
  each of the six is the same as on `main` except the Ping++ guard,
  which is checked separately below.
- The rest of `tests` gives 11150 passed, 96 skipped, 44 failed and 11
  errors on the branch and on `main`, with the same names.
- With POSIX paths, as on Linux, the Ping++ guard finds no file outside
  its list, and removing either new entry makes it report that file.
- No test reads a patched name where it is not patched. On `main` 232
  tests patch a name on one of the four modules, 318 pairs of test and
  name. Run again with per-test coverage, those tests read a patched name
  in 294 pairs of name and module, and each of them is patched by that
  test in that module. In 53 pairs the test never reads the name it
  patches, as on `main`. Removing the patches of one name in one module
  from the record, for three names in turn, made the check report an
  unpatched read each time.
- No patch is narrower than on `main`: for each of the 318 pairs, the
  test patches the name in every module of the group that binds it.
  The first version of this batch left 46 of them narrower. Seven
  deliberate changes to `module_patches.py` (a module dropped from each
  of the five lists, a helper that patches another name, a helper that
  patches only the first module) each fail `test_module_patch_targets.py`.
- Every name imported from a billing module exists: 3483 names in
  `flaskr`, `tests`, `scripts` and `migrations`, 132 of them imported
  inside a function, where a wrong name fails only when the function
  runs.
- Each of the 75 billing modules imports in a fresh interpreter, except
  `auth_hooks`, which fails the same way on `main`.
- `ruff check` and `ruff format --check` pass for `flaskr` and `tests`.
  `check_architecture_boundaries.py --fail-on-stale-baseline`,
  `check_uow_commit_sites.py`, `check_utc_iso_serialization.py`,
  `check_naive_utc.py`, `check_ruff_policies.py` and
  `check_backend_hardcoded_cn.py` pass.

Batch 6:

- The 56 characterization cases pass on the branch, and their final
  version passes on an export of `main` at `e4cbb9c9b` once the four
  lines that name the module under test point at its old home.
- 13 test files around the changed code (550 tests) pass before and
  after, and the 327 of them that reach the database emit the same
  statements in the same order: 5329 statements, compared as SQL text
  with the number of bound parameters.
- `adjust_admin_billing_ledger` and `parse_bool_param` have the syntax
  tree of the function they replace, after the three import aliases the
  first one used are resolved and apart from the docstring the second
  one gained. In the nine production files that changed, six existing
  top-level definitions differ from `main`:
  `queries.load_primary_active_subscription`,
  `routes.register_billing_routes`, `routes._get_optional_bool_query_arg`,
  `admin_user_credits._load_operator_user_credit_summary_map`,
  `account_cancellation._build_cancellation_state` and
  `account_cancellation.cancel_account_subscription_renewals`.
- The six-directory run gives 5970 passed, 24 skipped and 6 failed: the
  5912 of `main` plus the 58 new cases, and the same six failures, which
  come from the Windows environment.
- No test patch lost its reach. Of the names tests patch on `routes.py`,
  `read_models.py`, `account_cancellation.py` and
  `admin_user_credits.py`, the moved code read one,
  `clear_admin_creator_customization_draft`; the two fixtures that
  replace it now do so in both modules that bind it, and
  `test_module_patch_targets.py` checks that list.
- 34 deliberate defects were put into the new and the moved code one at
  a time, among them a status added to or dropped from the renewing
  set, the manual branch without its event cancellation, post-auth
  inside the transaction, the account made outside it, a flag left out
  treated as false, the ranking of the page-sized pick reversed, and the
  patch helper without the new module. 33 make a test fail. The other
  removes the assignment of `updated_at` in the manual branch, which the
  `onupdate` of the column repeats.
- Every name imported from a billing module exists (3536 imports
  checked), and each of the twelve changed or dependent modules imports
  in a fresh interpreter.
- Ruff and the architecture boundary, unit-of-work, UTC serialization,
  naive-UTC and Ruff policy checks pass. The boundary check reports no
  new violation and its baseline has 104 entries, one fewer.

Batch 7:

- The 44 characterization cases of the comparison table pass on the
  unchanged component and, unchanged, after the move.
- The decision block of the unchanged component, generated into one
  function, and `resolveBillingPlanAction` return the same label key,
  tone, tooltip key, checkout key, disabled state and click arguments
  for 12,955,456 inputs: several plan lists, every combination of the
  three providers, with and without an active subscription and a trial,
  every stored provider, pending preorders that are listed, unlisted and
  empty, and period ends on both sides of each renewal limit. 47 distinct
  outcomes occur.
- The global pricing page renders the same action cells and, for a click
  on every enabled button, makes the same checkout call and sends the
  same events before and after: 72 recorded lines, identical.
- `use-billing-checkout.ts` holds lines 199 to 281 and 335 to 691 of the
  old `BillingOverviewTab.tsx` with two statements replaced, compared
  ignoring whitespace.
- The 37 cases `BillingOverviewTab.test.tsx` had and the 27
  `GlobalBillingPricing.test.tsx` had pass unchanged.
- The billing suites give 33 suites and 395 tests passed. The whole Jest
  run gives 325 suites and 4442 tests passed, with 21 suites and 8 tests
  failing; `main` gives 320 suites and 4326 tests passed, with the same
  21 suites and the same 8 tests failing. The difference is the five new
  test files and the 116 new cases.
- 93 deliberate defects were put into the moved and the new code one at
  a time, among them a tier comparison turned around, a provider taken
  as available, the renewal limit off by a day, a deduplication check
  removed, a failure category swapped, the loading key changed and a
  handler not wired to its dialog. 82 made a test fail. Ten showed a
  gap in the tests, and 14 added cases close them. The last one removes
  the `Number.isFinite` guards of the tier comparison and cannot change a
  result: a comparison with `NaN` is false.
- Statement coverage from the billing suites: `use-billing-checkout.ts`
  100%, `use-global-billing-checkout.ts` 100%, `billing-plan-actions.ts`
  98% (one line, an unknown interval unit), `billing-checkout.ts` 96%
  (one line), `GlobalBillingPricing.tsx` 99%, `BillingOverviewTab.tsx`
  89%, `BillingPlanComparisonTable.tsx` 94% (the free column, which is
  never rendered).
- `npm run type-check` reports the four errors of `main` in
  `NavHeader.test.tsx` and no other. `npm run lint` reports
  one warning,
  on a line of `GlobalBillingPricing.tsx` the batch does not change, and
  Prettier reports nothing.
- `python scripts/check_architecture_boundaries.py` passes with
  the 104 entries of `main`, and `python scripts/check_translation_usage.py`
  reports no missing and no unused key.
- `python scripts/check_repo_harness.py` does not run on Windows and is
  left to CI. No browser run was made: the change touches no selector
  of the smoke tests.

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
- Batch 2 changes no route, request, response, model, migration, i18n key
  or event. Inside the billing module it adds
  `queries.load_billing_product_by_bid`, `primitives.parse_json_object`,
  `serializers.resolve_billing_order_payment_mode`,
  `checkout.resolve_native_billing_order_status`,
  `reserved_renewal_activation.build_bucket_metadata_from_order` and
  `reserved_renewal_activation.is_referral_invitation_renewal`, and removes
  `subscriptions.load_billing_product_by_bid` and
  `provider_state.merge_provider_metadata`. Nothing outside the billing
  module imported the removed names.
- Batch 3 changes no route, request, response, model, migration, i18n key
  or event, and no value written to the database. It adds the names listed
  in its concrete steps to `consts.py` and `payment_policy.py`, removes six
  private module constants, and makes three modules outside billing
  (`service/shifu/admin_user_credits.py`,
  `service/shifu/admin_operations/user_credits.py` and
  `service/referral/reward_queue.py`) import the billing constants they
  used to spell out.
- Batch 4 changes no route, request, response, model, migration, i18n key
  or event, and no query or row written to the database. Inside the
  billing module it adds `cycles.py` (the nine cycle functions, no longer
  importable from `queries.py`), `manual_records.py`
  (`build_manual_subscription`, `build_manual_paid_order`), six loaders in
  `queries.py` and `wallets.load_or_create_credit_wallet`, and removes
  seven private functions. Nothing outside the billing module imported a
  moved or removed name.
- Batch 5 changes no route, request, response, model, migration, i18n key
  or event, and no query or row written to the database. Inside the
  billing module, 99 definitions are imported from a new module (see the
  Decision Log for the modules) and 61 functions are called by a name
  without the leading underscore. `subscriptions._calculate_billing_cycle_end`
  is now `subscriptions.calculate_subscription_cycle_end`. Nothing
  outside the billing module imported `checkout`, `subscriptions`,
  `provider_state` or `trials`. `tests/service/billing/module_patches.py`
  is new and is the one place that lists, for each name tests patch, the
  modules that bind it.
- Batch 6 changes no route, request, response, model, migration, i18n
  key or event, and no query or row written to the database. It adds
  `consts.RENEWING_SUBSCRIPTION_STATUSES`,
  `queries.load_renewing_subscriptions`,
  `queries.load_primary_active_subscription_end_map`,
  `subscriptions.cancel_creator_subscription_renewals`,
  `primitives.parse_bool_param` and the modules
  `admin_ledger_adjustments.py` (`adjust_admin_billing_ledger`, no longer
  in `read_models.py`) and `admin_entitlement_grants.py`
  (`grant_admin_creator_entitlements`). `flaskr.service.billing.api`
  gains `cancel_creator_subscription_renewals`,
  `load_renewing_subscriptions`, `load_primary_active_subscription` and
  `load_primary_active_subscription_end_map` and loses
  `cancel_billing_subscription` and `cancel_subscription_renewal_events`,
  which stay importable from their own modules.
  `account_cancellation.ACTIVE_RENEWAL_STATUSES` and
  `admin_user_credits._load_active_subscription_end_map` are gone.
- Batch 7 changes no route, request, markup, class name, test id, i18n
  key, event name, event payload, deduplication rule or checkout key
  format. It adds `src/web/src/lib/billing-plan-actions.ts`
  (`resolveBillingPlanAction`, `resolveGlobalBillingPlanAction` and their
  types), `src/web/src/lib/billing-checkout.ts` (`BillingCheckoutTarget`,
  `BillingStripeRedirectState`, `GlobalBillingProduct`,
  `buildBillingPlanCheckoutKey`, `buildBillingTopupCheckoutKey`,
  `buildBillingCheckoutTargetKey`, `buildGlobalBillingCheckoutKey`,
  `isQrBillingProvider`, `resolveDefaultBillingQrChannel`,
  `resolvePlanCheckoutDescriptionKey`, `resolveCheckoutDescriptionKey`),
  `src/web/src/hooks/use-billing-checkout.ts` (`useBillingCheckout`,
  `BillingQrCheckoutState`) and
  `src/web/src/hooks/use-global-billing-checkout.ts`
  (`useGlobalBillingCheckout`, `GlobalBillingCheckoutSourceTab`). The
  props of `BillingPlanComparisonTable`, `BillingOverviewShowcase`,
  `BillingOverviewTab` and `GlobalBillingPricing` are unchanged. No new
  Umami event: the change preserves behavior.
- PR #3590 also adds a `for_update` argument to
  `queries.load_primary_active_subscription`, whose body batch 6
  rewrites, and edits `admin_user_credits.py` next to the function
  batch 6 removes. Whichever lands second has to merge by hand.
- PR #3590 touches functions that batch 5 moved out of `checkout.py` and
  `subscriptions.py`; if it lands after batch 5 its changes to those
  functions have to be applied in the new modules.
- PR #3590 is open and may not land. It changes `checkout.py`,
  `subscriptions.py`, `renewal.py`, `manual_plan_grants.py`, `queries.py`,
  `preorders.py`, `referral_plan_rewards.py`,
  `reserved_renewal_activation.py` and `cli.py`.

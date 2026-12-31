# Tech Debt Tracker

## Purpose

Keep current, actionable debt separate from dated inventories and delivered work.
Each item below identifies its dependency and next evidence needed.

## Current Debt

- Backend maintainers: investigate external provider HTTP calls held inside
  database transactions and legacy `Model.query` usage. Use the completed
  overhaul journal for entry points; size each change from a fresh census and
  cover transaction/failure behavior before changing it.
- Backend/API owners: verify candidate routes with no known consumer against
  production access evidence before proposing removals. The July inventory's
  count is historical and is not deletion authorization.
- Learning backend: finish the 1.0 retirement. The `RunScriptContextV2`
  runtime, its `learn/run/` collaborators, the 1.0 preview and the
  `uses_agent_engine` routing switch with its 1.0 branches are deleted.
  `FLOW_ENGINE_V2_ENABLED` is unset in every deployment and unregistered.
  The course `flow_engine` column is dropped (#3397). Remaining: drop the
  `preview_engine` 1.0 handling in the editor.
- Learning backend: extend deterministic golden fixtures for mid-stream errors
  and resume behavior, and add a 2.0 lesson `/run` transcript driven by a
  scripted model; choose cases from current `/run` contracts.
- Frontend/product: shared-course editor permission affordances and French
  onboarding copy polish were deferred from the retired home-entry work. First
  confirm current editor behavior and intended scope; no implementation is queued.
- Learning frontend: optional visual page finder with desktop hover previews
  and a cross-device page panel. Before implementation, define thumbnails/typed
  cards, streaming refresh, caching, mobile discovery and rendering-cost limits.
- Growth/Skills: full generation/import attribution beyond the delivered course
  entry events needs its own producer/consumer contract. Cross-repository Skill
  acquisition acceptance remains in the active attribution plan.
- Billing/product: decide preorder-renewal campaign eligibility, price locking,
  stacking and provider behavior. Automatic renewal remains out of scope until
  separately decided. Billing business-order timeout/reuse has its own item
  below; the payment-attempt plan owns provider credentials within an order.
- Authentication: broader password IP-policy changes depend on the delivered
  trusted-client-IP boundary and a separately specified policy/test matrix.
- Architecture owners: shrink the committed boundary baseline as individual
  boundary violations are fixed; a fresh scan, not old counts, determines work.

### Course pricing follow-ups

Transferred from the completed [market-price plan](completed/course-price-market-rules-and-free-unlock.md):

- Frontend configuration: recover after an initial runtime-config fetch failure.
  `src/web/src/lib/initializeEnvData.ts` currently marks configuration loaded even
  on failure; `envStore.ts` retains the 0.50 minimum fallback. Define a bounded
  retry/recovery path and verify that a transient failure can recover China's
  CNY 0.01 authoring option without a page refresh, while preserving the global
  minimum and server-owned policy. This gap is not fixed by archiving the plan.
- Course-settings analytics: retain the initiating identity across the async save
  in `src/web/src/components/shifu-setting/ShifuSetting.tsx`. Verify the success
  event cannot be attributed to an account that replaced the initiating account;
  keep save success independent of telemetry and preserve the existing payload.
  The session-modal guard is a separate producer fix and does not close this item.
- Pricing integration coverage: reassess the recorded payment-hook and authoring-
  form boundary probes against current tests. Promote still-missing cases into
  stable integration coverage for provider bypass, server-confirmed free unlock
  and market-aware authoring. Close this item with actual test paths/results,
  not only independent helper assertions.

### Billing order timeout and reuse

Owner: billing backend and product. This is the active destination for the
completed [package-campaign plan's follow-up](completed/package-campaigns.md#follow-up-requirement-billing-order-timeout-and-reuse).
It concerns finding, expiring and reusing `BillingOrder` rows across fresh
subscription/top-up checkout requests. The active payment-attempt plan concerns
provider attempts within an existing business order and does not close this work.

- Credit existing implementation before proposing changes: `checkout.py` already
  finds/reuses pending subscription orders, compares product/order/campaign and
  provider-price identifiers, and expires stale orders. `consts.py` sets a
  30-minute deadline; top-up creation also sets `expires_at`, and sync can expire
  those rows. Thirteen selected subscription lifecycle/provider-boundary tests
  passed during this review. These implemented pieces are not outstanding debt.
- Remaining scope: `_prepare_topup_checkout` still creates a fresh business order
  for each fresh request. Define top-up reuse and reconcile preorder eligibility
  separately: the managed subscription-order query excludes preorder metadata.
  Confirm the original campaign-pricing production acceptance dependency before
  scheduling this follow-up; automated renewal remains outside scope unless
  product explicitly includes it.
- Decide the complete reuse key and price/campaign snapshot policy across
  providers. Map existing identity and price guards to that decision instead of
  assuming identifier equality proves unchanged payable amount or campaign
  terms. Specify replacement/expiry handling for draft subscription starts
  without changing an active subscription for upgrade/preorder attempts.
- Reconfirm late-payment handling against current provider reconciliation before
  implementation. The old proposal's strict timeout-terminal rule is a proposal,
  not a current contract or authorization to discard a provider-confirmed payment.
- Closure requires source/test evidence for subscription start, upgrade, preorder
  and top-up as scoped: same checkout inside the window, expiry and replacement,
  changed price/campaign snapshots, provider/channel credential refresh, duplicate
  requests and late webhook/sync outcomes. Run the selected provider smoke after
  the policy is approved. Existing partial timeout/reuse tests do not prove this
  full matrix; keep unmet cases here or transfer them to a dedicated active plan.

Source owners are `src/api/flaskr/service/billing/checkout.py`,
`order_expiry.py` and `consts.py`.
Existing checks are `test_billing_write_routes_subscription_lifecycle.py` and
`test_checkout_provider_boundary.py` under `src/api/tests/service/billing/`.

### Unified plan stacking follow-ups

Owner: billing backend and web. Transferred from the active
[unified plan stacking plan](active/unified-plan-stacking.md). Each item needs
its own pull request.

- Remove the legacy preorder absorption path
  (`_absorb_preorder_replaced_by_paid_upgrade` and its helpers in
  `src/api/flaskr/service/billing/paid_order_grants.py`) and the
  `prepaid_offset_amount` and `preorder_order_bid` checkout response fields,
  with the offset line in `BillingNativeQrDialog.tsx`. New orders always carry
  a zero offset. Next evidence: no unpaid upgrade order with a positive
  `prepaid_offset_amount` is left in production.
- The billing overview banner names only the next waiting plan
  (`next_product_bid`). A creator who holds several waiting plans cannot see
  the others. Needs a read model for the whole queue and a product decision on
  the presentation.
- A Stripe-managed subscription takes no stacked plan and no operator grant,
  and a referral reward on it still waits for the provider's next renewal.
  Decide whether those rewards should move to a platform-managed extension.
- A referral reward is stacked on a subscription that is scheduled to cancel
  or is not active, where a purchase or a grant is refused
  (`place_reward_plan` in `plan_placement.py`). Decide what should happen to
  such a reward: start it when the subscription ends, or hold it.
- A waiting plan is recognised by four overlapping markers: `order_type`, the
  `checkout_type` metadata, the preorder metadata and the ledger
  `bucket_credit_state`. A waiting referral reward carries no preorder
  metadata, a waiting operator or CLI grant does. Give every waiting plan one
  marker and migrate the readers.
- The operator grant, the CLI grant, the referral reward and the trial each
  build their own subscription and paid order around `manual_records.py`.
  Fold the shared sequence (build, flush, grant credits) into one helper.
- One period boundary schedules both an expire and a downgrade event. They
  share `_start_next_paid_plan` in `renewal.py`; schedule one event instead.

### Billing subscription audit follow-ups

Owner: billing backend and product. Transferred from the active
[billing subscription refactor plan](active/billing-subscription-refactor.md),
which is behavior-preserving and therefore does not fix or decide these. Each
item needs its own pull request; none is confirmed as a production defect yet.

Suspected defects, to confirm before fixing:

- `src/api/flaskr/service/referral/reward_queue.py` reads the
  `billing_subscription_bid` key from `reward.billing_artifacts`, while
  `ReferralPlanRewardResult.to_dict` in
  `src/api/flaskr/service/billing/referral_plan_rewards.py` serializes
  `subscription_bid`. The reader falls back to the order's subscription, which
  can hide a mismatch. Next evidence: the keys actually stored by
  `src/api/flaskr/service/referral/service.py`, and a reward whose order
  lookup misses.
- `checkout_type` `"manual_grant"` is written both by the CLI plan grant
  (`cli.py`) and by manual credit grants (`manual_credit_grants.py`), and
  `credit_grant_allocation_views.py` maps it to no asset kind. Next evidence:
  how a CLI-granted plan is classified in the allocation view.
- `subscriptions.py` treats `checkout_type` `"cache_overcharge_bonus_plan"`
  as a deferred compensation renewal, but only a test writes that value in
  this repository. Next evidence: whether an operational script or historical
  data writes it; otherwise the branch is dead.
- The referral reward queue and `queries.py` may read the
  `applied_cycle_*` and `renewal_cycle_*` metadata keys in opposite order.
  Reported by the audit and not yet verified against the code.
- `parse_bool_param` in `src/api/flaskr/service/billing/primitives.py`
  reads the JSON number `1` as true and rejects the JSON number `0`,
  because it turns a falsy value into an empty string before comparing.
  It parses the flags of the two operator entitlement grant endpoints and
  the boolean query arguments of the billing routes.
  `test_admin_entitlement_grant_routes.py` pins the current behavior. Next
  evidence: whether any client sends `0` instead of `false`.
- The web checkout goes on after a `failed` checkout result. Both
  `src/web/src/hooks/use-billing-checkout.ts` and
  `src/web/src/hooks/use-global-billing-checkout.ts` send the failed
  result event and then still open the Stripe page, or the QR code in the
  domestic flow, when the response carries one.
  `use-billing-checkout.test.tsx` pins the case without a redirect. Next
  evidence: whether the checkout endpoints ever return `failed` together
  with a redirect URL or a QR code.

Behavior-changing consolidations that need a product decision first:

- The "active subscription" status sets (with and without `draft`) used by
  billing, trials, notifications, serializers and account cancellation.
- The two upgrade rules: `plan_tier` in checkout against bare `sort_order` in
  the operator and CLI grant paths.
- The two serializations of cycle timestamps in order metadata
  (`isoformat()` in `renewal.py` against `to_utc_iso()` elsewhere). Checkout
  reuse compares these values as raw strings, so unifying them is not a
  mechanical change.
- Notification side effects that differ between the paid, operator, CLI,
  referral and trial grant paths, and the CLI grant flow that reimplements the
  operator grant with different behavior.
- The domestic and global web checkout flows, which differ in analytics,
  deduplication and cache refresh. Each is one hook now
  (`use-billing-checkout.ts`, `use-global-billing-checkout.ts`), and the
  plan button of each pricing surface is one function in
  `src/web/src/lib/billing-plan-actions.ts`.

Layering left after the refactor, each a behavior-preserving move that needs
its own characterization tests first:

- `src/api/flaskr/service/user/account_cancellation.py` queries billing
  orders, products and the wallet, and writes ledger entries and wallet
  buckets when it forfeits the credits of a cancelled account. Only its
  subscription access went behind `flaskr.service.billing.api`.
- Twelve more modules outside billing import billing models for their own
  queries, and `src/api/flaskr/service/shifu/admin_operations/config_rates.py`
  creates usage rate rows. The architecture boundary check accepts an import
  of a service's `models` module, so nothing flags these.
- `src/api/flaskr/service/billing/serializers.py` runs queries while it
  serializes, so a read path cannot tell from its own code which queries it
  issues.
- `flaskr.service.billing.api.is_billing_enabled` has no caller.
  `src/api/flaskr/route/config.py` imports it from `primitives` instead.

## Completed Debt and Evidence

The July inventory is preserved at `docs/history/backend-inventory-2026-07.md`.
Its 213 direct commits, serializer/pagination/env-read counts and stale endpoint
catalog observations are not current debt. Backend overhaul #2132/#2133 delivered
the refactors and the completed `uow-commit-site-migration.md` eliminated the
remaining outside-DAO commits. The current committed UoW baseline is empty;
`python scripts/check_uow_commit_sites.py` enforces that result.

## External Acceptance

Use the dated [plan review](../history/knowledge-review-2026-09-26.md) for the
complete per-plan disposition and open device, provider, SMTP and deployment
acceptance. Those tasks remain active and are not replaced by this debt list.

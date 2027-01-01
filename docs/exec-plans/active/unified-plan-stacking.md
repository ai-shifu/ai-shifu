# Unified Plan Stacking And Overlap

## Purpose / Big Picture

A creator can receive a plan in many ways: buying it, an operator grant, a
referral reward, a trial, a CLI repair. Each way had grown its own rules for
what happens when the creator already holds a plan: purchases could only move
up immediately or prepay one same-or-lower plan, operator grants refused
accounts with a pending preorder or renewal, referral rewards chained only
behind other rewards, and an immediate upgrade swallowed a paid preorder as a
price offset.

After this change every self-managed plan follows two placements, whatever
its origin:

- **Stack**: the plan starts when everything the creator already holds has
  ended. Each stacked plan keeps its own credit validity, so credits are
  consumed plan by plan in validity order.
- **Overlap**: the plan starts now, on top of the running plan. The running
  plan's credits stay valid until the new period ends and are consumed by the
  existing bucket priority order. Plans that were waiting stay and move
  behind the new period end. A purchase may overlap only as an upgrade: a
  higher tier whose own cycle reaches the end of the running period.

## Progress

- [x] 2026-12-30 CST: Mapped every plan entry point and its restrictions,
      confirmed the credit engine already has exactly two behaviors (grant
      now, or reserve until a cycle starts), and agreed the three product
      decisions in the Decision Log with the owner.
- [x] 2026-12-30 CST: Added `plan_queue.py` and wired it into paid-order
      grants, subscription activation and the boundary executors.
- [x] 2026-12-30 CST: Removed the per-entry restrictions from checkout,
      operator grants and referral rewards; aligned the operator dialog, the
      plan buttons and the shared translations.
- [x] 2026-12-30 CST: Updated and extended the backend and web tests, added
  `test_plan_queue.py`, and ran the billing, referral, admin-user, user and
  order suites plus the repository checks.
- [x] 2026-12-30 CST: Narrowed the immediate purchase to an upgrade (higher
  tier, cycle reaching the running period end) and made the plan button
  stack an upgrade that would end too early.
- [x] 2026-12-30 CST: Fixed reserved grant entries of waiting plans being
  given the running period end as their expiry when an immediate plan kept
  that end; the queue now places the entries again on every rechain.
- [x] 2026-12-30 CST: Reviewed every plan entry point as one design and
  moved the placement decision into `plan_placement.py`. Checkout, the
  operator grant, the CLI grant and the referral reward ask it; the extend-only
  rule has one definition; both boundary events start the next plan through
  one helper.
- [x] 2026-12-31 CST: Review follow-up. The order a subscription names as
  its next plan waits in the queue even without a credit entry, and placing
  the queue no longer clears a next plan that names no order.
- [x] 2026-12-31 CST: Second review follow-up. A period-end event whose
  period has moved does nothing; the queue keeps the order in which plans
  joined; the CLI grant takes the checkout lock and runs the operator
  dialog's checks; the plan buttons, the global price list and the operator
  dialog no longer offer what the server refuses; the payment screen keeps
  the note about a waiting plan.
- [ ] 2026-12-30 CST (recorded): Delete the legacy absorb path once no
  pre-change upgrade order with a preorder offset can still settle (see Plan
  of Work).
- [x] 2027-01-01 CST: Third review follow-up. A reward that joins the queue
  after a Stripe upgrade checkout was opened is moved behind the Stripe
  period when that checkout is paid, instead of keeping a start that no
  period end reaches.

## Surprises & Discoveries

- The wallet already implemented both placements. A `START`/`UPGRADE` order
  merges credits into the pooled subscription bucket and realigns validity;
  a `RENEWAL` order whose cycle starts later reserves its credits until a
  boundary event activates it. The confusion lived in the entry rules, not in
  the ledger.
- `subscription.next_product_bid` was only ever written by the preorder flow,
  so it could name one waiting plan. Boundary selection preferred "the newest
  active preorder" over the order whose cycle starts at the boundary, which
  cannot support more than one waiting plan.
- An immediate upgrade left a waiting referral reward at its old cycle start.
  Nothing activated it when the replaced period ended at another time.
- Under the extend-only rule an overlap often keeps the old period end. A
  preorder absorbed by a pre-change upgrade has that same instant as its
  cycle start, so cycle lookups now skip absorbed preorders.
- A queued order that already sits at the right start keeps the cycle end it
  was sold with. Recomputing it from the catalog moved orders whose stored
  window was written by another rule (a provider renewal, a fixture).
- A platform-granted or trial subscriber was sent to Stripe for an immediate
  upgrade. With waiting plans now possible on those subscriptions, that path
  would have stranded them; see the Decision Log.

## Decision Log

- 2026-12-30, owner: an overlap keeps the plans that are waiting and moves
  them behind the new period end. An immediate purchase pays the full price;
  no waiting plan is absorbed or offset any more.
- 2026-12-30, owner: the plan page keeps its defaults (a higher tier starts
  now, the same or a lower tier is stacked), but the backend accepts either
  placement for any tier, any number of waiting plans, and trial accounts.
  Superseded the same day for the immediate placement; see the next entry.
- 2026-12-30, owner: an immediate purchase is an upgrade only. Letting any
  tier start now, together with the extend-only rule, had three holes: a
  monthly higher tier bought on a yearly plan ran at that tier until the
  yearly end, a lower tier downgraded the rest of a paid period, and the
  cheapest plan could keep extending old credits. Checkout therefore
  requires a higher tier (`subscriptionUpgradeOnly`) and, on a self-managed
  subscription paid natively, a cycle that reaches the end of the running
  period (`subscriptionUpgradePeriodTooShort`, 7131). The cycle is measured
  as one full cycle from today, so a plan as long as the running one always
  qualifies. A running trial and a Stripe checkout are not held to the
  period. Stacking stays open to every tier, and the plan button offers
  "preorder upgrade" where the immediate one would be refused. Operator
  grants keep the immediate placement for any tier, as before this plan.
- 2026-12-30, owner: an overlap never shortens. The new period and the credit
  validity end at the later of the two end dates; the current plan shown is
  the new one.
- 2026-12-30: every waiting plan is one queue entry. Plans that older rules
  let start at the same boundary (a preorder plus a referral reward) are laid
  end to end by the first rechain. This is the uniform reading of "stack" and
  only ever gives a creator more time.
- 2026-12-30: Stripe-managed subscriptions keep their rules. The provider
  owns the cycle, so they still only upgrade immediately, operators still
  cannot grant on them, and referral rewards keep chaining behind rewards.
- 2026-12-30: a subscription that is cancel-scheduled or not active refuses a
  stacked plan for every entry point. It ends with its running period, and a
  plan behind it would never start. Operator grants already had this rule;
  checkout now shares it.
- 2026-12-30: operator grants still refuse while a customer checkout can
  settle (`_check_plan_payments`). That guard prevents two writers racing on
  one subscription; it is not a placement rule.
- 2026-12-30: a trial product is still not stackable. The rule is about the
  product, not about who hands it out.
- 2026-12-30: Stripe may not start a plan on a self-managed subscription while
  a plan waits (`subscriptionPreorderProviderUnsupported`). Stripe would take
  over the cycle and the waiting plans could never start. The older code had
  the same guard for a paid preorder; it now covers every waiting plan. The
  plan button sends such an overlap to a native provider, or closes.
- 2026-12-30: the checkout confirmation for an immediate plan no longer
  promises an offset. With a plan waiting it says the waiting plans start
  after the new plan ends (`upgradeWithPreorderDescription`, copy only).
- 2026-12-30, owner: consolidate the structure first and keep the rules. One
  module answers "may this plan stack or start now, in which cycle, as which
  order type" for a purchase, a grant and a reward. Entry points keep only
  what is theirs: payment, idempotency and audit, the reward record.
- 2026-12-30: a CLI grant is a platform grant and follows the operator rule.
  It may start any tier now (it used to refuse a tier that was not higher,
  compared by `sort_order` instead of the plan tier) and gained
  `--after-current` to stack. Repeating an immediate grant of the running
  plan stays a no-op: the command has no request id, and that guard is its
  only protection against handing a plan out twice.
- 2027-01-01: only an immediate CLI grant forces a manual expiry. A queued
  grant leaves the running plan's renewal reminder and the switch at its
  period end in the shared lifecycle schedule.
- 2026-12-30: a reward stays the documented exception. It is never refused,
  also on a subscription that is scheduled to cancel, and on a
  provider-managed subscription it waits behind earlier rewards. Changing
  that is a product decision, not part of the consolidation.
- 2026-12-30: the trial is not routed through the placement module. It is
  handed out once, only to a creator who holds no plan, so it has no
  placement to decide.
- 2026-12-31: the queue takes one order without reserved credits: the order
  the subscription names as its next plan (`preorder_order_bid`), while it is
  paid and still pending. A preorder paid under older rules may hold no
  credit entry; before this plan the boundary started it through the
  pointer, and without this rule placing the queue cleared the pointer and
  the paid plan never started. Any other paid order without reserved credits
  stays out, so old history cannot enter the queue.
- 2026-12-31: placing the queue clears the next-plan pointer only when it
  names an order that no longer waits. A next plan named without an order is
  a plan change scheduled under older rules, and the downgrade event still
  applies it.
- 2027-01-01: keep an orderless plan change on the subscription while the
  queue uses the next-plan pointer. Paid plans run for their full cycles.
  The original target returns when the queue empties and the downgrade
  event applies it at the next period end. Replaying a renewal or settling
  a late renewal outside the queue leaves this target in place. No
  synthetic order is created.
  Starting or upgrading immediately supersedes the earlier target. A
  provider takeover also clears it, even if the provider event arrives
  before the paid order. Both cases preserve the actual waiting orders.
- 2026-12-31: the queue is ordered by the grant ledger entry, not by the
  cycle an order stores. A checkout stores the queue tail it was quoted, and
  plans that joined before it was paid would otherwise be pushed behind it
  and lose the dates their owners were shown. The entry is written inside
  the subscription lock when the plan joins, so its id is the join order.
- 2026-12-31: a period-end event compares its scheduled time with the
  current period end, both rounded to the second as the database stores
  them. A later period end means a plan that started now moved it, and the
  event completes without acting. Rescheduling cannot cancel an event a
  worker has already claimed, so the check lives in the event itself.
- 2026-12-31: the CLI grant shares the per-creator checkout lock, the
  locked subscription read and the open-checkout check with the operator
  dialog. It refuses, without writing, while a checkout can still settle or
  a paid plan is due to start.
- 2026-12-31: `grant-plan --effective-to` is refused when it is earlier than
  the end of the running period. The extend-only rule would otherwise grant a
  longer period than the operator asked for and leave two different end dates
  in the order and the subscription records.
- 2026-12-31: the named order without a credit entry sorts first in the
  queue. It was the next plan before the queue existed, and a reward written
  for the same boundary must not take the pointer from it: the order would
  then leave the queue without ever starting. Issuing the credits such an
  order never reserved is unchanged and stays outside this plan.
- 2026-12-31: a newly paid preorder names itself as the next plan only when
  the subscription names no other order that still waits. Placing the queue
  names its head afterwards. Taking the pointer first would drop a named
  order without a credit entry from the queue.
- 2026-12-31: a renewal order on a self-managed subscription that is
  settled for the first time takes the cycle at the queue tail when it no
  longer starts there. A plan bought to start now and an order on a
  provider-managed subscription are not placed this way. A payment callback can
  arrive after the period end, when a plan that joined in between is already
  running; with the quoted cycle the order would start at once and replace
  it. An order that still starts at the tail keeps the cycle it was sold.
- 2026-12-31: a waiting plan that moves gets one catalog cycle from its new
  start, not its old length in days. Every entry point places a waiting plan
  with exactly one catalog cycle, and a yearly plan must stay a calendar
  year wherever it lands. Only an order whose product is gone from the
  catalog keeps its stored length in days, because no cycle can be computed
  for it.
- 2026-12-31: the CLI grant resolves the user, takes the checkout lock and
  only then opens the transaction that places the plan, so its reads include
  what a checkout committed before releasing the lock.
- 2026-12-31: the global price list refuses an upgrade on a subscription the
  platform manages while a plan waits behind it. It sells through Stripe
  only, and the checkout API refuses that upgrade, so the button says so.
- 2026-12-30: no new analytics event. The plan buttons and the operator dialog
  keep their actions and outcomes; only eligibility and copy changed, and the
  existing checkout and `operator_package_grant_result` events still describe
  them.
- 2026-12-31: the cancellation event follows the same rule as the expire and
  downgrade events. A cancellation claimed for a period end that a plan
  started now has since moved completes without cancelling; the one
  scheduled for the new end applies.
- 2026-12-31: a payment that arrives after its whole quoted cycle is placed
  before that cycle is settled, so it waits behind a plan that still runs
  instead of starting at the time of payment. A plan waits only behind
  something that has not ended: with nothing left running the order still
  starts when it is paid, as before.
- 2026-12-31: stacking behind a running trial is kept, as decided on
  2026-12-30 for trial accounts, and is now stated in the design doc. Review
  asked whether it was an oversight because `main` refused it. The trial
  product as the plan that waits is still refused.
- 2026-12-31: the operator grant again refuses a creator who has no running
  subscription but still holds reserved plan credits. Removing the
  "renewal pending" restriction for accounts with a waiting plan had also
  removed this case, where the waiting plan sits on a subscription that
  ended. The refusal is at submit only; the dialog shows the server message.
- 2026-12-31: placing the queue inside a period-end event keeps syncing the
  lifecycle events. The sync never touches a claimed event (only pending,
  failed and canceled rows are reset or canceled), and some paths out of the
  handler, such as a pointer that was cleared or an activation that failed,
  have no later sync.
- 2026-12-31: the moved-period check of the expire, downgrade and
  cancellation events applies to self-managed subscriptions only. That is
  where a plan that starts now moves the period; a provider-managed period
  follows its provider and its events run as they did before this change.
- 2026-12-31: a platform grant refuses the trial product on top of a plan,
  for the immediate placement too. The CLI used to block it by accepting
  only a higher tier, and lost that when any tier became grantable. A
  creator who holds no plan can still be handed the trial.
- 2026-12-31: a period-end event activates the head of the queue without
  comparing its start to the event's boundary. Placing the queue puts the
  head at the period end, and the event only reaches that point when the
  period end is not after its boundary, which is not after now.
- 2026-12-31: the named order keeps the head of the queue when its credits
  are issued late, if it is also older than every other waiting order. A
  payment sync can issue the missing credits of a preorder paid under older
  rules after a newer plan reserved its own, and the newer ledger entry
  would otherwise move the promised plan back by a cycle. Putting every
  named order first was tried and dropped: a new gift names itself when the
  pointer is empty and would then jump a customer's waiting plan.
- 2026-12-31: a waiting plan that is not the head of the queue is never
  started by settling its payment again. When the period-end worker is more
  than a cycle late, the stored start of a later plan has passed and the
  activation no longer defers it; it would then start before the head and
  reverse the order the plans were bought in. The period-end event still
  starts the head, and the next event the plan behind it.
- 2026-12-31: a plan that is first paid after the cycle of every waiting
  plan is over starts on the cycle it was quoted, ahead of those plans. No
  branch handles this case. It follows from two ordinary rules: a paid
  order whose cycle has begun starts, and a plan waits only behind
  something that has not ended. It needs a period-end worker more than a
  cycle late and a checkout opened before the period end. The waiting plans
  move behind the new period with a whole cycle and their reserved credits.
  Settling a payment again stays a no-op.
- 2027-01-01: making that payment wait behind the plans bought before it
  was measured with a temporary test and rejected. It would need new
  handling, and it is worse for the creator. The payment gives no service
  until the worker returns. The worker then books each waiting plan on its
  stored cycle: the cycle of the plan bought first is over, so its credits
  become available and expire as the worker catches up, unused. As it
  stands that plan keeps a whole later cycle. A late worker books a single
  waiting plan the same way when no payment arrives; that is how lifecycle
  events were applied before this plan and it is left as it is.
- 2026-12-31: a reward does not clamp its start to now. Its caller passes
  only a subscription whose period has not ended, so the queue tail is in
  the future; a creator whose subscription ended is handled as having none
  and the reward starts when it is earned.
- 2026-12-31: a waiting order whose plan left the catalog and whose stored
  cycle has no usable end holds no place in the queue. It cannot be placed
  or started, so the plans behind it close up, every reader of the queue
  (placing, the period-end event, the check that keeps a later plan from
  starting early) sees the same head, and placing the queue logs a warning
  that names the order. Its reserved credits stay until it is repaired.
- 2026-12-31: at a period end the event starts the head of the queue and
  does not look for a paid renewal outside the queue. A paid renewal joins
  the queue when its credits are reserved, or starts when it is paid if
  nothing it could wait behind is left. An order without a credit entry
  waits only when the subscription names it; issuing a missing grant is
  the payment sync's work and puts the order at the tail.
- 2027-01-01: the Stripe check on a waiting plan runs when the checkout is
  opened, and review asked what happens when a plan joins before it is
  paid. A purchase and a grant cannot: another checkout expires the Stripe
  session first, and a grant waits for a checkout that can settle. A reward
  can, and its reserved credits then stayed behind with no event to start
  them. Refusing the reward, or expiring the customer's Stripe session from
  the reward path, were rejected: a reward is never refused, and the
  session may already be paid. Instead the waiting plans follow the rule a
  reward on a provider-managed subscription already has. They are placed
  behind the provider's period end when the Stripe order is applied and
  when a Stripe subscription event sets the period, whichever comes first.
  Only a head that starts after the period start and not at the period end
  is moved, so a reward granted on a Stripe subscription keeps its place.

## Outcomes & Retrospective

The queue and both placements are in place and verified on Windows:
5666 backend tests pass across `tests/service/billing`, `referral`, `shifu`,
`user` and `order`. The 6 failures are Windows-only and predate this work
(temporary-file cleanup in `test_authoring_route_boundaries.py`, a SQLite
unique-constraint case in `test_renewal_uow_failure_paths.py`, and path
separators in `test_pingxx_retirement_guard.py`). The affected web suites,
type-check, ESLint, Ruff and the architecture, unit-of-work, UTC and
translation-usage checks pass.

The review of every entry point together found the placement decision in
five places, the end of an immediate period computed three ways, the
extend-only rule written twice and the head of the queue started by two
boundary handlers. The consolidation that followed left one rule table in
`plan_placement.py`, pinned by `test_plan_placement.py` (104 cases, each of
six deliberate rule breaks fails a case). After it 5735 backend tests pass
with the same 6 Windows-only failures.

Still open, tracked in the tech debt tracker:

- What an order is has four overlapping encodings: `order_type`, the
  `checkout_type` metadata, the preorder metadata and the ledger
  `bucket_credit_state`. A referral reward that waits carries no preorder
  metadata, an operator or CLI grant that waits does.
- Each platform entry point still builds its own subscription and order rows
  around the shared placement.
- One period boundary still schedules both an expire and a downgrade event.
- The legacy absorb path remains for upgrade orders opened before this plan.

## Context and Orientation

- Billing rules: `src/api/flaskr/service/billing/AGENTS.md`.
- Product contract: `docs/design-docs/billing-subscription-preorder.md` and
  the stacking section of `docs/design-docs/billing-subscription-design.md`.
- The queue: `src/api/flaskr/service/billing/plan_queue.py`.
- Entry points: `checkout.py` (purchase), `manual_plan_grants.py` (operator),
  `referral_plan_rewards.py` (reward), `trials.py` and `cli.py` (start only).
- Boundary execution: `renewal.py`, `subscription_activation.py`,
  `reserved_renewal_activation.py`.
- Web: `src/web/src/lib/billing-plan-actions.ts` and
  `src/web/src/app/admin/operations/users/UserCreditGrantDialog.tsx`.

No schema changes. A waiting plan is a paid `RENEWAL` order whose grant
ledger entry (`grant:{bill_order_bid}`) is still `reserved`.

## Plan of Work

1. `plan_queue.py` loads the waiting orders of a self-managed subscription,
   lays them end to end behind `current_period_end_at`, rewrites the cycle
   window on each order and its reserved ledger entries when it moved, and
   points `next_product_bid` plus the preorder pointer metadata at the head.
2. `grant_paid_order_credits` rechains after a grant, so a newly reserved
   plan takes its place. `activate_subscription_for_paid_order` rechains
   after it changes the running period, so an overlap pushes the queue back
   and a boundary activation names the next plan.
3. `resolve_credit_bucket_effective_to` keeps the running period end when a
   self-managed `START`/`UPGRADE` order would end earlier.
4. The boundary executors take the head of the queue. The downgrade event
   stands down when the expire event of the same boundary already ran.
5. Checkout, operator grants and referral rewards all compute a stacked
   window from the queue tail and share one eligibility helper.
6. Follow-up, separate change: remove `_absorb_preorder_replaced_by_paid_upgrade`
   and the `prepaid_offset_amount` response fields. New orders always carry a
   zero offset; the code only serves upgrade orders opened before this change.

## Concrete Steps

- `cd src/api && pytest tests/service/billing tests/service/referral
  tests/service/shifu tests/service/user -q`
- `cd src/web && npx jest --testMatch "**/*.{test,spec}.{js,jsx,ts,tsx}"
  src/lib/billing-plan-actions.test.ts src/components/billing
  src/app/admin/operations/users`
- `python scripts/check_architecture_boundaries.py`,
  `python scripts/check_uow_commit_sites.py`,
  `python scripts/check_translation_usage.py --fail-on-unused`,
  `python scripts/check_repo_harness.py`.

## Validation and Acceptance

- A creator with a running plan can buy, be granted or be rewarded several
  plans "after the current one"; each starts when the previous one ends and
  releases its credits then.
- An immediate plan on top of a running one ends at the later end date, keeps
  the remaining credits usable until then, and every waiting plan starts
  after it with its reserved credits intact.
- An immediate purchase is refused for the same or a lower tier on every
  provider, and for a higher tier whose cycle ends before the running period
  of a self-managed subscription. Both can still be bought stacked.
- The operator dialog offers both placements unless the cycle is
  provider-managed, and previews the queue tail as the stacked start.
- When a period ends, the head of the queue activates even when it was moved
  after it was paid.

## Idempotence and Recovery

Rechaining is a pure function of the running period end and the waiting
orders, and writes only what moved, so it is safe to repeat and a retried
grant or boundary event converges to the same windows. Data written under the
older rules needs no migration: the first rechain of a subscription lays its
waiting orders end to end.

Reverting the code is not covered for a subscription that holds more than one
waiting plan. The older code never produced such a queue and does not keep it
in order: it does not rechain after an immediate plan, it clears
`next_product_bid` once the first plan starts, and its boundary selector
prefers the named preorder over a reward written for the same boundary and
moves it there. Each order still carries a valid cycle window, but the older
rules are not verified to start the later ones on time. Before a revert,
list the self-managed subscriptions with more than one paid
`subscription_renewal` order whose grant entry is `reserved`, and either wait
until those queues have drained or keep `plan_queue.py` and the boundary code
of this change in place. There is no automated drain step.

## Interfaces and Dependencies

- `POST /api/billing/subscriptions/checkout`: `action=preorder` and
  `action=upgrade_immediate` accept any number of waiting plans.
  `preorder` takes any tier; `upgrade_immediate` takes a higher tier only and
  may answer `subscriptionUpgradePeriodTooShort` (7131).
  `prepaid_offset_amount` is always `0` and `preorder_order_bid` always
  `null` for new orders.
- Operator grant bootstrap: `package_grant_restriction` is
  `provider_managed`, `immediate_only`, `renewal_pending` or `null`.
  Only reserved plan credits without a running subscription produce
  `renewal_pending`. Preview and submit share this check.
  `package_deferred_start_at` is the queue tail.
  `package_running_period_end_at` is the end of the running period, so the
  dialog previews an immediate grant as ending on the later of that date and
  the plan's own end. On submit the server compares the preview for the
  selected mode only. It checks `expected_deferred_start_at` for a stacked
  grant and `expected_running_period_end_at` for an immediate grant when
  supplied. Replays still return the original result first.
- Removed error codes: `server.billing.subscriptionPreorderAlreadyExists`,
  `subscriptionPreorderTargetInvalid`, `subscriptionUpgradeAmountInvalid`.
- The creator overview reports `subscription.has_waiting_plan` from the
  orders that would block a Stripe upgrade. On a self-managed subscription
  `next_product_bid` names the queue head or an older scheduled change
  without an order. It is only a fallback for clients reading older servers.

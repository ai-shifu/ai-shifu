# Creator Brand Domain And Payments

> Lifecycle review, 2026-09-26: Brand/domain/integration implementation is present; the planned settlement-owner fields and platform-collection reporting boundary remain unimplemented in the inspected order/dashboard paths. Historical TypeScript failures are not proof of a current failure.

## Purpose / Big Picture

Let entitled course owners apply account-level branding, a verified custom
domain, an independent WeChat OAuth app, and independent learner payment
merchant credentials while preserving existing global behavior.

## Progress

- [x] 2026-12-24 06:39 UTC: Routed learner checkout by the effective domain.
      Verified domain switches, shared courses, channel selection and refunds.
- [x] 2026-12-24 05:15 UTC: Reused dashboard view permission for shared
      courses on verified domains, including runtime config and checkout.
- [ ] 2026-09-26: Implement and verify settlement-owner fields/filters for platform-domain orders using teacher-owned credentials, including exclusion from platform collection metrics. This requires a separate feature PR with order/dashboard regression coverage.
- [ ] 2026-09-26: Re-run the current cross-surface gate for that implementation; the old TypeScript environment failure is historical, not a current diagnosis.

- [x] 2026-07-12 16:06 CST: Captured the approved architecture and acceptance
      decisions in the canonical design document.
- [x] 2026-07-12 16:20 CST: Extended the SaaS unified configuration table service
      with encryption/version helpers, entitlements, and customization APIs.
- [x] 2026-07-12 16:45 CST: Connected runtime auth, TLS-gated domains, order
      snapshots, provider credentials, and version-addressed callbacks.
- [x] 2026-07-12 16:32 CST: Added the course-owner brand and payments UI.
- [x] 2026-07-12 16:52 CST: Completed focused backend and frontend validation;
      recorded unrelated dirty-worktree failures from the repository-wide gates.
- [x] 2026-07-13 20:15 CST: Added operator-facing manual entitlement editing
      for all four customization capabilities and a validated managed-OSS logo
      upload endpoint; focused backend and frontend tests passed.
- [x] 2026-07-16 17:35 CST: Recorded the reporting boundary between
      platform-domain independent-payment orders and custom-domain orders, and
      scoped the next implementation pass to platform-domain orders that use
      teacher-owned payment credentials.

## Surprises & Discoveries

- The same learner can reopen one pending order from multiple domains. A QR
  code or Stripe client secret must only resume for the same merchant.
- The repository already has `BillingEntitlement`, `BillingDomainBinding`,
  runtime logo overrides, domain verification helpers, and shared payment
  provider adapters. The implementation should extend these paths rather than
  add a tenant subsystem.
- Existing WeChat credentials are globally keyed by OpenID, so custom apps must
  scope identifiers by App ID while preserving the platform-app legacy shape.
- The installed SaaS plugin already owns `saas_user_configs(user_bid, key,
  value, is_encrypted)`. Dedicated brand/integration tables would duplicate
  that storage, so the implementation uses namespaced unified config rows.
- The pre-existing generic course upload used the courses OSS profile while
  branding URL validation accepted only the default OSS host and required a
  filename extension. A dedicated logo upload now preserves the extension and
  accepts both configured managed-storage hosts.

## Decision Log

- Decision: configuration is account-level by `creator_bid`, not course-level.
- Decision: the effective domain selects the learner payment merchant. The
  official host uses platform credentials. Keep the course owner separate
  from the payment owner and preserve the latter on each charge.
- Decision: paid product entitlements and manual grants can both unlock access.
- Decision: expiry blocks new custom payments but not historic callbacks.
- Decision: custom domains follow their account's dashboard view access.
- Decision: the two logo roles are wide and square.
- Decision: historical platform-domain orders paid through teacher-owned credentials remain
  AI-Shifu platform orders for teacher and operator order management, but their
  settlement owner is the teacher rather than the platform.
- Decision: custom-domain order dashboards should filter by the matched
  `domain_binding_bid` plus owner `creator_bid`; they are not simply "all orders
  for this teacher". The custom-domain attribution implementation is a separate
  follow-up from independent-payment reporting.

## Outcomes & Retrospective

New learner charges keep the course owner and payment account separate.
Offline provider tests exercised platform and independent checkout on the
same course. An isolated SQLite migration rehearsal preserved an existing
order on upgrade, downgrade and re-upgrade. Live merchant acceptance and
dashboard reporting remain outside this checkout change.

The feature reuses `saas_user_configs` instead of adding customization tables.
Branding is a mutable JSON row; each integration is an encrypted immutable
version plus an active pointer. Orders snapshot that version and payment create,
webhook, sync, and refund paths reopen the same credentials. The focused backend
suite passed 100 tests with one skip, and the customization UI Jest/ESLint checks
passed. At that historical run, repository-wide TypeScript and architecture checks
were blocked by then-existing markdown-flow type drift and unrelated untracked
service refactors.
The follow-up operator and logo-upload slice passed 25 backend tests and 15
frontend tests; that run again recorded the same unrelated TypeScript locale limitation.
These are historical results; the remaining reporting slice has not passed
its own current acceptance.

## Context and Orientation

Backend ownership is split between `service/billing` for entitlements and
configuration, `service/order` for learner orders and payment providers,
`service/user` for WeChat identity, and `route/config.py` for runtime config.
The creator UI lives under `src/web/src/app/admin/billing` and uses shared
billing request/types modules.

## Plan of Work

1. Add namespaced brand and versioned integration helpers on the unified SaaS
   user configuration table plus encryption support.
2. Expose entitlement-gated customization APIs and runtime summaries.
3. Snapshot learner orders and pass credential contexts through providers and
   webhook verification.
4. Scope WeChat OAuth exchange and credentials to the resolved owner app.
5. Add the admin UI, translations, and focused regression coverage.
6. Extend order management reporting for platform-domain orders that use
   teacher-owned payment integrations.

## Concrete Steps

1. Extend unified configuration helpers and add one Alembic migration without
   editing applied revisions.
2. Add a customization service and creator routes that never serialize secrets.
3. Extend runtime config with capability and readiness fields.
4. Add optional provider credential context with global fallback.
5. Resolve the domain account for checkout and WeChat credentials. Check
   access to the actual course and cancel incompatible pending attempts
   under their original credentials before starting a replacement.
6. Add focused pytest/Jest coverage, then run type, lint, harness, and boundary checks.
7. For the next order-management pass, add settlement-owner DTO fields and
   filters to learner order list/detail APIs and operator order overview, using
   `payment_integration_bid` as the first reliable indicator of teacher-owned
   payment credentials.

## Validation and Acceptance

- Entitlements gate every write and every new custom checkout.
- Site branding and checkout follow the domain account. Course usage retains
  the course owner. The platform handles checkout on its official host.
- Courses outside the domain account's dashboard view access are rejected.
- Secrets never appear in responses or logs.
- New orders snapshot the integration version; historic callbacks survive rotation.
- All four providers accept scoped credentials and retain global fallback.
- A domain without payment entitlement or an active merchant uses the
  platform. Checkout stops if a merchant is still active after entitlement
  loss or if the account has enabled independent payments without a channel.
- Platform-domain orders paid through teacher-owned credentials appear in both
  teacher order menus and operator order management, while platform collection
  metrics exclude their paid amount.

## Idempotence and Recovery

Migrations add nullable/defaulted compatibility columns. Integration updates
append versions, so a failed verification cannot replace the last active row.
Disabling an integration changes only new-payment selection. The global kill
switch leaves public callback routes active.

Apply `0f4a71a8f317` before serving domain-based checkout. Keep the payment
owner column and compatible callback handlers when rolling back after an
independent merchant has collected funds for a shared course.

## Interfaces and Dependencies

The implementation reuses SQLAlchemy, Alembic, cryptography/Fernet, existing
storage, billing entitlement/domain helpers, and payment provider adapters. It
adds `CREATOR_CUSTOMIZATION_ENABLED` and
`CREATOR_INTEGRATION_ENCRYPTION_KEY` to backend configuration.

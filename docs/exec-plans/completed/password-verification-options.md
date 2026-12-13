# Verification choices for password changes

## Purpose / Big Picture

Let signed-in users who forgot their password change it from the account menu
using an existing contact. Keep current-password verification available even
if message delivery fails. No new public login screen is in scope.

## Progress

- [x] 2026-12-13 21:17 CST: Reviewed the menu, verification dialog, reset
  transaction, session policy, localization and analytics contracts.
- [x] 2026-12-13 21:26 CST: Implemented a shared dialog and checked both
  change paths against the account open in the menu.
- [x] 2026-12-13 21:28 CST: Verified the UI, server and translations.
  Reviewed the repository checks and generated indexes for this change.

## Surprises & Discoveries

The reset endpoint supports signed-out recovery and resolves the contact at
request time. A stale menu must not change a different account's password.

## Decision Log

- Keep the existing reset API and add an optional account expectation for
  menu clients. The code still proves control of the contact.
- Keep first-time setup and current-password changes on their existing APIs.
  Only code-based changes revoke all sessions. See the
  [password specification](../../product-specs/password-login-design.md).

## Outcomes & Retrospective

The two dialogs now share one form with separate channel cooldowns. Testing
on a 375 by 667 viewport caught a below-fold submit button. The compact
contact row and spacing now fit the default form at that size.

The user service suite passed with five MySQL-specific cases skipped because
no dedicated InnoDB test database was configured. Settings, menu, tracking,
store and API Jest tests passed. A local browser check used simulated
delivery and credentials. Type checking reported the same eight errors in
four unrelated test files as the unmodified baseline.

## Context and Orientation

The shared account menu opens settings dialogs in src/web/src/components.
The Flask user routes delegate credential writes to user/password_flow.py.

## Plan of Work

Reuse the verification form for setup and reset. Allow switching methods
without carrying over proof. Check the expected account before consuming a
code. Clear local login state after confirmed recovery.

## Concrete Steps

1. Update the password contract and translations.
2. Wire the account check, endpoint definition, dialog and session cleanup.
3. Exercise both menu surfaces, channel selection and failures.

## Validation and Acceptance

Run the settings and navigation Jest suites, password service tests, web
type-check and lint, translation checks, architecture and repository harness.
Check that only successful recovery logs out the user and analytics never
contains credentials or contact data.

## Idempotence and Recovery

Reject duplicate submissions and allow a retry after failure. No migration
is needed. Deploy the API before the Web client for the account expectation.
Revert the Web change independently to restore the previous menu flow.

## Interfaces and Dependencies

Use the current SMS captcha ticket, email delivery, user store, shared
request wrapper and Umami tracking hook. Keep existing clients compatible.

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
- [x] 2026-12-13 21:48 CST: Rechecked the contact while holding the account
  lock before code consumption and tested simultaneous resets on InnoDB.
  Confirmed the login redirect no longer waits for guest registration.
- [x] 2026-12-14 06:18 CST: Unified session revocation for both methods.
  Checked concurrent sign-in and password changes on InnoDB, and confirmed
  that first-time setup and failed changes preserve existing sessions.

## Surprises & Discoveries

The reset endpoint supports signed-out recovery and resolves the contact at
request time. A stale menu must not change a different account's password.

## Decision Log

- Keep the existing reset API and add an optional account expectation for
  menu clients. The code still proves control of the contact.
- Keep first-time setup and current-password changes on their existing APIs.
  Either method of changing an existing password revokes all sessions so
  users can sign out other devices even when they know their old password.
  First-time setup preserves sessions. See the
  [password specification](../../product-specs/password-login-design.md).

## Outcomes & Retrospective

The two dialogs now share one form with separate channel cooldowns. Testing
on a 375 by 667 viewport caught a below-fold submit button. The compact
contact row and spacing now fit the default form at that size.

The user service suite passed on SQLite. The seven MySQL-specific cases
passed separately on an isolated local InnoDB database. Settings, menu, tracking,
store and API Jest tests passed. A local browser check used simulated
delivery and credentials. Type checking reported the same eight errors in
four unrelated test files as the unmodified baseline.

## Context and Orientation

The shared account menu opens settings dialogs in src/web/src/components.
The Flask user routes delegate credential writes to user/password_flow.py.

## Plan of Work

Reuse the verification form for setup and reset. Allow switching methods
without carrying over proof. Check the expected account before consuming a
code. Clear local login state after either confirmed change.

## Concrete Steps

1. Update the password contract and translations.
2. Wire the account check, endpoint definition, dialog and session cleanup.
3. Exercise both menu surfaces, channel selection and failures.

## Validation and Acceptance

From the repository root, activate the backend environment and run the
following checks. Install the Web dependencies in `src/web` first.

```bash
source .venv/bin/activate
(cd src/api && python -m pytest tests/service/user/ -q)
# Set DISPOSABLE_MYSQL_URI to an empty, dedicated InnoDB test database.
# The test fixture creates and drops tables. Enable performance_schema.
(cd src/api && TEST_SQLALCHEMY_DATABASE_URI="${DISPOSABLE_MYSQL_URI:?}" \
  python -m pytest tests/service/user/test_password_mysql_concurrency.py -q -x)
(
  cd src/web
  npm run test -- --ci --silent --maxWorkers=2 \
    src/components/auth/ src/components/settings/ \
    src/components/navigation/MainMenuModal.test.tsx src/app/login/ \
    src/lib/tracking.test.ts src/store/use-user-store.test.ts \
    src/hooks/use-auth src/hooks/use-captcha-ticket src/lib/request.test.ts src/api/
  npm run lint
  npm run type-check -- --incremental false
)
python scripts/check_translations.py
python scripts/check_translation_usage.py --fail-on-unused
python scripts/check_architecture_boundaries.py
python scripts/check_repo_harness.py
lefthook run pre-commit --all-files
```

Compare type errors with the same command on the base revision. The Jest
tests exercise session cleanup and the exact analytics payloads. In a local
test deployment, open Change password for a signed-in account with both
contacts. Check the form at 375 by 667 and at desktop width. Switch from
SMS to email to current password and back. Check that the proof is cleared
and the same sign-out notice stays visible for both methods. Submit with
each method in separate sessions and check the redirect to login. Confirm
the old sessions can no longer fetch account information. The first-time
setup dialog should have no such notice or redirect.

## Idempotence and Recovery

Reject duplicate submissions and allow a retry after failure. No migration
is needed. Deploy the API before the Web client so both methods enforce
the promised sign-out. A Web rollback alone leaves server-side revocation
in effect. Older clients will learn that their session expired on the next
authenticated request.

## Interfaces and Dependencies

Use the current SMS captcha ticket, email delivery, user store, shared
request wrapper and Umami tracking hook. Keep existing clients compatible.

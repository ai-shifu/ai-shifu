---
title: Operator User Management
status: implemented
owner_surface: shared
last_reviewed: 2026-12-13
canonical: true
---

# Operator User Management

## Context

Operators already have a course management surface under `Admin -> Operations`. This task adds a sibling user management page that lists all active users with practical search filters for operations workflows.

## Goals

- Add `User Management` under the existing `Operations` submenu.
- Keep the page layout and interaction style aligned with the existing operator course management page.
- Expose a backend operator-only list API for user records.
- Expose a backend operator-only detail API for a single user record.
- Support the following search filters:
  - user ID
  - identifier (mobile, email, or user ID keyword depending on site mode)
  - nickname
  - user status
  - user role
  - created time range
- Show the following list columns:
  - user ID
  - mobile
  - nickname
  - user status
  - user role
  - login methods
  - registration source
  - total paid amount
  - last login time
  - last learning time
  - learning courses
  - created courses
  - created time
  - updated time
- Provide a separate user detail page with:
  - basic info
  - overview metrics
  - learning course list
  - created course list

## Data Model Notes

Primary source tables:

- `user_users`
  - `user_bid`
  - `user_identify`
  - `nickname`
  - `language`
  - `state`
  - `is_creator`
  - `is_operator`
  - `deleted`
  - `created_at`
  - `updated_at`
- `user_auth_credentials`
  - `provider_name`
  - `identifier`
  - `state`
  - `deleted`
- `user_account_cancellations`
  - stable cancellation case and cancelled `user_bid`
  - operator, required reason, status, and UTC timestamps
  - privacy-safe retention snapshot and idempotency key

## Account Cancellation Contract

The first cancellation delivery is operator-only and intentionally has no
learner or teacher self-service entry. Backend policy is exposed through four
operator endpoints: preview, published-course batch transfer, subscription
renewal cancellation, and final cancellation.

- The preview is authoritative and versioned. Final cancellation rejects a
  stale preview or any remaining blocker.
- Operators cannot cancel themselves or another operator account.
- Draft-only courses are retained with their original `created_user_bid` and
  become frozen because a cancelled owner cannot authenticate. Published
  courses must first be transferred; all matching draft revisions and
  course-owned cloned voices move with them.
- Active renewal is cancelled automatically by the operator workflow before
  final confirmation. Unsettled payments remain a blocker.
- Unused available credits are forfeited without refund. Financial and credit
  ledger history remains pseudonymously attributable to the stable `user_bid`.
- Final cancellation revokes sessions, disables and de-identifies credentials,
  erases direct profile data and global profile variables, and marks the user
  row deleted with a cancellation timestamp and case identifier.
- A released phone or email can register a new account; it never reactivates
  or reconnects to the cancelled account.
- The default list remains active-only. `user_status=cancelled` selects
  cancelled accounts, while detail responses expose the cancellation time,
  reason, and responsible operator for audit.
- User Management exposes cancellation as a destructive row action for
  non-operator, active accounts. One preparation dialog collects the required
  reason, displays the impact, transfers all published courses inline when
  necessary, and cancels active subscription renewals before presenting one
  compact final confirmation. The user detail page, rather than the routine
  list columns, displays the cancellation audit fields.
- The operator UI emits the additive `operator_user_cancellation_opened`,
  `operator_user_cancellation_attempt`, and
  `operator_user_cancellation_result` Umami events. Their allowlisted payload
  contains only `surface=user_list` and, for the result, a `success|failed`
  outcome. Cancellation reasons, account identifiers, contacts, names, URLs,
  preview data, and raw errors are never tracked. A terminal result is dropped
  when the tracking transport's identity changes after the attempt, preventing
  an operator's result from being attributed to a replacement or guest identity.
- User Management provides a separate credit-deduction row action. It accepts
  positive values with at most two decimal places and requires final
  confirmation. Active spendable paid credits are deducted first, then manually
  granted credits; an insufficient eligible balance fails without a partial
  deduction. Gift/reward and reserved credits are not eligible.
- The deduction UI emits `operator_credit_deduction_attempt` and
  `operator_credit_deduction_result`. The allowlist contains only
  `surface=operator_user_management` plus `outcome=success|failed` on results;
  no user, amount, balance, reason, note, request identifier or raw error is
  collected.

## Username Account Creation Contract

Operators can create accounts that have no phone number or email address and
sign in with a username and password. This targets private or organizational
deployments where learners are provisioned centrally.

- Creation is exposed as a `Create account` action on User Management and the
  operator-only `POST /api/shifu/admin/operations/users` endpoint. Both are
  available only when `LOGIN_METHODS_ENABLED` includes `password`; the endpoint
  otherwise rejects the request with `server.user.passwordLoginDisabled`.
- A username is 3-32 characters, starts with a letter, and contains only
  ASCII lower-case letters `a-z`, digits, `.`, `_`, or `-`. Input is trimmed and
  lower-cased. Because a username never starts with a digit or contains `@`,
  it cannot be confused with a phone number or email address, so the existing
  password login field accepts all three without a separate login method.
- The initial password follows the shared password-strength rule: at least 8
  characters with an ASCII letter and a digit, and at most 72 UTF-8 bytes,
  because bcrypt ignores anything longer (`server.user.passwordTooLong`). The
  byte limit also applies to setting and changing a password. The display
  name is optional (at most 50 characters) and defaults to the username.
- A username must not match any active account's `user_identify` or any active
  credential identifier. A short named lock plus row locks serialize the check
  and the insert; a conflict returns `server.user.usernameAlreadyRegistered`
  without writes.
- The account is one `user_users` row (`user_identify` = username, registered
  state) plus a verified `username` credential and a `password` credential
  whose `subject_format` is `username`, created in one unit of work. The
  operator action is logged as `security_event=operator_password_account_created`
  with the operator and target `user_bid` only.
- The user can change the password after signing in. `UserInfo` exposes a
  `has_password` boolean; when password login is enabled and it is true, the
  account menu offers `Change password`. Username-only accounts use the
  current password with `POST /api/user/change_password`. Accounts with a
  usable contact default to code verification and can switch to the current
  password. Both methods require a new login on every device after a
  successful change. See [password options and analytics](password-login-design.md).
  The entry emits `user_menu_change_password` on click, and the
  dialog emits `user_password_change_result` with `result=success|failed`
  once per current-password request. No secrets or identifiers are tracked.
  Verification-code password reset is unavailable to username-only accounts
  because they have no contact to receive a code.
- The dialog emits `operator_user_create_dialog_viewed` once per open,
  `operator_user_create_submitted` once per single-flight request that passed
  client validation, and `operator_user_create_result` once per request with
  `result=success|failed`; failures add
  `failure_category=username_taken|invalid_input|other`. The eligible
  population is operators on deployments with password login enabled.
  Operations reporting uses the family to measure adoption and the success rate
  over 7- and 30-day periods. Usernames, display names, passwords, user IDs,
  and raw errors are never tracked, and tracking failures never affect the
  creation result.


- Keep operator admin endpoints grouped under the existing `/api/shifu/admin/operations/...` namespace for consistency with course management.
- Add a new list endpoint:
  - `GET /api/shifu/admin/operations/users`
- Add a new detail endpoint:
  - `GET /api/shifu/admin/operations/users/{user_bid}/detail`
- Implement the query in `src/api/flaskr/service/shifu/admin.py` to reuse the existing operator permission guard style.
- Default behavior:
  - only include `deleted = 0` users
  - paginate via `PageNationDTO`
  - sort by `created_at desc`, then `id desc`
- Filter behavior:
  - `user_bid`: exact match
  - `identifier`: partial match against resolved phone/email/user ID fields
  - `nickname`: partial match
  - `user_status`: exact match on canonical state value
  - `user_role`: one of `regular`, `creator`, `learner`, `operator`
  - `start_time` / `end_time`: created time range
- Response item should contain raw, UI-friendly values rather than already translated labels so the frontend can own display copy.

## Frontend Plan

- Add a new route: `src/web/src/app/admin/operations/users/page.tsx`
- Add a user detail route: `src/web/src/app/admin/operations/users/[user_bid]/page.tsx`
- Add a small adjacent type file for payload shapes.
- Reuse the same page composition patterns as the operator course page:
  - search card
  - table card
  - pagination
  - error/loading/empty states
  - operator access guard
- Add the submenu entry under `Operations`.
- Use a dedicated i18n namespace `module.operationsUser`.
- Render course-list columns as compact summaries in-table and show the full
  course list in a dialog to keep the main table readable.

## Role Display Rules

To keep the page simple and the column singular, display one resolved role label:

- `operator` when `is_operator = 1`
- else `creator` when `is_creator = 1`
- else `learner` when the user has learning, purchase, or permission records
- else `regular`

Filter semantics follow the same resolved role rules.

## Login Methods Display Rules

- Use unique provider names from `user_auth_credentials`.
- If credentials are absent, infer a fallback login method from `user_identify`:
  - digits only -> `phone`
  - contains `@` -> `email`
- Return a string array so the frontend can render localized joined labels.

## Verification Plan

- Backend:
  - focused pytest for operator user listing query and route permission/filter behavior
- Frontend:
  - focused page test for list rendering, filters, and operator redirect
  - focused detail page test for user detail rendering and course list interactions
  - existing admin menu/layout test update for the new submenu entry
- Broad checks after implementation:
  - `cd src/api && pytest -q`
  - `cd src/api && pytest tests/service/shifu/test_admin_users.py -q`
  - `cd src/web && npm run test -- src/app/admin/operations/users/page.test.tsx src/app/admin/layout.test.tsx`
  - `cd src/web && npm run type-check && npm run lint`

# Conditional CAPTCHA for password changes

## Purpose / Big Picture

Let a signed-in user changing an existing password request a text message
without solving an image challenge on every visit. Keep the public login,
first-time password setup and email paths unchanged.

## Progress

- [x] 2026-12-14 08:40 CST: Inspected the shared SMS route, credentials,
  provider, verification cache, password form and tracking contract.
- [x] 2026-12-14 08:44 CST: Added the authenticated route, account limits,
  conditional CAPTCHA and tracking outcome.
- [x] 2026-12-14 08:49 CST: Verified throttling, retries, password changes
  with a previously sent code, and unchanged sign-in and setup flows.
- [x] 2026-12-14 09:03 CST: Verified that a concurrent account cancellation
  blocks issuance and the sender cannot recreate erased phone records.

## Surprises & Discoveries

The public SMS sender accepts an arbitrary destination. A profile can expose
a numeric account identifier even if no verified phone credential exists.
Concurrent requests could previously both read the same ticket before
deletion. Only the caller that deletes the live ticket can now use it.

## Decision Log

- Use a separate authenticated route. Compare both menu values against
  the account and dispatch only to its verified phone.
- Reuse the SMS provider, IP and phone limits, and single-use CAPTCHA tickets.
  See the [product contract](../../product-specs/password-login-design.md)
  for eligibility, quotas and event semantics.
- Lock the account and phone before the verification code. Commit the record
  under the account lock to serialize with cancellation. Only the code lock
  stays held during the SMS provider call.

## Outcomes & Retrospective

The password dialog sent directly and displayed the conditional challenge
at 375 by 667 in a local Chromium fixture. The challenge left the resend
timer idle. A retry with a valid ticket started the timer. The backend and
Web suites below passed using simulated SMS delivery. The separate Web type
check reported the same eight issues as the baseline in unrelated tests.

## Context and Orientation

The Flask user routes call the user service. PasswordModal is shared between
both signed-in menus. The API client unwraps successful business responses.

## Plan of Work

Check identity before spending the account allowance. Defer the challenge
in the dialog until the server requests one. Distinguish a challenge from
a successful send in both the UI and tracking.

## Concrete Steps

1. Implement the authenticated send policy and exercise the existing sender.
2. Add the endpoint to the Web client, update the dialog and test retries.
3. Check the product specification, generated indexes and repository gates.

## Validation and Acceptance

Run these commands from the repository root.

```bash
source .venv/bin/activate
(cd src/api && python -m pytest tests/service/user/ -q)
# Use an empty disposable MySQL database with performance_schema enabled.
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
python scripts/check_repo_harness.py
python scripts/check_architecture_boundaries.py
lefthook run pre-commit --all-files
```

Check a normal send, a challenge without a countdown, a verified retry and a blocked send.
Use simulated delivery only. Check that public SMS still requires a ticket.

## Idempotence and Recovery

Deploy the API first. Existing clients can continue to call the public SMS
route with their ticket. Roll back the Web change first if needed.

## Interfaces and Dependencies

Reuse the user repository, verification cache, phone provider, shared
request wrapper, CAPTCHA hook and password verification events.

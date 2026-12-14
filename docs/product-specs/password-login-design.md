---
title: Password Login Feature Design
status: implemented
owner_surface: shared
last_reviewed: 2026-12-14
canonical: true
---

# Password Login Feature Design

## 1. Overview

Add password login capability to AI-Shifu, allowing users to log in via **phone + password** or **email + password**.

### 1.1 User Scenarios

| Scenario | Flow |
|----------|------|
| New user registration (phone) | Enter phone → Get verification code → Verify → Set password → Done |
| New user registration (email) | Enter email → Get verification code → Verify → Set password → Done |
| Existing user sets password | Logged in → Account settings → Set password |
| Password login | Enter phone/email + password → Login |
| Forgot password | Sign in using an available login method → Account menu → Change password → Verify by code |
| Change password | Verify by code or current password → Enter and confirm the new password |

The learner and admin menus offer Change password to signed-in accounts
with a password when password login is enabled. Default to SMS for a usable
phone, otherwise email. Offer a choice when both contacts are available.
Use read-only account contacts. Ask for an image challenge on repeated
password-change SMS requests only when the server requires it.
Switching channels clears verification input. Users can switch to their
current password and back. Without a usable contact only the current
password is available. First-time setup still uses Set password.

For either verification method, warn before submission that every device,
including this one, will need to sign in again. After a successful change,
clear the local session and return to login, even if another tab already
cleared the token or registered a guest. Preserve a new authenticated login
in another tab and skip the redirect in that case. First-time setup keeps
existing sessions. The login screen has no separate recovery form.

### 1.2 Password and session consistency

Password login resolves the current canonical identifier or a current phone/email
credential. The identifier stored on a password credential does not become an
additional login alias. Login verifies the effective account password (the oldest
active password credential), then confirms the same active account, credential
and verified bcrypt-hash version under the account lock in the token-persistence
transaction. A committed intervening password write invalidates that evidence.

Ordinary password changes compare the verified old hash with a freshly locked
credential before writing, so a concurrent change cannot be silently overwritten.
Verification-code recovery updates the same effective account password,
including when another linked contact is used for recovery. Both methods
write the new password and revoke every session in one unit of work. Session
cache entries, refresh markers and attribution are evicted only after the
outer transaction commits. Rollback retains the original password and sessions.

Session issuance uses the same account lock as password writes. A session saved
before either change commits is revoked by that change. Stale password evidence
cannot issue a session afterward. Other authentication methods remain authorized
by their own existing rules. Cache eviction is best-effort. Durable session rows
remain authoritative even if eviction fails or an earlier login's delayed cache
callback runs after a change. Verification-code consumption and attempt limits
retain their existing fail-closed behavior.

### 1.3 Password change analytics

The product team compares the last seven days of code delivery and completed
changes by method to decide whether the default channel works and whether
people need the password fallback. In the learner and admin account menus,
count raw requests from signed-in users with passwords, including teachers
in preview when using their own accounts. Exclude guests, initial setup,
disabled password login, local validation failures and blocked duplicates.
The central tracking policy still applies to excluded identities and traffic.

- `user_password_verification_attempt` fires once just before each accepted
  send-code or change request. A retry with a CAPTCHA ticket starts a new
  attempt after image verification. Loading an image or failing the image
  check alone does not count as a send request.
- `user_password_verification_result` fires once at request settlement,
  before local session cleanup for either change method. A successful change
  measures API success only. Returning to login generates no second change
  event and requires no payload change. Drop late results after an analytics
  identity change. Each retry is a new attempt. A pending
  request blocks repeat clicks. Opening, closing or switching without a
  request contributes no attempts.
- The flat payload contains only low-cardinality non-personal enums.
  `action` is `send_code` or `change_password`. `method` is `phone`, `email`,
  `fallback` (current password with a code option) or `current_password`
  (no contact). Only results add `result` of `success` or `failed`.
  For `phone` and `send_code`, the additional result `captcha_required`
  means the server requested an image challenge and sent no message.
  The product team tracks its share of phone send results over seven days
  to decide whether to adjust the challenge threshold. Exclude that result
  from the denominator for send success. Existing events and historical
  counts are unchanged. No ticket, contact or risk counter is recorded.
- Report successes divided by terminal results by action and method, plus
  fallback change attempts divided by all change attempts with a code option.
  No identifiers, joins or exact click-to-result conversion. Counts are
  best effort. Tests cover timing, duplicate clicks, exact fields, failure
  isolation and exclusions.
- Additive events only. Preserve `user_menu_change_password` on menu entry
  and `user_password_change_result` with only `result` for current-password
  changes. Do not combine legacy and new counts or backfill historical data.

### 1.4 Sending an SMS to change an existing password

The authenticated change dialog requests delivery without preloading an
image. The server requires a registered account with a password and selects
its verified phone credential. The account ID and normalized phone displayed
by the menu must still match. Lock the account and contact before the code
lock, recheck ownership and commit the verification record before releasing
the database locks. Account cancellation and SMS issuance therefore share
the same account lock. Delivery happens outside the transaction. A stale
menu, a guest or a numeric username alone cannot select a destination.

Each account can make five send attempts in a rolling hour across devices.
Two can proceed without a CAPTCHA. Later attempts require a single-use
ticket. A challenge response alone consumes no allowance, changes no SMS
code and starts no countdown. Once admitted to the provider, an attempt
counts even if ticket validation, the phone cooldown, the IP limit or
delivery fails. Each slot recovers one hour after use. Use shared Redis
when configured and reject sends on a quota-store error. Without Redis the
account limit applies within the local process.

The existing phone and IP limits still apply. A ticket does not override
them. Public Web sign-in and initial password setup still use the public
SMS sender with a CAPTCHA. Email, current-password verification, password
strength checks and session revocation are unchanged.

## 2. Existing Architecture Analysis

### 2.1 Authentication Provider Pattern

The project uses a factory pattern to manage authentication methods:

- **Base class**: `src/api/flaskr/service/user/auth/base.py` → `AuthProvider`
- **Factory**: `src/api/flaskr/service/user/auth/factory.py` → `register_provider()` / `get_provider()`
- **Existing Providers**:
  - `phone` — Phone verification code login
  - `email` — Email verification code login (frontend marked as Coming Soon)
  - `google` — Google OAuth 2.0

### 2.2 Data Model

**`user_auth_credentials` table** (`AuthCredential` model):

| Field | Type | Description |
|-------|------|-------------|
| credential_bid | VARCHAR(32) | Business ID |
| user_bid | VARCHAR(32) | Associated user |
| provider_name | VARCHAR(255) | Auth provider (phone/email/google/**password**) |
| subject_id | VARCHAR(255) | Subject ID |
| subject_format | VARCHAR(255) | Subject format |
| identifier | VARCHAR(255) | Identifier (phone/email) |
| raw_profile | TEXT | Metadata JSON |
| password_hash | VARCHAR(255) | bcrypt password hash |
| state | INT | State (1201=unverified, 1202=verified) |

### 2.3 Frontend Structure

- Login page: `src/web/src/app/login/page.tsx`
- Auth components: `src/web/src/components/auth/`
- Environment config: `src/web/src/config/environment.ts` → `loginMethodsEnabled`
- API layer: `src/web/src/api/endpoint-definitions.ts`

## 3. Technical Design

### 3.1 Database

**Approach: Use existing `AuthCredential` table with dedicated `password_hash` column**

New password credential record:
```
provider_name = "password"
identifier = "phone number" or "email"
subject_id = phone/email (same as identifier)
subject_format = "phone" or "email"
password_hash = "$2b$12$..."
state = 1202 (verified)
```

### 3.2 Backend New Files

#### `src/api/flaskr/service/user/password_utils.py`

Password utility functions:
- `hash_password(plain_text: str) -> str` — bcrypt hash, cost factor=12
- `verify_password(plain_text: str, hashed: str) -> bool` — Verify password
- `validate_password_strength(password: str) -> tuple[bool, str]` — Password strength check
  - Rules: minimum 8 characters, must contain letters and digits

#### `src/api/flaskr/service/user/auth/providers/password.py`

`PasswordAuthProvider` class:
- `provider_name = "password"`
- `supports_challenge = False`
- `verify(app, request)` — Find password credential from `AuthCredential`, verify hash

### 3.3 Backend API Endpoints

Added in `src/api/flaskr/route/user.py`:

| Endpoint | Method | Auth | Description |
|----------|--------|------|-------------|
| `/user/set_password` | POST | Token required | Set password for logged-in user (first time only) |
| `/user/send_password_sms_code` | POST | Token required | Send to the verified account phone or request a CAPTCHA |
| `/user/login_password` | POST | None | Login with phone/email + password |
| `/user/reset_password` | POST | Token required with `expected_user_id` | Verify a code, reset the password and revoke all sessions |
| `/user/change_password` | POST | Token required | Verify the old password, change it and revoke all sessions |

#### Endpoint Details

**POST /user/set_password**
```json
// Request (requires login token)
{ "identifier": "user@example.com", "code": "1234", "new_password": "newPassword123" }
// Response
{ "code": 0, "msg": "success" }
```
- User must be logged in (valid token required)
- Rejects if the user already has a password
- Identifier taken from user's phone or email credential

**POST /user/login_password**
```json
// Request
{ "identifier": "13800138000", "password": "myPassword123" }
// Response
{ "code": 0, "data": { "token": "...", "user_info": {...} } }
```

**POST /user/send_password_sms_code**

The request requires `expected_user_id` and `expected_mobile` as assertions.
It accepts an optional `language` and a `captcha_ticket` on retry. A successful
business response contains one of the following data objects.

- `{"captcha_required": false, "expire_in": 300}` indicates the sender
  accepted the SMS. The expiry follows the SMS configuration.
- `{"captcha_required": true}` asks the user to solve the image challenge
  and request delivery again. The client never resubmits automatically.

Deploy the API before the Web client. Older clients continue to use
`/user/send_sms_code` with the existing ticket requirement.

**POST /user/reset_password**
```json
// Request
{ "identifier": "user@example.com", "code": "1234", "new_password": "newPassword123" }
// Response
{ "code": 0, "msg": "success" }
```

For both change and reset the menu sends the signed-in user's
`expected_user_id` when available. Reset from the menu requires this ID.
When present it must match the authenticated session. On reset the service
locks the account and verifies current contact ownership before consuming
the code. It holds these locks through the password update and session
revocation. Omitting the field
preserves older clients and signed-out recovery. Verification is still
required.

**POST /user/change_password**
```json
// Request (requires login token)
{ "old_password": "oldPass123", "new_password": "newPass456" }
// Response
{ "code": 0, "msg": "success" }
```

### 3.4 Frontend Changes

#### New: `src/web/src/components/auth/PasswordLogin.tsx`

- **Login mode**: Phone/email input + password input + login button
- Password show/hide toggle
- Terms acceptance checkbox

#### Modified: `src/web/src/app/login/page.tsx`

- `LoginMethod` type includes `'password'`
- `renderLoginContent` renders `PasswordLogin` component

#### Modified: `src/web/src/config/environment.ts`

- `loginMethodsEnabled` supports `'password'` option

#### Modified: `src/web/src/api/endpoint-definitions.ts`

New API functions:
- `loginPassword(identifier, password)`
- `setPassword({ identifier, code, new_password })`
- `sendPasswordSmsCode({ expected_user_id, expected_mobile, language, captcha_ticket? })`
- `resetPassword({ identifier, code, new_password, expected_user_id })`
- `changePassword({ old_password, new_password, expected_user_id })`

### 3.5 Security

| Item | Approach |
|------|----------|
| Password storage | bcrypt, cost factor 12 |
| Password strength | ≥8 chars, must contain letters + digits |
| Brute force protection | Rate limiting after 5 failed attempts (future iteration) |
| Transport security | HTTPS (existing) |

> Note: Brute force protection (rate limiting/account lockout) is planned for a future iteration.

## 4. Out of Scope

- ❌ No changes to existing phone/email/google providers
- ❌ No changes to existing auth middleware (token validation unchanged)
- ❌ No login rate limiting/account lockout in first version

## 5. Dependencies

- Python: `bcrypt` package (added to requirements.txt)
- Frontend: No new dependencies

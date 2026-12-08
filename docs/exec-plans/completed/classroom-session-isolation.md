# Clear stale classroom sessions

## Purpose / Big Picture

When another tab changes the browser session, remove classroom material belonging to the previous learner and reload the route under the current session.

## Progress

- [x] 2026-12-08 05:00 UTC: Traced classroom rendering, guest bootstrap, profile loading and request recovery.
- [x] 2026-12-08 05:00 UTC: Added route-level session checks and guarded stale authentication results.
- [x] 2026-12-08 05:00 UTC: Verified the session regressions with synthetic browser events and authentication fixtures.

## Surprises & Discoveries

Same-tab expiry can start guest registration and close the classroom before sign-in navigation is ready. A stale auth error after a credential is cleared can also leave the admin layout using the previous user profile.

The classroom can render before the user store initializes. A page restored from the back-forward cache also needs to read the current credential directly. PDF preparation owns print-only DOM and can be pending when the browser session changes.

## Decision Log

Bind the classroom to the stored credential at mount. Track credential writes made by the mounted tab so guest bootstrap, guest recovery and guest sign-in retain their existing flow. A registered credential replacement or removal also invalidates the classroom. Check the credential on cross-tab storage signals, foregrounding, page restoration and native printing. Unmount the classroom and clear its lesson cache before reloading. When same-tab auth recovery will navigate to sign-in, close the classroom and clear its cache while the request handler finishes that navigation. On stale auth errors for a cleared credential, clear the cached sign-in state so protected layouts can redirect. Preserve a replacement credential. Keep the boundary above lesson routing so the same session can reuse the cache across lessons. Release the cache when leaving the classroom.

The classroom remembers the expired session's lesson in the current browser tab, with OAuth parameters removed from the return path. Returning to that lesson before completing sign-in starts the same sign-in flow again. Successful sign-in clears the pending return in that tab.

### Classroom sign-in recovery analytics

This event follows the [frontend product analytics contract](../../references/frontend-product-analytics.md).

- Business question and consumer — Product owners can compare whether learners more often re-enter an expired classroom by browser Back or by a fresh load when deciding whether to improve the sign-in recovery flow.
- Metric — Count observed continuation redirects per week, grouped by trigger. The count unit is one document that resumes sign-in. No denominator, user join, or sign-in completion rate is implied. Delivery is best-effort during full-page navigation.
- Event — `learner_classroom_sign_in_resumed` on the classroom surface. Emit immediately before the recovery redirect after matching a pending registered-session expiry to the current classroom URL.
- Population — Include registered learner expirations only. Exclude initial sign-in redirects, ordinary guest sessions, teacher preview, unrelated routes, and already-completed recovery. Apply the shared analytics exclusion policy and keep verification traffic outside production Umami.
- Deduplication — Allow one continuation redirect per mounted classroom document. A fresh classroom document can count separately while its tab still has pending recovery.
- Compatibility — Additive event with no existing consumer migration or backfill.
- Verification — Exercise both browser entry paths and check the exact enum-only payload, navigation after tracking failure, duplicate restoration signals, and eligibility after sign-in.

| Field | Type | Allowed values | Cardinality | Privacy class | Purpose |
| --- | --- | --- | --- | --- | --- |
| `trigger` | string | `classroom_entry`, `history_restore` | 2 | Non-personal | Distinguish fresh-load and cached Back navigation |

## Outcomes & Retrospective

Four new request and user-store regressions failed against the original code. The classroom fixtures exercise session signals, guest continuity, account departure, page restoration, native printing and route-level cache lifetime. The print regression holds an in-progress preparation until the session changes, then checks that its view and title are restored before reload.

Review regression tests confirmed that pending guest registration triggered a premature classroom reload and that all three supported auth error codes left the cleared admin session signed in. The fixes let sign-in navigation finish, retire the old profile after credential removal, and preserve a replacement session. Follow-up regressions covered Back, a fresh classroom document, and completion of sign-in. An isolated Chrome run with sample authentication verified that Back from a cached page and refresh during pending guest registration both reopen sign-in and return to the same lesson after successful form submission.

## Context and Orientation

The classroom route layout wraps the learner conversation and print actions. The shared token store owns persistence, and the user store owns guest registration and profile initialization. The request layer can initiate guest recovery when a current session expires.

## Plan of Work

Cover session replacement and removal in the classroom. Give asynchronous profile and guest results a current-session check before they update state or recover authentication.

## Concrete Steps

Run the classroom boundary, print, sign-in, user store and request tests. Run frontend type checking, lint and repository checks.

## Validation and Acceptance

A learner transcript disappears on external session replacement or removal, including restoration from the page cache. Pending print work ends during classroom unmount. Empty credentials supersede pending authenticated profile requests. A completed sign-in wins over pending guest registration. Initial same-tab guest registration and sign-in keep their supported continuation. Registered classroom expiry clears the transcript while the existing sign-in flow completes with the lesson as its return destination. The admin layout can redirect after an auth error for a cleared credential.

## Idempotence and Recovery

The boundary dismisses the classroom and requests one reload unless same-tab recovery owns navigation to sign-in. Reopening the route reads the current stored credential. No persistent data is migrated.

## Interfaces and Dependencies

The boundary listens to existing browser lifecycle events and same-tab writes from the token helper. The lesson run content store provides the existing cache reset.

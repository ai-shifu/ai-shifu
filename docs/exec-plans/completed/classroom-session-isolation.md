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

The automatic reset restores the existing session boundary. It is an authorization safeguard and produces no new product event. Existing identity tracking applies to the current session once its operation succeeds.

## Outcomes & Retrospective

Four new request and user-store regressions failed against the original code. The classroom fixtures exercise session signals, guest continuity, account departure, page restoration, native printing and route-level cache lifetime. The print regression holds an in-progress preparation until the session changes, then checks that its view and title are restored before reload.

Review regression tests confirmed that pending guest registration triggered a premature classroom reload and that all three supported auth error codes left the cleared admin session signed in. The fixes let sign-in navigation finish, retire the old profile after credential removal, and preserve a replacement session.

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

# Course MCP and native host authorization

## Purpose / Big Picture

A teacher can connect the AI-Shifu WorkBuddy expert, authorize once, find or create a course, and continue editing it. B1 uses native OAuth and MCP to package the existing course workflow for WorkBuddy review. Course creation and import follow the standalone CLI stages. Independent CLI callers continue to use REST and device authorization.

## Progress

- [x] Implement the course tools, OAuth and the consent page.
- [x] Verify OAuth and CLI readback locally.
- [x] 2026-12-01 14:51 CST: Verify OAuth discovery and the authorization page on the shared development site.
- [x] 2026-12-01 17:24 CST: Verify the desktop callback, complete OAuth and discover course tools in WorkBuddy on the development site.
- [x] 2026-12-01 19:03 CST: Verify CLI-style import from WorkBuddy on the development site, open the preview, and verify both lesson bodies on the single unpublished draft.
- [x] 2026-12-04 CST: Confirm the development database has no receipt table and remains on an earlier revision. Remove the two experimental bulk tools and their schema changes.
- [ ] Read the development-site draft with the independent CLI after authorizing a development-site CLI profile.
- [x] 2026-12-28 06:50 UTC: Verify long-lived Doubao registration, expiring user grants and both pilot migration paths in local API tests.
- [ ] As of 2026-12-28 06:50 UTC, obtain the exact Doubao callbacks and complete target-site acceptance with an isolated teacher account.

## Surprises & Discoveries

The development site serves the frontend and API behind a shared web entry point. Metadata links under the API path work through that entry point. WorkBuddy generates callback URLs at runtime.

WorkBuddy Desktop 5.11.3 loads the local expert and discovers OAuth successfully, but uses a native callback for the custom MCP connection. The development API rejected that callback during registration with `invalid_redirect_uri`, before the browser opened. The WorkBuddy HTTPS callback host list covers a separate cloud flow.

The original MCP bulk import failed on the development database because its receipt table was missing. The migration chain also includes removing a course column still read by other environments sharing that database. The revised B1 authoring path uses the deployed course tools that work with the existing schema.

A pilot registered through the ordinary callback list keeps that policy until it registers again. Moving the callback before the new registration would cut off active users.

## Decision Log

- Use the published WorkBuddy client names and callback domains when explicitly enabled. Bind each grant to the exact URI presented during registration.
- Accept a WorkBuddy desktop MCP deep link only when the exact URI is configured for the site. Do not use the HTTPS host allowlist for this scheme.
- Use a site-specific resource identifier. Expose the individual course operations with the same per-operation write boundaries as the CLI and use the existing SQL schema. The WorkBuddy package coordinates these operations in order.
- Require MCP lesson writes to supply the observed content revision. Check it against the current row under the course write lock, including when the newer content was saved by the same account. Course settings patches compare their baseline again after moderation. The existing web and CLI callers use their current save rules.
- Perform the MCP text moderation checks before locking the course. A failed or stale write leaves the course draft intact, and a new outline and its optional body persist together.
- Expire ordinary and WorkBuddy OAuth client registrations 30 days after their most recent registration or valid authorization request. Limit the site to 120 new Redis-backed registrations per hour. Allow browser discovery and token requests only for the site's configured origins.
- Keep [Doubao public client IDs](https://open.doubao.com/document/plugin-docs-center/02-mcp/01-mcp-server/integration-and-development-spec) valid across idle periods. Derive each ID from the site resource and exact requested callback set. Client names are untrusted and do not create permanent Redis records. User consent, creator permissions, scope checks, revocation and all grant lifetimes remain the same.

## Outcomes & Retrospective

Automated checks cover permissions, discovery, draft creation and readback, and OAuth revocation. The cross-client test passed with the receipt table absent from the test database. WorkBuddy desktop authorization, course listing, draft creation, revision-aware lesson updates, and preview access passed on the development site. Course `106f54442d2c42aa97a85da1058d7f7a` had one chapter, two verified lesson bodies, and no published version. The receipt table was absent.

Local API tests verified that a Doubao client ID survives the ordinary registration lifetime while expired user grants fail. Both a dedicated replacement callback and temporary overlap allowed pilots to reauthorize before retiring the original entry. Actual Doubao registration, browser return and course operations on the target site remain unverified.

## Context and Orientation

Course tools live in `src/api/flaskr/service/shifu/mcp/` and call the existing authoring services. The web browser opens the consent page at `/login/mcp`. The deployment uses a shared Redis grant store.

## Plan of Work

Deploy both API and Web on the development branch, verify ingress and metadata, then connect with WorkBuddy and exercise course authoring.

## Concrete Steps

1. Set `MCP_PUBLIC_ORIGIN` to the HTTPS origin serving both the API and the web consent page. Configure exact callbacks in `MCP_OAUTH_REDIRECT_URIS` or allow WorkBuddy-generated HTTPS callbacks through `MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS`. Both callback settings default to empty. If a client uses a browser Origin, configure its exact HTTPS origin in `MCP_ALLOWED_ORIGINS`.
2. Configure the site's shared Redis and course database. Use the existing course and outline operations for the B1 acceptance run.
3. Follow the resource metadata URL from the unauthenticated `/api/mcp` challenge and verify OAuth discovery. Configure WorkBuddy to use the HTTPS MCP endpoint.
4. For the local expert whose MCP server key is `ai-shifu`, add `workbuddy://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback` to the development API service's `MCP_OAUTH_REDIRECT_URIS`. Keep the WorkBuddy cloud HTTPS settings if that flow is also needed.

### Doubao rollout

**First installation.** Obtain the exact HTTPS callbacks from Doubao. Set `MCP_OAUTH_DOUBAO_REDIRECT_URIS` to those comma-separated values only. It defaults to empty. Reserve these callbacks for Doubao and keep them separate from the ordinary and WorkBuddy allowlists. A registration may request one to eight of these callbacks. Mixed registrations fail. Adding callbacks does not expand an existing ID.

**Existing pilot on the ordinary allowlist.** A saved ordinary client ID keeps its original policy and expiration. Removing its callback immediately blocks new authorizations with that callback, refresh and access for the affected grants. Migrate before removing anything.

1. Keep the pilot's current entry in `MCP_OAUTH_REDIRECT_URIS`. Prefer a new dedicated HTTPS callback for Doubao. If the exact same callback must be reused, first confirm that no other client depends on it. List it in both settings only during migration. New registrations for that address use the Doubao policy immediately.
2. Have each pilot installation register again, store the new client ID and obtain fresh user consent. Reauthorizing with the saved ID alone leaves the installation on the ordinary policy. Verify course access and refresh with the new client and check that other clients still work. If registration cannot be repeated, leave the ordinary entry in place and coordinate the cutover with Doubao.
3. Once every affected pilot has switched, remove only the obsolete ordinary entry. Verify that the new authorization still works and the old ID and grants no longer work with the retired callback. Never add a fallback between the policies.

Verify the configured site's discovery response, public client registration (authentication method `none`), PKCE S256, the exact MCP `resource` on authorization, token exchange and refresh, and the browser return flow in Doubao. Use an isolated teacher account with sample activity and sufficient credits. List courses, read learning data, create and read back an unpublished draft, then verify revocation. Confirm these steps on the target site before submitting to the store.

## Validation and Acceptance

Run `tests/service/shifu/test_course_mcp.py` from the API checkout. The cross-client test runs a stepped MCP import and an independent CLI import against a schema without the receipt table. In WorkBuddy, cancel the first attempt, connect again, list courses, create a two-lesson draft, inspect its preview and read both lessons in the independent CLI. Interrupt between steps, read the draft and resume using its course BID. Check refresh, revocation and access as an unrelated account.

## Idempotence and Recovery

Each successful CLI-style write persists before the next step. After a later failure, use the course BID and read the draft before resuming. After an uncertain create response, resolve the course before attempting another create. Grant handles live in the site's existing Redis, and clearing that store requires reconnection. Clear all three callback allowlists to disable MCP access.

## Interfaces and Dependencies

The resource uses Streamable HTTP at `/api/mcp`, OAuth discovery with PKCE and the existing creator permission checks. The development deployment requires HTTPS ingress, shared Redis, the course database and Web frontend.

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
- [x] 2026-12-28 07:46 UTC: Verify reauthorization after a year of inactivity with the same signed client ID on HTTPS, loopback, WorkBuddy cloud and desktop. Exercise old and new API instances against an isolated shared store.
- [x] 2026-12-28 08:27 UTC: Verify shared HTTPS host rules, dynamic IPv4 and IPv6 loopback ports, exact callback binding and removal during consent.
- [x] 2026-12-28 09:51 UTC: Consolidate callback configuration into exact URI and shared host lists. Verify fixed ports, independent IPv4 and IPv6 rules, and upgrades from desktop and cloud callbacks.
- [x] 2026-12-28 10:56 UTC: Verify that removing the timeout on one legacy registration leaves other registrations and grants unchanged in an isolated store.
- [ ] At rollout, remove the timeout from the verified legacy registration, then check the saved WorkBuddy connection and a fresh OAuth client on the target site.

## Surprises & Discoveries

The development site serves the frontend and API behind a shared web entry point. Metadata links under the API path work through that entry point. WorkBuddy generates callback URLs at runtime.

WorkBuddy Desktop 5.11.3 loads the local expert and discovers OAuth successfully, but uses a native callback for the custom MCP connection. The development API rejected that callback during registration with `invalid_redirect_uri`, before the browser opened. The cloud flow uses HTTPS callbacks on the shared host list.

The original MCP bulk import failed on the development database because its receipt table was missing. The migration chain also includes removing a course column still read by other environments sharing that database. The revised B1 authoring path uses the deployed course tools that work with the existing schema.

An older installation can keep its client ID longer than the previous Redis registration lifetime. Even an installation with no recent activity needs its registration preserved before the entry expires.

## Decision Log

- Use one shared host list for HTTPS domains and HTTP loopback literals across all clients. Bind each grant to an exact URI presented during registration.
- Accept a WorkBuddy desktop MCP deep link only when the exact URI is configured for the site. Do not use the HTTPS host allowlist for this scheme.
- Use a site-specific resource identifier. Expose the individual course operations with the same per-operation write boundaries as the CLI and use the existing SQL schema. The WorkBuddy package coordinates these operations in order.
- Require MCP lesson writes to supply the observed content revision. Check it against the current row under the course write lock, including when the newer content was saved by the same account. Course settings patches compare their baseline again after moderation. The existing web and CLI callers use their current save rules.
- Perform the MCP text moderation checks before locking the course. A failed or stale write leaves the course draft intact, and a new outline and its optional body persist together.
- Give every approved public client a non-expiring ID. Sign the client identity and exact callback digests for this resource using the existing application key. Check the current allowlist again on authorization, consent, token exchange, refresh and access. User grants have their original expiry and revocation rules.
- Keep a temporary Redis copy for old replicas and the existing registration budget of 120 new entries per hour. New replicas can authorize a signed ID without the copy. Only previously issued opaque IDs need permanent registration records. Keep browser discovery and token requests limited to the site's configured origins.

## Outcomes & Retrospective

Automated checks cover permissions, discovery, draft creation and readback, and OAuth revocation. The cross-client test passed with the receipt table absent from the test database. WorkBuddy desktop authorization, course listing, draft creation, revision-aware lesson updates, and preview access passed on the development site. Course `106f54442d2c42aa97a85da1058d7f7a` had one chapter, two verified lesson bodies, and no published version. The receipt table was absent.

Local tests verified that the old API's WorkBuddy grants can be used and refreshed by the new API. A previous API instance could also authorize a new client using the temporary registration copy. When a new, old and new replica handled identical registrations in turn, the new replica returned the original signed ID and both grants refreshed. Live rollout remains pending.

## Context and Orientation

Course tools live in `src/api/flaskr/service/shifu/mcp/` and call the existing authoring services. The web browser opens the consent page at `/login/mcp`. The deployment uses a shared Redis grant store.

## Plan of Work

Deploy both API and Web on the development branch, verify ingress and metadata, then connect with WorkBuddy and exercise course authoring.

## Concrete Steps

1. Set `MCP_PUBLIC_ORIGIN` to the HTTPS origin serving both the API and the web consent page. Choose the narrowest applicable callback settings below. If a client uses a browser Origin, configure its exact HTTPS origin in `MCP_ALLOWED_ORIGINS`.
2. Configure the site's shared Redis and course database. Use the existing course and outline operations for the B1 acceptance run.
3. Follow the resource metadata URL from the unauthenticated `/api/mcp` challenge and verify OAuth discovery. Configure WorkBuddy to use the HTTPS MCP endpoint.
4. For the local expert whose MCP server key is `ai-shifu`, add `workbuddy://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback` to the development API service's `MCP_OAUTH_REDIRECT_URIS`. If the cloud flow is also needed, configure its approved HTTPS callbacks separately in the shared rules below.

### Callback settings

Both lists default to empty and accept comma-separated values. A match in either list is sufficient. Start with exact URIs when the callback is known.

- `MCP_OAUTH_REDIRECT_URIS` accepts exact HTTPS URLs, fixed HTTP loopback URLs such as `http://127.0.0.1:43101/cb` and existing WorkBuddy desktop deep links.
- `MCP_OAUTH_REDIRECT_HOSTS=login.example.org,*.apps.example.org` allows HTTPS callbacks for any client on the named host and on subdomains of `apps.example.org` at any depth. The wildcard excludes `apps.example.org` itself. Use only the default HTTPS port (omitted or 443). Trust every path on each allowed host before enabling it.
- For dynamic HTTP loopback ports, add `127.0.0.1`, `[::1]` or both to the same host list. For example, `MCP_OAUTH_REDIRECT_HOSTS=login.example.org,127.0.0.1,[::1]` enables one HTTPS host and both loopback addresses. Each literal enables only its own address, with an explicit port from 1 to 65535. Choose the port before registering. This does not allow HTTP on `localhost` or the LAN.

Registration checks every supplied URI. Authorization and code exchange require the full registered URI, including path, port and query. Register a changed URL before using it. Removing a callback from every matching rule also blocks pending consent, refresh and access for that callback.

### Existing site upgrade

Keep the public origin, shared Redis, application `SECRET_KEY` and exact callback list consistent across replicas. WorkBuddy desktop deep links can stay in `MCP_OAUTH_REDIRECT_URIS` unchanged.

The upgraded API ignores the former WorkBuddy-only host setting. Before upgrading a site using that setting, put fixed cloud callbacks in `MCP_OAUTH_REDIRECT_URIS`. For dynamic paths, review each HTTPS host before adding it to `MCP_OAUTH_REDIRECT_HOSTS` because the shared host list allows all clients. Retain the previous setting for older replicas during rollout. Remove it after the last older replica leaves service. Wait until all replicas support the shared list before relying on newly allowed hosts or dynamic loopback ports.

#### Preserve the known legacy registration

At rollout, before the registration expires, use the site's API Redis database. Only the verified legacy registration needs an operator action. User grants and temporary signed ID copies keep their normal expirations.

1. Derive the exact key with `oauth._key(app, "client", legacy_id)` using the site's existing public origin and the saved 64-character legacy ID. If starting from the verified client name and complete callback list, use `oauth._legacy_client_id(name, uris)` to obtain that ID.
2. Read `GET <key>` and [`TTL <key>`](https://redis.io/docs/latest/commands/ttl/). Confirm the saved name and callbacks match the approved registration and reproduce the same legacy ID. Stop on a mismatch or a missing key (`-2`). Do not recreate a missing registration.
3. If the TTL is nonnegative, run [`PERSIST <key>`](https://redis.io/docs/latest/commands/persist/) for that key alone. Skip the write if the TTL is already `-1`. Check that the value is unchanged and the TTL is `-1`.
4. Recheck that key after the last old API replica exits. Old replicas can restore a 30-day timeout. If necessary, repeat the same checks and remove it again. Verify the saved connection before attempting a new registration.

Older replicas need the Redis copy to authorize a signed ID. The copy lasts 30 days. The window resets each time registration returns the signed ID or an older replica accepts that ID for authorization. Authorization on a new replica does not extend it. Route registrations to upgraded replicas and retire older replicas before these copies expire. If a copy is already gone, use an upgraded replica to authorize the saved signed ID.

On repeat registration, upgraded replicas prefer a signed ID while its copy exists or a new replica has issued a grant for that ID in the last 30 days. Reissuing the signed ID renews the copy. A temporary marker tracks this preference independently of token validation. When only a legacy record remains, repeat registration returns that ID. A saved signed ID remains valid for authorization even after both temporary entries expire. Keep each refresh token paired with the client ID used for its original authorization.

## Validation and Acceptance

Run `pytest -q tests/service/shifu/test_course_mcp.py` from the API checkout. Verify user consent after token expiry, refresh, revocation and removal of a formerly approved callback. The cross-client test runs a stepped MCP import and an independent CLI import against a schema without the receipt table. In WorkBuddy, cancel the first attempt, connect again, list courses, create a two-lesson draft, inspect its preview and read both lessons in the independent CLI. Interrupt between steps, read the draft and resume using its course BID. Check refresh, revocation and access as an unrelated account.

## Idempotence and Recovery

Each successful CLI-style write persists before the next step. After a later failure, use the course BID and read the draft before resuming. After an uncertain create response, resolve the course before attempting another create. Grant handles live in the site's existing Redis, and clearing that store requires reconnection. Clear both callback lists to disable MCP access.

With a valid client ID, an expired user grant only requires a fresh authorization. Reconnect and sign in if prompted. An expired refresh token returns `invalid_grant`. The client can keep the saved ID.

If an old registration has already expired, even a signed-in user cannot authorize that ID. The authorization endpoint returns `invalid_client` before login and does not redirect. Check the callback policy first. If the registration is missing, the host must register the approved callbacks again, save the returned client ID and start a fresh PKCE authorization. Reconnect can perform these steps if the host supports it. Recreating the connection is a fallback for hosts that keep retrying a stale ID.

A change of signing key or public origin also requires fresh registration for signed IDs. During a rollback the previous API can read a signed ID only while its temporary copy exists. Restore a compatible version or re-register if that copy expired. After returning to the new API, recheck the known legacy registration for a restored timeout.

## Interfaces and Dependencies

The resource uses Streamable HTTP at `/api/mcp`, OAuth discovery with PKCE and the existing creator permission checks. The development deployment requires HTTPS ingress, shared Redis, the course database and Web frontend.

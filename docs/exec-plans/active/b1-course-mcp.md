# Course MCP and native host authorization

## Purpose / Big Picture

A teacher can connect the AI-Shifu WorkBuddy expert, authorize once, find or create a course, and continue editing it. Independent CLI callers use the existing REST and device-authorization flow.

## Progress

- [x] Implement course tools, OAuth, the consent page and the receipt migration.
- [x] Verify the OAuth and course tools locally, including retries and CLI readback.
- [x] 2026-12-01 14:51 CST: Verify OAuth discovery and the authorization page on the shared development site.
- [ ] Deploy and verify the exact WorkBuddy desktop callback on the shared development site.
- [ ] Complete authorization and author a test draft from the WorkBuddy client.

## Surprises & Discoveries

The development site serves the frontend and API behind a shared web entry point. Metadata links under the API path work through that entry point. WorkBuddy generates callback URLs at runtime.

WorkBuddy Desktop 5.11.3 loads the local expert and discovers OAuth successfully, but uses a native callback for the custom MCP connection. The development API rejected that callback during registration with `invalid_redirect_uri`, before the browser opened. The WorkBuddy HTTPS callback host list covers a separate cloud flow.

## Decision Log

- Use the published WorkBuddy client names and callback domains when explicitly enabled. Bind each grant to the exact URI presented during registration.
- Accept a WorkBuddy desktop MCP deep link only when the exact URI is configured for the site. Do not use the HTTPS host allowlist for this scheme.
- Use a site-specific resource identifier and database receipts for retried imports.

## Outcomes & Retrospective

Automated checks cover permissions, discovery, draft creation and readback, revocation, retries, rollback and concurrent imports. Provider sign-in still needs a WorkBuddy client session.

## Context and Orientation

Course tools live in `src/api/flaskr/service/shifu/mcp/` and call the existing authoring services. The web browser opens the consent page at `/login/mcp`. The deployment uses a shared Redis grant store and a migration for draft import receipts.

## Plan of Work

Deploy both API and Web on the development branch, verify ingress and metadata, then connect with WorkBuddy and exercise course authoring.

## Concrete Steps

1. Set `MCP_PUBLIC_ORIGIN` to the HTTPS origin serving both the API and the web consent page. Configure exact callbacks in `MCP_OAUTH_REDIRECT_URIS` or allow WorkBuddy-generated HTTPS callbacks through `MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS`. Both callback settings default to empty. If a client uses a browser Origin, configure its exact HTTPS origin in `MCP_ALLOWED_ORIGINS`.
2. Apply Alembic revision `a7204b93c6e1` through the deployment's migration path. Configure the site's shared Redis and database.
3. Follow the resource metadata URL from the unauthenticated `/api/mcp` challenge and verify OAuth discovery. Configure WorkBuddy to use the HTTPS MCP endpoint.
4. For the local expert whose MCP server key is `ai-shifu`, add `workbuddy://workbuddy/mcp/custom-mcp%3Aai-shifu/oauth/callback` to the development API service's `MCP_OAUTH_REDIRECT_URIS`. Keep the WorkBuddy cloud HTTPS settings if that flow is also needed.

## Validation and Acceptance

Run `tests/service/shifu/test_course_mcp.py` from the API checkout. In WorkBuddy, cancel the first attempt, connect again, list courses, create a two-lesson draft, inspect its preview and read both lessons in the independent CLI. Repeat the request with the same identifier and verify there is one draft. Check refresh, revocation and access as an unrelated account.

## Idempotence and Recovery

Draft import receipts are committed with the associated draft. A failed write rolls back both. Grant handles live in site Redis, and clearing that store requires reconnection. Clear both callback allowlists to disable MCP access.

## Interfaces and Dependencies

The resource uses Streamable HTTP at `/api/mcp`, OAuth discovery with PKCE and the existing creator permission checks. The development deployment requires HTTPS ingress, shared Redis, the course database and Cook Web.

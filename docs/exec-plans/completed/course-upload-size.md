# One file size limit for course images

## Purpose / Big Picture

Teachers should be able to use the same image in a lesson, on a course card
and through MCP. The deployment sets one inclusive limit in bytes.

## Progress

- [x] 2026-12-12 02:32 UTC: Reproduced inconsistent limits in the editor, cover picker and MCP.
- [x] 2026-12-12 02:37 UTC: Applied the cap to decoded MCP images and allowed for encoding.
- [x] 2026-12-12 02:42 UTC: Exposed the setting to both Web controls and verified boundary behavior.

## Surprises & Discoveries

A 10 MiB PNG needed more than 13 MiB of JSON. Conversely, an MCP upload of
3 MiB persisted when the configured file limit was 2 MiB.

## Decision Log

Keep the existing general MCP request budget for non-image tools. Allow
Base64 expansion and 64 KiB for JSON metadata on image calls. Check decoded
bytes before image processing. The API remains authoritative for old clients.
If runtime discovery fails or omits the limit, let the server decide.
A guessed Web ceiling could block valid uploads on sites with larger limits.

## Outcomes & Retrospective

With limits of 2, 10 and 16 MiB, the Flask upload route and both MCP tools
accepted exact-size PNGs and rejected one additional byte. Local storage
and SQLite contained only accepted uploads. The Web checks cover selection,
translation parameters, a server rejection after a config change and retry.
The full Web type check reported the same eight errors as the original PR.

## Context and Orientation

The HTTP upload route and URL downloader already use `COURSE_UPLOAD_MAX_BYTES`.
The MCP catalog owns both direct image tools. The runtime config DTO feeds
the Web environment store, course settings and lesson editor.

## Plan of Work

Exercise the transport and decoded size separately. Publish the cap in
runtime config and use a shared client check before either upload starts.

### Course image size check analytics

The authoring team uses the weekly fraction of oversized selections by
surface to decide where to improve image guidance. Emit
`creator_course_image_size_check` once per file entering the local size check
from an editable course cover or lesson, including collaborators. Exclude
cancelled selections, read-only views, previews, learners, MCP and files
sent without a known limit. No local decision is made for those files. A retry
is a new selection. Renders and network callbacks emit nothing.

Count raw `too_large` events over all checks per surface. This synchronous
decision is independent of upload completion. Both fields are required.

| Field | Type and allowed values | Purpose |
| --- | --- | --- |
| `surface` | String enum `cover`, `lesson` | Compare the two controls |
| `result` | String enum `allowed`, `too_large` | Identify oversized selections |

Use best-effort `useTracking` under the
[analytics contract](../../references/frontend-product-analytics.md).
The event is additive, with no identifiers, file metadata or backfill.

## Concrete Steps

From `src/api`, run `python -m pytest tests/service/shifu/test_course_mcp.py
tests/service/shifu/test_authoring_route_boundaries.py
tests/service/shifu/test_remote_image_import.py tests/service/billing/test_billing_dtos.py
tests/service/billing/test_runtime_config_billing.py`. From `src/web`, run
`npm test -- --runInBand ShifuEdit.test ShifuSetting.analytics.test initialize-runtime-config.test`,
`npm run lint` and `npm run type-check`.

## Validation and Acceptance

Accept the exact limit and reject one extra byte before storage. Retry
successfully. Check both MCP tools, a smaller site limit and an unrelated
MCP call. Verify translated Web feedback and tracking failure isolation.

## Idempotence and Recovery

Rejected selections reserve no quota or storage. Restart the API after
changing the deployment setting and reload the editor to refresh its copy.

## Interfaces and Dependencies

`GET /api/runtime-config` adds `courseUploadMaxBytes`. Older responses leave
the browser limit unknown. No database or stored resource changes are needed.

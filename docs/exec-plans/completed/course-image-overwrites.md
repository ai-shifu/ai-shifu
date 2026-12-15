# Restrict course image overwrites to the verified original uploader

## Purpose / Big Picture

Implement the [first change](https://github.com/LollaFox/ai-shifu/issues/33)
for [issue #3504](https://github.com/ai-shifu/ai-shifu/issues/3504).
Only the verified original uploader can correct a shared image at its existing
URL. Everyone keeps access to existing links.

## Progress

- [x] 2026-12-15 09:12 UTC — Reproduced cross-account and missing-record writes.
- [x] 2026-12-15 09:16 UTC — Added ownership checks and guarded local and OSS writes.
- [x] 2026-12-15 09:23 UTC — Verified signed-in requests, failure recovery, concurrent writes, SQLite rollback and a fresh MySQL upgrade.

## Surprises & Discoveries

The previous missing-record fallback let the first database row describe
a later writer. The recorded creator and current bucket cannot prove the
object's history. In particular, a bucket may once have held avatars too.

## Decision Log

Only server-generated course uploads and imports populate the new nullable
fields on `resource`. No backfill. The origin hash binds the authenticated
uploader, provider, resolved local path or OSS endpoint, bucket, key and URL.
The content hash identifies the last committed bytes. A token serializes
replacements across workers without holding database locks during storage I/O.

## Outcomes & Retrospective

Old links remain readable. A client that supplied an unknown ID to create an
image must omit the ID or pass an empty value. Successful corrections reach
every reference, including published lessons, transferred courses and copies.
The course-list warning remains a separate follow-up.

## Context and Orientation

`POST /api/shifu/upfile` delegates to `shifu/funcs.py`. Covers resolve a
resource ID and lessons can store the URL directly. Editing either reference
confers no rights to change the file.

## Plan of Work

Verify one live row and its destination, read the original into a temporary
file, verify its checksum, then claim the unchanged row. Replace the object
and finalize metadata before warming the CDN. Local replacements use an
atomic rename. Discard the temporary file when the request finishes.

## Concrete Steps

Apply migration `eb8d3fad5ec1` before deploying the API workers. Drain old
workers together because they still accept unverified writes. From `src/api`
run `python -m pytest tests/test_shifu_upload_file.py tests/service/shifu tests/service/common tests/migrations -q`.

## Validation and Acceptance

On upstream, four signed-in requests incorrectly returned success. The same
requests now return permission code 401. Two owner corrections succeed at
the original URL. Tests re-read the public bytes and persisted metadata
after storage and database failures.

## Idempotence and Recovery

Reject mismatches and concurrent claims before writing. If finalization
fails, restore the original while the request still holds the claim.
Database and storage commits are separate. A worker crash or failed restore
can leave a claim behind. Quiesce that writer and verify the origin and
stored checksum before clearing any such claim. Leave uncertain files
readable and blocked for overwrites. There is no recovery archive.

Older servers can read the same URLs. Restrict explicit overwrite traffic
before rolling back. Dropping the columns discards verification evidence.

## Interfaces and Dependencies

Keep the existing API envelope and course storage layout. OSS needs object
existence checks for creation and read/write access for replacement.
[OSS versioning](https://www.alibabacloud.com/help/en/oss/developer-reference/putobject)
can disable the create-only header, so fresh server-generated keys are also
checked for an existing object. Bucket retention and CDN caching remain
operator policies.

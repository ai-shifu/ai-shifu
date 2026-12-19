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
- [x] 2026-12-19 06:32 UTC — Verified private backups, failed restores, retry protection and cleanup with local files and an isolated OSS test double.

## Surprises & Discoveries

The previous missing-record fallback let the first database row describe
a later writer. The recorded creator and current bucket cannot prove the
object's history. In particular, a bucket may once have held avatars too.

A failed metadata commit followed by a failed restore left new public bytes
and the old checksum. Closing the request's temporary file lost the original.

## Decision Log

Only server-generated course uploads and imports populate the new nullable
fields on `resource`. No backfill. The origin hash binds the authenticated
uploader, provider, resolved local path or OSS endpoint, bucket, key and URL.
The content hash identifies the last committed bytes. A token serializes
replacements across workers without holding database locks during storage I/O.
Use that same token to locate a private copy for manual recovery. No new
table, background worker or change to the public URL is needed.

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

Verify the live row and its destination, then claim the row before reading
the original. This keeps the bytes and media type from the same revision.
Verify the checksum and save those bytes privately before replacement.
Finalize metadata before warming the CDN. Local replacements use an atomic
rename. Remove the backup after a confirmed commit or rollback. If recovery
fails, keep the backup and block further writes until an operator verifies
the object.

## Concrete Steps

Apply migration `eb8d3fad5ec1` before deploying the API workers. Drain old
workers together because they still accept unverified writes. From `src/api`
run `python -m pytest tests/test_shifu_upload_file.py tests/service/shifu tests/service/common tests/migrations -q`.

## Validation and Acceptance

On upstream, four signed-in requests incorrectly returned success. The same
requests now return permission code 401. Two owner corrections succeed at
the original URL. Tests re-read the public bytes and persisted metadata
after storage and database failures. A failed backup prevents publication.
When both metadata commit and restoration fail, the original remains
recoverable by checksum and the owner cannot overwrite it again. Cleanup
errors after a commit leave the new bytes and metadata intact.

## Idempotence and Recovery

Reject mismatches and concurrent claims before writing. If finalization
fails, restore the original while the request still holds the claim.
Database and storage commits are separate. A worker crash, failed restore
or unresolved write can leave a claim behind. Recovery is manual.

Deleting a staged OSS source does not settle a timed-out public COPY.
If the replacement's distinct bytes are already visible under the claim,
rollback can finish normally. Otherwise keep both the backup and the
claim even when the restore returns, since the COPY can still arrive.

1. Use the logged provider and resource ID to find the row. Stop writes to
   that resource and wait for outstanding storage operations to finish.
   Verify the origin and the current `image_write_token`.
2. Look up `.course-image-recovery/<resource_id>.<image_write_token>` under
   `LOCAL_STORAGE_ROOT` or in the course OSS bucket. Compare the live bytes
   and the backup with the row's `image_sha256`. A crash before publication
   can leave the original intact with no complete backup.
3. If the live bytes differ, restore only a matching backup to the verified
   destination, preserving the original media type and public access policy.
   Verify the stored bytes again and refresh affected CDN caches. Leave
   ambiguous cases locked and preserve the backup.
4. Clear only the matching claim after verification, then delete that backup.
   For a cleanup warning or interrupted request, inspect copies for that
   resource and remove only confirmed leftovers. Never restore an old copy
   over a committed correction or expire a live claim's backup.

An unconfirmed backup PUT stops publication and releases the claim. The
warning records the exact private OSS key, even if the PUT finishes after
the owner retries. Once the request settles, check that key against active
claims and list its versions. Delete only the abandoned copy by its actual
version ID in a versioned bucket. A plain delete can leave old bytes behind.

Older servers can read the same URLs. Restrict explicit overwrite traffic
before rolling back. Dropping the columns discards verification evidence.

## Interfaces and Dependencies

Keep the existing API envelope and course storage layout. OSS needs object
existence checks for creation and read/write access for replacement. Keep
the recovery prefix out of public bucket policies and CDN routes. Allow
[private object creation](https://www.alibabacloud.com/help/en/oss/developer-reference/putobject)
and [deletion](https://www.alibabacloud.com/help/en/oss/developer-reference/deleteobject)
there, including `oss:DeleteObjectVersion` for versioned buckets.
[OSS versioning](https://www.alibabacloud.com/help/en/oss/developer-reference/putobject)
can disable the create-only header, so fresh server-generated keys are also
checked for an existing object. Bucket retention and CDN caching remain
operator policies.

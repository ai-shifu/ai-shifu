---
title: Shared image upload budget without Redis
status: completed
owner_surface: backend
last_reviewed: 2026-12-08
---

# Shared image upload budget without Redis

## Purpose / Big Picture

Keep the hourly upload limit in [PR #3500](https://github.com/ai-shifu/ai-shifu/pull/3500)
consistent across worker processes when Redis is disabled.

## Progress

- [x] 2026-12-08 19:40 HKT: Confirm the two-worker regression test fails on the PR head.
- [x] 2026-12-08 19:41 HKT: Implement a database-backed reservation.
- [x] 2026-12-08 19:44 HKT: Pass 28 focused tests, exercise the SQLite migration
  in both directions, and verify the generated MySQL DDL and upsert.

## Surprises & Discoveries

The existing cache fallback owns separate memory in each worker. The default
Docker bundle configures Redis, while Redis-free deployments are also supported.

## Decision Log

- Reuse the application's database when Redis is disabled. Keep one current
  window per account and upload type so rollover updates the same row.
- Treat cleanup of idle rows as a possible follow-up.

## Outcomes & Retrospective

The Redis-free budget is shared across workers. The existing Redis-backed path
still uses the same counter keys and expiration. MySQL SQL was checked offline.

## Context and Orientation

`src/api/flaskr/service/common/image_upload_limit.py` owns attempt reservations.
Course file uploads and URL imports share one budget across HTTP and MCP.
Avatar and learner uploads use separate budgets.

## Plan of Work

Store the counter in a table keyed by account and upload type. Upsert the
counter and read back the count in one independent transaction before
processing the upload. Keep the Redis-backed behavior and errors.

## Concrete Steps

Use the backend pytest fixtures to exercise two workers with separate local
caches. Generate the Alembic revision from the model and verify upgrade and
downgrade on a disposable database. Run the adjacent backend suites and
repository gates before updating PR #3500.

## Validation and Acceptance

Workers share the hourly budget, a new hour restores it, and the failure to
read back a reservation rolls the counter write back. Course and avatar
budgets remain independent.

## Idempotence and Recovery

The migration only creates the counter table and can be reversed. A request
retry consumes another attempt under the existing upload contract.

## Interfaces and Dependencies

Use the existing application database and Redis configuration. The migration
must run before enabling this version on a deployment without Redis.

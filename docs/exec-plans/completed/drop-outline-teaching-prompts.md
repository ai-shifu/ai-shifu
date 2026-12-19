---
title: Drop retired outline teaching prompts
status: completed
owner_surface: backend
last_reviewed: 2026-12-19
---

# Drop retired outline teaching prompts

## Purpose / Big Picture

Complete the storage cleanup for [Course Prompts](../../product-specs/course-prompts.md).
Chapters and lessons have no teaching settings of their own.

## Progress

- [x] 2026-12-19 06:54 UTC: Check current consumers and replay migrations to the
  previous head on an isolated MySQL instance.
- [x] 2026-12-19 06:55 UTC: Reproduce both obsolete mappings and the stale MySQL
  schema in regression tests, remove the mappings and generate the revision.
- [x] 2026-12-19 06:58 UTC: Verify 378 focused application tests and exercise
  interrupted upgrade and downgrade on populated MySQL tables.
- [x] 2026-12-19 06:59 UTC: Verify a fresh MySQL replay and add regression
  coverage for retries between the two table changes.

## Surprises & Discoveries

Revision `fde432bceab4` already dropped both pairs of models and temperatures.
The previous application cleanup left a required teaching prompt column with
only a Python default on each outline table.

## Decision Log

Keep generated follow-up context and its enablement flag. Preserve saved
sessions verbatim because historical instructions cannot reliably be
distinguished from learner input. Avoid any automatic reset.

## Outcomes & Retrospective

Revision `cd0e94cc68b1` removes the two unused columns. On a disposable MySQL
instance, both directions resumed after an interruption between tables.
Re-upgrade preserved outline versions, indexes, course settings, generated
follow-up data and saved messages. Inserts using both new mappings succeeded.

## Context and Orientation

The draft and published outline mappings live in
`src/api/flaskr/service/shifu/models.py`. The two tables contain every version
of each chapter and lesson. Course settings live on separate tables.

## Plan of Work

Remove only `llm_system_prompt` from the two outline mappings and tables.
Update fixtures and verify legacy backup inputs and follow-up behavior.

## Concrete Steps

From `src/api`, run `FLASK_APP=app.py flask db migrate -m "drop outline teaching prompts"`
against an isolated database at `e4f8a2c6b9d1`. Review the generated DDL.
Run the migration tests with the [MySQL smoke test settings](../../engineering-baseline.md#database-change-checklist).
Run `python -m pytest tests/service/shifu tests/service/learn tests/service/dashboard tests/test_mdflow_adapter.py -q`.

## Validation and Acceptance

Upgrade populated tables, downgrade and upgrade again. Verify lesson content,
relationships, course settings, follow-up data and saved messages survive.
Verify old clients and imports cannot restore obsolete fields.

## Idempotence and Recovery

Back up the database and drain all clients sharing it before migration. The
old ORM selects the dropped column and the new ORM omits it on insert. Retry
interrupted MySQL DDL per table. Downgrade before restarting old clients.
Only a backup can recover discarded prompt values.

## Interfaces and Dependencies

The versioned Alembic migration and ORM mappings ship together. No API, Web,
MCP or backup format changes are needed.

# Index creator dashboard aggregates

## Purpose / Big Picture

Keep course reports responsive as unrelated courses grow. Preserve permissions,
the 15-second DSL timeout, grouping rules and billing calculations.

## Progress

- [x] 2026-12-24 03:48 UTC: Checked PR #3560, the migration chain and the
  existing question-count index. Rebuilt a private MySQL fixture.
- [x] 2026-12-24 03:50 UTC: Measured candidate indexes against the existing
  DSL and Web statements on synthetic data.
- [x] 2026-12-24 03:55 UTC: Verified the model and migration contracts,
  partial MySQL recovery, downgrade, re-upgrade and query result parity.
- [x] 2026-12-24 04:13 UTC: Combined the report indexes into one revision.
  A single downgrade restored the parent inventory and re-upgrade matched again.
- [x] 2026-12-24 06:12 UTC: Reproduced partial changes when the last index
  conflicted in each direction. Verified that both operations now reject
  pre-existing conflicts without changing any table.
- [x] 2026-12-24 22:34 UTC: Rebased the index migration onto the order payment
  owner migration (`0f4a71a8f317`). Verified that a one-step downgrade preserves
  `order_orders.payment_creator_bid` and restores the parent index inventory.
- [x] 2026-12-25 00:35 UTC: Replaced the global ledger aggregate subquery in
  `dashboard/funcs.py` with a direct `LEFT JOIN` using the existing
  `ix_credit_ledger_entries_source_type_source_bid` index, removing the extra
  `credit_ledger_entries` index. Reordered `order_orders` to prune by
  `created_at` before `payment_channel`, aligned `var_variable_values` to
  `(shifu_bid, deleted, ...)`, and added MySQL advisory lock and
  `lock_wait_timeout` guards to the migration.

## Surprises & Discoveries

MySQL can choose an index on the grouping column to avoid a sort even if it
has to read every course. A selective time range alone does not ensure a small
scan. For Web learning-mode credits, materializing a global
`credit_ledger_entries` `GROUP BY source_bid` subquery scanned every course's
ledger entries even with a covering index; rewriting the query as a direct
`LEFT JOIN` from course-scoped `bill_usage` rows let MySQL probe the existing
`(source_type, source_bid)` index per usage row instead.

## Decision Log

- Ship all four non-unique covering indexes in `90d978906df5` directly after
  `0f4a71a8f317`. Retain the existing single-column lookup indexes and the
  course-memory locking index (`ix_var_variable_values_user_bid_shifu_bid`).
- Do not add a new index on `credit_ledger_entries`: rewriting
  `_build_dashboard_learning_mode_metrics` as a direct `LEFT JOIN` avoids
  cross-course ledger scans altogether without adding write amplification on the
  billing ledger table.
- Keep `status` ahead of `created_at` on `learn_progress_records` so both
  per-status equality filters (such as stuck lessons `status = 602`) and
  status funnels stay covered, while placing `created_at` ahead of
  `payment_channel` on `order_orders` so date-scoped revenue and channel
  breakdowns prune the course prefix first.
- Keep `(shifu_bid, deleted, ...)` as the consistent leading prefix across all
  four analytics indexes, including `var_variable_values`.
- Guard live MySQL runs with a database-scoped `GET_LOCK` and a 10-second
  session `lock_wait_timeout` so concurrent migrators serialize cleanly and
  online DDL fails fast instead of queuing behind long queries.

## Outcomes & Retrospective

Verified on MySQL 8.0.46 with multi-course synthetic datasets (`ANALYZE TABLE`
applied):

- All four analytics indexes are chosen automatically without index hints and
  satisfy their target reports with `Using index` (covering scans).
- Placing `created_at` before `payment_channel` on `order_orders` cuts a 7-day
  paid-order channel breakdown from scanning the full course history (2,250
  rows) to 102 index entries while keeping the unwindowed channel query covered.
- Rewriting `_build_dashboard_learning_mode_metrics` to join directly onto
  `credit_ledger_entries` reduced the 20-course synthetic query from ~95 ms
  (materializing all 40,000 ledger entries across courses) to ~11 ms (2,000
  course-scoped `ref` lookups on `ix_credit_ledger_entries_source_type_source_bid`).
- The course-memory locking query retained its existing `(user_bid, shifu_bid)`
  index. Historical question turn numbering remains separate work.

## Context and Orientation

The creator analytics DSL builds filters and aggregates in
`src/api/flaskr/service/creator_analytics/sql_builder.py`. Web learning-mode
metrics live in `src/api/flaskr/service/dashboard/funcs.py`. Both surfaces share
the backend models and Alembic history.

## Plan of Work

Update the four owning models, rewrite the learning-mode credit join in
`dashboard/funcs.py`, generate one guarded MySQL online-DDL migration, and
verify model contracts, query parity, live MySQL plans, lock guards, partial
recovery and rollback.

## Concrete Steps

From `src/api`, run the targeted SQLite contract and dashboard suites:

```bash
python -m pytest -q \
  tests/migrations/test_creator_dashboard_indexes.py \
  tests/migrations/test_billing_migration_schema.py \
  tests/migrations/test_fresh_mysql_upgrade.py \
  tests/service/dashboard/test_dashboard_routes.py
```

The default run skips the live MySQL checks. To run fresh upgrades, partial DDL
recovery, lock guards and MySQL `EXPLAIN` assertions, set
`DISPOSABLE_MYSQL_URI` to a SQLAlchemy URL for an isolated MySQL 8.0 server
whose account can create and drop temporary databases:

```bash
RUN_MYSQL_MIGRATION_SMOKE=1 \
TEST_SQLALCHEMY_DATABASE_URI="${DISPOSABLE_MYSQL_URI:?}" \
python -m pytest -q tests/migrations/test_fresh_mysql_upgrade.py
```

## Validation and Acceptance

Check unchanged counts and amounts (including split-bucket and unsettled ledger
cases), covering index selection on MySQL 8.0 without hints, direct `ref` join
plans for learning-mode credits, advisory lock and `lock_wait_timeout` handling,
single Alembic head, and clean downgrade back to `0f4a71a8f317`.

## Idempotence and Recovery

Run one Alembic process during low traffic. MySQL commits DDL per statement.
Check available space, metadata locks, replica lag and write latency. On a live
MySQL connection, revision `90d978906df5`:

1. Acquires a database-scoped advisory lock (`GET_LOCK`) and caps the session
   `lock_wait_timeout` at 10 seconds (restoring the previous value on exit).
2. Preflights all four index definitions before executing the first `ALTER TABLE`
   in either direction, rejecting any incompatible same-named index.
3. Rechecks each index immediately before its own `ALTER TABLE` and skips
   already-completed steps on retry.

Downgrading to `0f4a71a8f317` removes all four indexes in reverse order and
preserves `order_orders.payment_creator_bid`. Verify plans again once the
analytics replica has caught up.

After an interruption on MySQL, stop other migrators and check both
`flask db current` and `SHOW INDEX` on the writer for each table in the
[migration's `_INDEXES`](../../../src/api/migrations/versions/90d978906df5_index_creator_dashboard_aggregates.py).
Compare names, complete columns in sequence and index properties against
`_mysql_index_exists`. Expect all four matching indexes at `90d978906df5` and
none of those four at `0f4a71a8f317`. Stop on any conflicting definition.

Alembic can skip a request for the already recorded revision even when some DDL
committed. Retry the interrupted direction first and verify the inventory before
reversing direction: to abandon a partial upgrade, finish
`flask db upgrade 90d978906df5` before running `flask db downgrade 0f4a71a8f317`;
for a partial downgrade, finish the downgrade before upgrading again. If a blocked downstream table prevents finishing a partial upgrade while
Alembic remains at `0f4a71a8f317`, the database owner can instead save the
cleanup session's `@@SESSION.lock_wait_timeout`, cap it with
`SET SESSION lock_wait_timeout = LEAST(@@SESSION.lock_wait_timeout, 10)`,
remove only the confirmed indexes already committed in reverse `_INDEXES` order
with `ALTER TABLE <table> DROP INDEX <name>, ALGORITHM=INPLACE, LOCK=NONE`,
restore the saved `lock_wait_timeout` (even if a drop fails), and re-verify
with `SHOW INDEX` (leaving `alembic_version` at `0f4a71a8f317`). Never stamp
over a mismatch, and never roll back `0f4a71a8f317` to remove dashboard indexes.

## Interfaces and Dependencies

SQLAlchemy models, `dashboard/funcs.py` and Alembic revision `90d978906df5` are
the only interfaces touched. MySQL must support online secondary index changes
(`ALGORITHM=INPLACE, LOCK=NONE`). No client update is required.

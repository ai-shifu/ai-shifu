# Index creator dashboard aggregates

## Purpose / Big Picture

Keep course reports responsive as unrelated courses grow. Preserve the queries,
permissions, 15-second DSL timeout, grouping rules and billing calculations.

## Progress

- [x] 2026-12-24 03:48 UTC: Checked PR #3560, the migration chain and the
  existing question-count index. Rebuilt a private MySQL fixture.
- [x] 2026-12-24 03:50 UTC: Measured candidate indexes against the existing
  DSL and Web statements on synthetic data.
- [x] 2026-12-24 03:55 UTC: Verified the model and migration contracts,
  partial MySQL recovery, downgrade, re-upgrade and query result parity.
- [x] 2026-12-24 04:13 UTC: Combined the five indexes into one revision.
  The MySQL index inventory matched the previous two-step upgrade exactly.
  A single downgrade restored the parent inventory and re-upgrade matched again.
- [x] 2026-12-24 06:12 UTC: Reproduced partial changes when the last index
  conflicted in each direction. Verified that both operations now reject
  pre-existing conflicts without changing any of the five tables.
- [x] 2026-12-24 22:34 UTC: Rebased the index migration onto the order payment
  owner migration. Verified that a one-step downgrade preserves an existing
  payment owner and restores the parent index inventory.

## Surprises & Discoveries

MySQL can choose an index on the grouping column to avoid a sort even if it
has to read every course. A selective time range alone does not ensure a small
scan. On a sample with no deleted variables, placing the deletion flag before
the course ID made the optimizer switch from the single-column flag index to
the covering index. Both equality columns precede the grouping key.

## Decision Log

Ship all five indexes in `90d978906df5` directly after `0f4a71a8f317`.
The earlier PR revision shared a parent with the payment owner migration.
Reusing its ID could let a test database skip the new payment owner column.
Only add non-unique indexes that the
optimizer selects on representative data without hints. Retain the individual
lookup indexes and the course-memory locking index. Put status and channel
before the time range for the progress funnel and payment breakdown,
respectively. These queries group across statuses or channels. They still
scan the matching course prefix to filter dates.

## Outcomes & Retrospective

The initial question index reduced the local scan from 71,000 entries to 40.
On MySQL 26.10, the four additional indexes produced the
following local plans. Times are median milliseconds from nine paired runs
alternating index availability after warmup. They do not predict production
latency.

| Report | Original reads | Indexed reads | Before | After |
| --- | --- | --- | ---: | ---: |
| Progress by status | 200,000 | 69,661 | 260 | 56 |
| In-progress learners by lesson | 71,000 | 1,799 | 95 | 11 |
| Paid orders by channel | 100,000 | 30,276 | 107 | 19 |
| Learners per profile field | 100,000 | 34,434 | 315 | 142 |
| Learning-mode credits | Three ledger index scans | One covering scan | 653 | 535 |

Fourteen result sets matched before and after migration and after a second
upgrade. The course-memory locking query retained its user/course lookup.
The ledger query still aggregates matching entries across courses. Restricting
that intermediate result would require a separate query change. Likewise the
question list still computes historical turn numbers before filtering by date.

## Context and Orientation

The creator analytics DSL builds filters and aggregates in
`src/api/flaskr/service/creator_analytics/sql_builder.py`. Web learning-mode
metrics in `dashboard/funcs.py` join a ledger aggregate grouped by usage ID.
Both surfaces share the backend models and Alembic history.

## Plan of Work

Compare question, progress, payment channel, profile and ledger plans on
synthetic data. Update the owning models and generate one migration. Test model parity,
old writes, recovery and rollback. Keep SQL changes out of this work.

## Concrete Steps

In `src/api`, upgrade an isolated MySQL database to `0f4a71a8f317`,
seed multiple courses, and capture results and `EXPLAIN ANALYZE` plans.
Run `FLASK_APP=app.py flask db migrate -m "index creator dashboard aggregates"`
and remove unrelated autogeneration differences. Test the resulting upgrade,
downgrade and re-upgrade, then run `python -m pytest -q`.

The default run skips the live MySQL checks. To test fresh upgrades and
recovery after partial DDL, set `DISPOSABLE_MYSQL_URI` to a SQLAlchemy URL
for an isolated MySQL test server. The account must be able to create and
drop temporary databases. From `src/api`, run

```bash
RUN_MYSQL_MIGRATION_SMOKE=1 \
TEST_SQLALCHEMY_DATABASE_URI="${DISPOSABLE_MYSQL_URI:?}" \
python -m pytest -q tests/migrations/test_fresh_mysql_upgrade.py
```

## Validation and Acceptance

Check unchanged counts and amounts, index selection for grouped reports,
and unchanged locking reads for a single learner. Validate the MySQL DDL and
that downgrading removes only the added indexes. Check the Alembic head.

## Idempotence and Recovery

Run one Alembic process during low traffic. MySQL commits DDL per statement.
Check available space, metadata locks, replica lag and write latency.
On a live MySQL connection, revision `90d978906df5` checks all five definitions
before the first change in either direction. It rechecks each index before its
own operation and skips completed work on retry. Inspect any conflicting
definition before retrying. Downgrading to `0f4a71a8f317` removes all five
indexes in reverse order and preserves `order_orders.payment_creator_bid`.
Verify the plans again once the analytics replica has caught up.

After an interruption on MySQL, stop other migrators and check both
`flask db current` and `SHOW INDEX` on the writer for each table in the
[migration's `_INDEXES`](../../../src/api/migrations/versions/90d978906df5_index_creator_dashboard_aggregates.py).
Compare names, complete columns in sequence and index properties against
`_mysql_index_exists`. Expect all five matching indexes at `90d978906df5`
and none of those five at `0f4a71a8f317`. Stop on any conflicting definition.

Alembic can skip a request for the already recorded revision even when
some DDL committed. Retry the interrupted direction first and verify the
inventory before reversing direction. To abandon a partial upgrade, finish
`flask db upgrade 90d978906df5` before `flask db downgrade 0f4a71a8f317`.
For a partial downgrade, finish the downgrade before upgrading again.
Recheck the revision and indexes after each step. If the original operation
cannot finish, have the database owner reconcile only the confirmed partial
changes against the recorded revision. Never stamp over a mismatch.

For private test databases on retired PR revisions, keep the original
database intact and test the current branch on a separate fresh database.
If the fixture data is needed, choose the recovery path by revision.

- For `e728d6ac21df`, restore a pre-test snapshot into the separate database
  and upgrade it normally. The old downgrade unconditionally drops an index
  and can fail on retry if MySQL already committed the drop.
- For `13303dabc4dd` without the payment owner column, use the
  [guarded single-revision checkout](https://github.com/ai-shifu/ai-shifu/commit/c9b8911d9304c720baaa793f09bbf348a82ac0f0)
  on a copy to downgrade to `cd0e94cc68b1`. Only the live MySQL downgrade
  skips already removed indexes. Switch to the current checkout and upgrade
  the copy normally.

Never roll back the payment owner migration to remove dashboard indexes.

## Interfaces and Dependencies

SQLAlchemy models and Alembic revisions are the only schema interfaces.
MySQL must support online secondary index changes. No client update is required.

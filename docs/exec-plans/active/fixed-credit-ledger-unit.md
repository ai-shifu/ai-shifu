# Fixed Credit Ledger Unit

## Purpose / Big Picture

Credit balances and ledger entries are money. The smallest amount the ledger
records (the "ledger unit") was a runtime setting, `BILL_CREDIT_PRECISION`,
read from the environment or the `sys_configs` table on every rounding call.
It has only ever been run, displayed and tested at `2`. At any other value the
entry points disagree with each other and with stored data:

- with the setting at `3`, an operator adjustment of `0.001` is rejected;
- at `1`, an adjustment of `1.25` is accepted and recorded as `1.3`;
- at `0`, `0.25` is accepted and silently does nothing;
- lowering the setting re-rounds buckets and ledger rows differently, so a
  wallet and its ledger stop agreeing.

Separately, the five places that accept a credit amount from a person each
parse it with their own rules, and none checks that the amount fits the
`DECIMAL(20,10)` column. `10000000000` passes validation, then fails on strict
MySQL and is silently clamped on non-strict MySQL.

After this change:

- the ledger unit is a code constant, `0.01` credit. There is nothing to
  configure, nothing to look up at runtime and nothing for a precision review
  to disagree about;
- one function checks every operator-entered credit amount: finite, not zero,
  at most two decimals, and smaller than 10^10. Amounts that do not meet it are
  rejected instead of being rounded, clamped or stored;
- a deployment that had the old setting at another value cannot start on this
  release until someone has looked at its stored balances.

Usage rates (`credits_per_unit`, for example `0.000066667` credits per token)
are not amounts and keep their ten decimals. The `DECIMAL(20,10)` columns do
not change.

## Progress

- [x] 2027-01-02 13:50 CST: Surveyed every reference to the setting, the five
      entry points, the config registry, the seeds, the migration chain and
      the startup path. Wrote this plan with the expected outcomes in
      "Validation and Acceptance" before changing code.
- [x] 2027-01-02 13:58 CST: Replaced the setting with the constant and
      removed every `precision` argument.
- [x] 2027-01-02 13:58 CST: Added `parse_credit_amount` and used it in the
      five entry points; capped the operator grant input at two decimals.
- [x] 2027-01-02 14:00 CST: Added the legacy-setting guard (environment check
      and revision `c7e2a9d4b1f6`).
- [x] 2027-01-02 14:05 CST: A fresh-context agent wrote the contract, guard
      and migration tests from this plan without reading the implementation.
      They found one defect (see Surprises), now fixed.
- [x] 2027-01-02 14:10 CST: Updated the runtime-config payload, generated
      environment example, web configuration doc, design doc and billing
      `AGENTS.md`.
- [x] 2027-01-02 14:13 CST: Validation list run; results are in "Outcomes &
      Retrospective".
- [ ] 2027-01-02 14:13 CST: Merge the pull request, then move this plan to
      `docs/exec-plans/completed/`.

## Surprises & Discoveries

- `BILL_CREDIT_PRECISION` is declared in the `frontend` group and returned by
  `/api/runtime-config` as `billingCreditPrecision`, but no web source reads
  it; the last consumer was removed in PR #1700.
- `trials.py` guarded the precision lookup with `except RedisError` so the
  signup trial is not advertised when its amount cannot be verified. With a
  constant there is no lookup, so that branch and its test go away.
- `docker/.env.example.full` shipped `BILL_CREDIT_PRECISION="2"`, so
  deployments that copied the full example set the variable explicitly. The
  guard therefore accepts `2` and rejects only other values.
- The first version of the shared check used `abs(amount)` for the range
  test. `abs` is arithmetic, so `1E+1000000` raised `decimal.Overflow` (a
  server error) instead of a parameter error. The independently written tests
  caught it; the check now compares against the bound without computing.
- The old operator-deduction test patched the rounding helper to one decimal
  and expected a rejection. After the change it still passed, but only because
  the wallet was empty. It is replaced by a test that funds the wallet and
  asserts the parameter error code and an unchanged ledger.
- `tests/migrations/test_fresh_mysql_upgrade.py` includes an opt-in query-plan
  test that depends on MySQL optimizer statistics. On local MySQL 8.0.46 it
  failed in two of four runs on this branch (and passed on `main` in one run),
  on an analytics index unrelated to this change.
- `core.hooksPath` in the cloud-agent checkout points at agent-managed hooks,
  so `lefthook install` cannot register the git hooks there. The same checks
  run through `lefthook run pre-commit`.

## Decision Log

- 2027-01-02: Make the ledger unit a constant instead of introducing a
  fixed-scale value type across the billing calculation chain. Every observed
  failure needs the setting to differ from `2`; no deployment, display path or
  test uses another value. A type would have been enforced only by convention
  because the repository has no static type checker, and it would have kept the
  setting that causes the disagreement.
- 2027-01-02: Reject amounts with more than two decimals at every entry point
  instead of rounding. Manual grants and campaign bonus credits used to round
  silently (`1.005` became `1.01`); an operator should see that the amount was
  not accepted as typed.
- 2027-01-02: The referral reward amount stays integer-only. That is a product
  rule of that grant, not a precision rule, and it is applied before the
  shared check.
- 2027-01-02: Guard the `sys_configs` row in an Alembic revision rather than in
  `create_app`. Every packaged entrypoint runs `flask db upgrade` before
  serving, the question only matters once per deployment, and a startup query
  would add a database dependency to every worker boot.
- 2027-01-02: The migration decides from the database row alone. A deployment
  whose environment variable said `2` while a stale row said something else is
  refused and must delete the row. That false refusal is rare and cheap to
  clear; reading the environment from a migration to avoid it is not worth a
  second rule.
- 2027-01-02: When the stored row is `2` (or falls back to `2` under the old
  rules) the migration soft-deletes it, so no dead setting is left for an
  operator to edit. The downgrade does nothing: the previous release defaults
  to `2` when the row is missing.
- 2027-01-02: Remove `billingCreditPrecision` from the runtime-config payload
  instead of returning a constant, because nothing consumes it.
- 2027-01-02: In the web admin only the operator grant amount is capped at
  two decimals, by extending the input filter that already existed. The
  deduction dialog already enforced it. The campaign bonus field has no input
  filter and would need a new validation message in every locale, so it relies
  on the server's parameter error.
- 2027-01-02: The revision detects an offline run with
  `op.get_context().as_sql`, as revision `90d978906df5` does, so it also runs
  under a bare `Operations.context` in tests.
- 2027-01-02: The shared check bounds one request. It does not bound the sum
  of many grants; a wallet total that would exceed the column still fails at
  the database. That is out of scope here.

## Outcomes & Retrospective

Implemented in one pull request.

- The setting, its seed, its environment declaration, the runtime-config field
  and every `precision` argument are gone. Rounding reads nothing at runtime.
- The five entry points share `parse_credit_amount`. Two behaviors changed on
  purpose: operator grants and campaign bonus credits now reject more than two
  decimals instead of rounding, and every entry point rejects amounts of
  `10^10` or more.
- Backend suite: 18178 passed, 120 skipped (`python -m pytest tests -n 8`).
  Ten of the new entry-point and settlement cases fail against the previous
  implementation and pass now; the rest guard behavior that was already
  correct.
- Revision `c7e2a9d4b1f6` was also run against MySQL 8.0.46 in strict mode:
  it passes with no row, retires a row of `2`, and refuses `4`, `0` and an
  encrypted value without changing the table. The fresh-database upgrade to
  head passes.
- Not done here: bounding the sum of many grants against the column, and a
  client-side decimal limit on the campaign bonus field.

## Context and Orientation

- `src/api/flaskr/service/billing/primitives.py` holds `to_decimal`,
  `quantize_credit_amount` and `credit_decimal_to_number`. Before this plan it
  also held `get_billing_credit_precision`, `clamp_billing_credit_precision`
  and `build_credit_quantizer`, and the two rounding helpers took an optional
  `precision` argument.
- `src/api/flaskr/service/billing/api.py` re-exports the rounding helpers for
  other services.
- The five entry points that accept a credit amount from a person:
  1. `admin_ledger_adjustments.py::adjust_admin_billing_ledger`
     (`POST /api/admin/billing/ledger/adjust`, signed amount);
  2. `shifu/admin_operations/user_credits.py::deduct_operator_user_credits`
     (operator deduction, positive amount);
  3. `manual_credit_grants.py::_normalize_credit_amount` (operator grant);
  4. `campaigns.py::_coerce_bonus_credit_amount` (campaign bonus credits);
  5. `referral_reward_grants.py::_normalize_referral_reward_amount`
     (referral reward, whole credits only).
- `src/api/flaskr/common/config.py` declares environment variables in
  `ENV_VARS` and validates them in `EnhancedConfig.validate_environment`,
  which runs at startup.
- `src/api/flaskr/service/billing/consts.py::BILL_SYS_CONFIG_SEEDS` lists the
  `sys_configs` rows written by `flask console billing seed-bootstrap-data`.
- `src/api/flaskr/service/billing/models.py` stores every credit column as
  `CREDIT_NUMERIC = Numeric(20, 10)`: ten integer digits and ten decimals.
- `docs/design-docs/billing-subscription-design.md` is the billing contract
  document. `src/api/flaskr/service/billing/AGENTS.md` holds the local rules.
- PR #3641 adds a non-finite check to the same lines of
  `admin_ledger_adjustments.py`. The shared check here also rejects non-finite
  values, so whichever lands second needs a small rebase.

## Plan of Work

1. Constant. In `primitives.py` add `CREDIT_LEDGER_SCALE`, `CREDIT_LEDGER_UNIT`
   and `CREDIT_AMOUNT_LIMIT`; make `quantize_credit_amount` and
   `credit_decimal_to_number` take only the value; delete the precision
   helpers. Update `api.py`, `trials.py`, `campaigns.py`, `route/config.py`
   and `RuntimeConfigDTO`. Delete `BILL_CONFIG_KEY_CREDIT_PRECISION`, the seed
   and the `ENV_VARS` entry.
2. Shared check. Add `parse_credit_amount` to `primitives.py`, re-export it
   from `api.py`, and call it from the five entry points. Cap the operator
   grant input in the web admin at two decimals so a typed amount is not
   rejected by the server after the fact.
3. Guard. Reject a `BILL_CREDIT_PRECISION` environment value other than `2`
   in `validate_environment`. Add an Alembic revision that refuses to upgrade
   when the live `sys_configs` row resolves to anything other than `2` and
   retires the row otherwise.
4. Contract documents. Regenerate `docker/.env.example.full`; update
   `src/web/src/config/ENVIRONMENT_CONFIG.md`; add the ledger-unit contract to
   the billing design doc; add one rule to the billing `AGENTS.md`;
   regenerate the knowledge index.

## Concrete Steps

From `src/api` with the API virtual environment active:

    python -m pytest tests -q -n 8
    python scripts/generate_env_examples.py

From the repository root:

    python scripts/build_repo_knowledge_index.py
    python scripts/check_repo_harness.py
    python scripts/check_architecture_boundaries.py
    python scripts/check_uow_commit_sites.py
    python scripts/check_utc_iso_serialization.py
    python scripts/check_naive_utc.py
    python scripts/check_ruff_policies.py
    lefthook run pre-commit --all-files

From `src/web`:

    npx jest src/app/admin/operations/users

## Validation and Acceptance

These outcomes were written from the requirements before the implementation
and are the source for the tests.

Shared check, `parse_credit_amount(value, field=...)` (positive amounts):

| Input | Outcome |
| --- | --- |
| `"5"`, `5`, `"5.0000000000"` | `Decimal("5.00")` |
| `"0.01"`, `"1.25"`, `" 12.50 "`, `12.5`, `Decimal("3.10")`, `"1e2"` | accepted, returned with exactly two decimals |
| `"9999999999.99"` | accepted (largest amount) |
| `None`, `""`, `"   "`, `"abc"`, `True` | parameter error |
| `"NaN"`, `"sNaN"`, `"Infinity"`, `"-Infinity"` | parameter error |
| `"0"`, `"0.00"`, `"-0"` | parameter error |
| `"-1"`, `"-0.01"` | parameter error |
| `"0.001"`, `"1.005"`, `"1E-400"` | parameter error (more than two decimals) |
| `"10000000000"`, `"1E+30"`, `"1E+1000000"` | parameter error (does not fit) |

With `signed=True` the same rules apply to the magnitude: `"-12.5"` and
`"-9999999999.99"` are accepted; `"-10000000000"`, `"-0.001"`, `"0"` and
`"-0"` are rejected. The parameter error is the existing `AppError` with code
`2001` and names the field passed in.

Entry points:

- `POST /api/admin/billing/ledger/adjust` rejects `NaN`, `Infinity`, `0`,
  `12.345` and `10000000000` with code `2001` and leaves the wallet and the
  ledger untouched; `-12.5` and `12.5` still apply.
- Operator deduction rejects `1.255`, `NaN` and `10000000000`; `1.25` still
  applies.
- Operator credit grant rejects `1.005` (it used to grant `1.01`),
  `Infinity` and `10000000000`, and writes no bucket or ledger row;
  `5.0000000000` still grants `5`.
- Campaign bonus credits reject `10.555` (it used to store `10.56`) and
  `10000000000`; `88` and `88.5` are stored unchanged.
- Referral reward rejects `1.5` as before and now rejects `10000000000`.

Constant:

- `quantize_credit_amount("1.005")` is `Decimal("1.01")` and
  `quantize_credit_amount("1.004")` is `Decimal("1.00")` with or without an
  application context, whatever `BILL_CREDIT_PRECISION` says in `sys_configs`
  or Redis. The helpers no longer accept a `precision` argument.
- Usage settlement no longer reads any configuration to round a charge.
- `/api/runtime-config` no longer returns `billingCreditPrecision`.

Guard:

- Startup succeeds when `BILL_CREDIT_PRECISION` is unset, empty or `2`, and
  fails with `EnvironmentConfigError` naming the variable when it is `4`, `0`
  or not a number.
- The migration passes when `sys_configs` does not exist or holds no live row
  for the key. With a live row of `2` (or a value the old code resolved to
  `2`, such as `abc`) it passes and soft-deletes the row. With `4`, `0`, or an
  encrypted value it raises, names the key and the value, and changes nothing.
  Running it twice gives the same result.

## Idempotence and Recovery

- The migration reads before it writes and only soft-deletes rows that already
  resolve to `2`, so a retry after a refusal or a partial deploy is safe.
- A deployment that is refused has credit amounts recorded at another scale.
  It stays on the previous release until those balances are reconciled. If
  billing was never used at that value, soft-delete the row (or unset the
  environment variable) and run the upgrade again. Changing the value to `2`
  without reconciling would re-round stored balances.
- Rolling back to the previous release needs no data change: it reads the
  missing setting as `2`, and `seed-bootstrap-data` from that release writes
  the row again.

## Interfaces and Dependencies

`flaskr.service.billing.primitives` (also exported from
`flaskr.service.billing.api`):

    CREDIT_LEDGER_SCALE: int = 2
    CREDIT_LEDGER_UNIT: Decimal = Decimal("0.01")
    CREDIT_AMOUNT_LIMIT: Decimal = Decimal(10) ** 10   # exclusive bound

    def quantize_credit_amount(value: object) -> Decimal
    def credit_decimal_to_number(value: object) -> int | float
    def parse_credit_amount(
        value: object, *, field: str, signed: bool = False
    ) -> Decimal

Removed: `get_billing_credit_precision`, `clamp_billing_credit_precision`,
`build_credit_quantizer`, `DEFAULT_BILL_CREDIT_PRECISION`,
`MAX_BILL_CREDIT_PRECISION`, `BILL_CONFIG_KEY_CREDIT_PRECISION`, the
`BILL_CREDIT_PRECISION` environment variable and seed, and
`RuntimeConfigDTO.billing_credit_precision` (`billingCreditPrecision`).

No new dependency. No schema change.

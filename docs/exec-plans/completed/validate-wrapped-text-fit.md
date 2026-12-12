# Validate wrapped-text fit in frontend tests

## Purpose / Big Picture

Catch TypeScript layout tests that can pass with clipped wrapped text. A
credit-history note can fit between the left and right edges while its final
line is hidden below the container.

## Progress

- [x] 2026-12-12 03:22 UTC: Ported the checker and its hooks to upstream main.
- [x] 2026-12-12 03:22 UTC: Reproduced the review findings and verified the rule against the
      regression fixtures and repository scan.
- [x] 2026-12-12 03:22 UTC: Verified the upstream patch and regenerated the knowledge indexes.

## Surprises & Discoveries

A bare fit flag also occurs in unrelated tests. A two-line minimum establishes
that the same measured layout is expected to wrap. A vertical assertion inside
a separate condition or after the layout is reassigned can leave the original
text unchecked.

## Decision Log

Keep the checker, fixtures, and CI integration in one PR. Use the TypeScript
test roots and direct callback patterns shared by the repository scan and
local hook. Recognize a named local helper that combines all four bounds in
one predicate.

## Outcomes & Retrospective

The checker pairs line-count and fit assertions with the measured layout.
The rule proves bad and good fixture cases on each invocation.

## Context and Orientation

The credit-history browser test lives at
`src/web/e2e/credit-history-layout.spec.ts`. The source-text rule lives in
`scripts/weak_test_shapes/rule_text_fit.py` and runs through
`scripts/check_weak_test_shapes.py`.

## Plan of Work

Port the static checker, preserve the upstream validation steps, and use
fixtures to verify which layout assertions pass or fail.

## Concrete Steps

1. Replay the checker commits on upstream main.
2. Exercise the missing vertical assertion and accepted four-edge helper
   through the same command used by Static Checks.
3. Verify both hook configurations and regenerate the documentation indexes.

## Validation and Acceptance

Run `python scripts/check_weak_test_shapes.py` and
`lefthook run pre-commit --all-files`. A width-only assertion on a layout
required to wrap must fail. Split and combined width and height assertions
must pass. Unrelated and single-line assertions must stay green.

## Idempotence and Recovery

The checker reads tests and fixtures without modifying them. Revert the PR to
remove the rule and its two validation entry points.

## Interfaces and Dependencies

The checker uses Python's standard library. Static Checks and pre-commit
invoke the same script. The browser test and product runtime are unaffected.

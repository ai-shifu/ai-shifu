# Keep teaching prose in model text

## Purpose / Big Picture

A correction must show the model's feedback and question once. Evidence and
control arguments must never become extra prose, speech or assistant history.

## Progress

- [x] 2026-12-13 11:31 CST: Verified the course baseline includes #3521 and
  traced structured corrections through both streaming and buffered delivery.
- [x] 2026-12-13 11:37 CST: Updated prompts, the evidence schema and both
  delivery paths. Verified the TeleAgent example with streamed and held prose.
- [x] 2026-12-13 11:41 CST: Verified the offline library, course and Profile
  tests, negative assertions, report controls and full local case replay.
- [x] 2026-12-13 11:52 CST: Reproduced and fixed the case where an
  acknowledgement alone allowed a question to remain only in tool arguments.

## Surprises & Discoveries

The extra question also carried the pre-control persistence signal. Removing
that text alone loses the checkpoint when the first response streamed.
A report also selected a rejected input after a tool retry. It now skips
that call and reads the saved control while retaining the delivered prose.

## Decision Log

Use the existing question for the correction answer key and keep the original
question as its source. Remove the nested question without a compatibility
reader. Keep citation checks private. Preserve tool-only repair once the
question has been shown. Ask for missing words only when streaming.

## Outcomes & Retrospective

The TeleAgent regression exposed a duplicated question and an unsolicited
quote before the change. The replay now delivers exactly the model's text.
Of 30 offline cases, 22 passed directly, 6 recovered on retry and 2 reproduced
expected failures. The applicable library tests passed. One combination
does not apply to finish. Both application hosts passed local tests.
These controlled cases establish delivery behavior. Live provider behavior
and production rollout are outside this change.

## Context and Orientation

The engine in src/api/markdownflow/engine delivers content events to the
course host and buffered Profile questionnaires. Course persistence consumes
host-only prepared content. Separate Profile resumption and external question
providers are outside this change. See the
[feedback contract](../../references/markdownflow-memory-quality.md#structured-checking-directions).

## Plan of Work

Update prompts, schema, validation, delivery, history and exercise evidence
together. Cover both hosts, multiple correction attempts and the TeleAgent
sales-data example in the local interaction evaluator.

## Concrete Steps

From src/api with the project environment active, run

    python scripts/evaluate_mdf_interactions.py --case synthetic-teleagent-feedback
    python scripts/evaluate_mdf_interactions.py --suite all
    python -m pytest tests/markdownflow/ -q
    python -m pytest tests/service/learn/agent/ tests/service/profile_research/ -q

Use the repository harness and architecture checks from the repository root.

## Validation and Acceptance

The sales-data question appears once before a single control. Evidence does
not add quotes. The original submission and correction keep separate keys.
A correction with no visible question cannot silently advance. Reconnection resumes the pending
correction, and a failed repair cannot duplicate previously delivered prose.

## Idempotence and Recovery

Retain successful tool results on repair and save the completed correction
once before delivering its control. No stored records are rewritten.

## Interfaces and Dependencies

Use existing model text, interaction and session APIs. No new database schema,
SSE event type, service or grading call is required.

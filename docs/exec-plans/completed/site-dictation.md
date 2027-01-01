# One transcription model per deployment

## Purpose / Big Picture

One operator model enables editable dictation in written follow-ups and
lesson answers. Teachers have no ASR settings. Typing and sending stay independent.

## Progress

- [x] 2026-12-31 23:20 UTC. Replaced numbered slots with one deployment binding and checked both adapters.

- [x] 2027-01-01 07:10 UTC. Measured extra history reads and identified the teacher and learner contracts.
- [x] 2027-01-01 07:20 UTC. Removed course state, deferred adapters and verified both input paths and MySQL upgrades.

## Surprises & Discoveries

An active published lesson incurred eleven additional statements and a Redis
probe to decide whether to display the microphone.

## Decision Log

Use LiteLLM transports without payload callbacks or inferred duration.
DashScope keeps its native JSON transcription path and uses the existing
LiteLLM resolver for the shared regional endpoint.

Expose local model readiness in the existing learner course response.
Keep active input markers for history when configured. Confirm permissions
and reserve quota on upload only. Preserve existing answer permissions
even when Ask is disabled. Ignore old package fields. Retire the unsent
teacher activation metric. Learner attempt and result event names, payloads,
identity boundaries and triggers stay unchanged for the expanded population.

## Outcomes & Retrospective

Six regression cases demonstrated the original failures. With a site model,
the learner course and history GETs now execute the same SELECTs as a site
without a model. Both avoid Redis probes. Quota admission remains atomic.
The two dictation browser suites passed all 40 cases, including preserving
a moved selection and submitting sibling answers one at a time across a reload.
Fourteen migration checks passed against disposable MySQL and offline SQL.

## Context and Orientation

The API owns model binding, lesson access, quota and metering. The learner
app passes the transcript to the active MarkdownFlow input. The renderer
owns the answer draft, selection replacement and submission.

## Plan of Work

Remove course fields and create a forward migration for existing prototypes.
Remove history availability work, reuse metering and question aliases,
then verify startup isolation, publication, mobile and Redis failure paths.

## Concrete Steps

Run pytest on the API, migration checks against isolated MySQL, web Jest,
type checking, lint, Playwright, architecture and repository checks.

## Validation and Acceptance

No ASR-specific SQL or Redis calls on reads. Unauthorized or stale uploads
spend no quota. Quota failure blocks ASR. A returned transcript edits only
the intended input. Course settings and exports have no ASR fields.

## Idempotence and Recovery

Back up prototype databases. Retry interrupted DDL after stopping old workers.
Clear the site model to disable ASR. Recover former opt-ins from backup.

## Interfaces and Dependencies

See [operations](../../references/course-dictation.md) for the model setting,
installation, quota and provider contracts.

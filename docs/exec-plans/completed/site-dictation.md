# One transcription model per deployment

## Purpose / Big Picture

An operator configures one transcription model. Teachers control only whether
their course allows dictation. Learners review editable text before sending.

## Progress

- [x] 2026-12-31 23:08 UTC: Compared LiteLLM transport with DashScope and traced course settings.
- [x] 2026-12-31 23:13 UTC: Replaced slots and verified fresh and interrupted MySQL upgrades.
- [x] 2026-12-31 23:20 UTC: Exercised one-shot provider dispatch, course settings and phone submission.

## Surprises & Discoveries

LiteLLM routes DashScope transcription to an OpenAI endpoint, while Qwen
Audio uses a native JSON endpoint. The pinned library can synthesize duration.

## Decision Log

Keep the direct DashScope adapter. Use LiteLLM for compatible providers and
isolate diagnostic data, retries and provider usage. Ignore obsolete slot
fields on import. Preserve applied migrations and existing activation flags.

## Outcomes & Retrospective

The old implementation still exported slots and could not bind the new
providers. The updated API passed the focused tests with mocked vendor HTTP
and isolated Redis. MySQL upgrades preserved opt-in. Browser tests covered
phone dictation, explicit sibling submissions across a reload, and editing
settings without fetching a second catalog. The optional nginx tests require
Docker. See [operations](../../references/course-dictation.md) for setup.

## Context and Orientation

The API binds the model at startup. The learning service checks the active
publication or permitted preview before dispatch. The settings drawer saves
changes and emits the event documented in the Umami product specification.

## Plan of Work

Remove numbered selection from settings, exports and storage. Retain quota
checks and manual submission. Replace the OpenAI-only adapter and shorten
operator setup.

## Concrete Steps

Generate a migration from the previous schema and regenerate Docker and i18n
files. Run pytest for dictation, course lifecycle and migrations, Jest for
settings and learner controls, and Playwright for dictation and settings.

## Validation and Acceptance

A blank model disables capture, an upload cannot choose a provider, and
successful capture edits only the selected draft. Simulated HTTP requests
must preserve exact audio, exclude sensitive logs, avoid retries and never
infer unreported usage. Old packages carry no effective model selection.

## Idempotence and Recovery

Back up databases before upgrade. Stop old workers before removing slot
columns. Downgrade restores default slots. Restore a backup for prior choices.

## Interfaces and Dependencies

DICTATION_MODEL_ID is a provider/model pair. The course stores only
dictation_enabled. The deployment needs Redis and provider credentials.

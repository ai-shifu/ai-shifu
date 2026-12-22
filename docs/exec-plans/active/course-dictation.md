# Dictate written course inputs

## Purpose / Big Picture

Let learners dictate follow-ups and editable lesson answers. Teachers control
availability and select a deployment-defined transcription model per course
revision. The learner can edit the draft before submitting it through the
existing written input path. [Spec and acceptance criteria](https://github.com/LollaFox/ai-shifu/issues/48).

## Progress

- [x] 2026-12-22 03:42 UTC. Implemented the numbered catalog and simulated OpenAI transcription in [#49](https://github.com/LollaFox/ai-shifu/issues/49).
- [ ] 2026-12-21 UTC. Add course settings, revision resolution and editor in [#50](https://github.com/LollaFox/ai-shifu/issues/50).
- [x] 2026-12-22 03:48 UTC. Register DashScope and simulate a third adapter in [#51](https://github.com/LollaFox/ai-shifu/issues/51).
- [ ] 2026-12-21 UTC. Preserve settings through copies, exports and imports in [#52](https://github.com/LollaFox/ai-shifu/issues/52).
- [ ] 2026-12-21 UTC. Authorize uploads and enforce shared quotas in [#53](https://github.com/LollaFox/ai-shifu/issues/53).
- [ ] 2026-12-21 UTC. Record nonbillable provider usage in [#54](https://github.com/LollaFox/ai-shifu/issues/54).
- [ ] 2026-12-21 UTC. Integrate follow-up capture in [#55](https://github.com/LollaFox/ai-shifu/issues/55).
- [ ] 2026-12-21 UTC. Integrate editable lesson answers in [#56](https://github.com/LollaFox/ai-shifu/issues/56).

## Surprises & Discoveries

- The pinned LiteLLM public transcription entry point can generate duration usage
  from the local recording. Its OpenAI SDK transport helper returns reported
  fields before that normalization and runs without LiteLLM payload callbacks.
- DashScope returns the accumulated transcript in `output.text` and can report
  token counts alongside audio duration in seconds. Its Beijing speech endpoint
  uses the workspace ID and has a separate route from the DashScope text API.

## Decision Log

- 2026-12-21 UTC. Snapshot the deployment catalog when model routes are
  registered. Share slot membership and fallback rules with text. Select
  against known bindings before checking readiness.
- 2026-12-21 UTC. Use LiteLLM's one-shot OpenAI SDK transport with retries and
  redirects disabled. Keep vendor diagnostics out of the adapter result.

## Outcomes & Retrospective

The numbered catalog and OpenAI transport have simulated HTTP regression
coverage. The surrounding text, Live and course model selection regressions
also pass. The dev, latest and pinned Compose files validate with the new
environment template. DashScope and a synthetic raw-audio adapter passed
the provider and catalog suite, including configuration-only rebinding.
No live transcription requests were made. Extend this section as the
learner, teacher and operational flows are verified.

## Context and Orientation

See the approved specification for the cross-surface contract. The API catalog
and adapter registry live under `flaskr.api.dictation`. The course editor and
learn service consume the catalog independently. See
[operator setup](../../../INSTALL_MANUAL.md#course-dictation).

## Plan of Work

Land the deployment catalog and adapter foundation. Connect it to the course
revision and transfer paths. Then use the retained revision to authorize and
admit a single transcription invocation. Connect the two learner inputs to
that service and record provider usage and analytics at the defined boundaries.

## Concrete Steps

Follow the linked tickets in Progress. Keep implementation verification offline
with simulated providers. Use isolated Redis and test database instances for
quota and revision tests. Review applied migration history before adding
persistence and regenerate the repo indexes after documenting changes.

## Validation and Acceptance

Verify ordered and sparse choices, slot restoration and configuration-only
rebinding. Transcription tests assert the exact provider and model, one wire
call, WAV integrity and preserved usage. Cover revision-specific authorization,
quota races, cleanup and nonbillable metering. Exercise both written inputs,
including cancellation, microphone ownership, editing, one submission and
analytics failure.

## Idempotence and Recovery

Turn off `DICTATION_ENABLED` and restart to suspend deployment-wide usage
without removing course choices. Fall back only during slot selection before
execution. Provider failures preserve typing. A failed or abandoned recording
is discarded.

## Interfaces and Dependencies

`get_dictation_catalog(app)` supplies deployment metadata and resolves saved
slots. `GET /api/llm/dictation-model-options` supplies teacher-facing readiness.
A resolved adapter accepts WAV bytes and a timeout in seconds and returns a
transcript with optional provider-reported usage or a categorized failure.

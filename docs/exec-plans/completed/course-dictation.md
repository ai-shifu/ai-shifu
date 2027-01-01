# Dictate written course inputs

## Purpose / Big Picture

Let learners dictate follow-ups and editable lesson answers. The final
[site policy](site-dictation.md) supersedes all prototype teacher controls.
Learners can edit the draft before submitting it through the
existing written input path. [Spec and acceptance criteria](https://github.com/LollaFox/ai-shifu/issues/48).

## Progress

- [x] 2026-12-22 03:42 UTC. Implemented the numbered catalog and simulated OpenAI transcription in [#49](https://github.com/LollaFox/ai-shifu/issues/49).
- [x] 2026-12-22 03:54 UTC. Persist course dictation settings, verify pinned attempts and update the teacher editor in [#50](https://github.com/LollaFox/ai-shifu/issues/50).
- [x] 2026-12-22 03:48 UTC. Register DashScope and simulate a third adapter in [#51](https://github.com/LollaFox/ai-shifu/issues/51).
- [x] 2026-12-22 04:01 UTC. Preserve settings through copies, exports and imports in [#52](https://github.com/LollaFox/ai-shifu/issues/52).
- [x] 2026-12-22 UTC. Authorize uploads and enforce shared quotas in [#53](https://github.com/LollaFox/ai-shifu/issues/53).
- [x] 2026-12-22 04:19 UTC. Record nonbillable provider usage in [#54](https://github.com/LollaFox/ai-shifu/issues/54).
- [x] 2026-12-22 04:23 UTC. Integrate follow-up capture in [#55](https://github.com/LollaFox/ai-shifu/issues/55).
- [x] 2026-12-22 04:39 UTC. Integrate editable lesson answers in [#56](https://github.com/LollaFox/ai-shifu/issues/56).

- [x] 2026-12-22 04:58 UTC. Resolved the acceptance and standards review for lesson access, active answer controls, bounded Redis operations, provider transport and telemetry. Verified the authenticated cleanup paths through both nginx configurations and repaired the Ask typewriter test dependency.

- [x] 2026-12-22 11:09 UTC. Verified current publication and draft preview settings across resumed attempts, configuration errors and microphone recovery.

- [x] 2026-12-30 07:11 UTC. Removed the recorder submission path. Verified that stopping only edits the draft and that ordinary submission still works.

## Surprises & Discoveries

- The pinned LiteLLM public transcription entry point can generate duration usage
  from the local recording. Its OpenAI SDK transport helper returns reported
  fields before that normalization and runs without LiteLLM payload callbacks.
- DashScope returns the transcript in `output.text` or top-level `text` and can
  report token counts alongside audio duration. Speech and text share the
  DashScope host and use different API paths.

- The prototype added a migration on a sibling branch of the upstream head.
  Both histories converge through a merge revision before the course settings
  upgrade. MySQL smoke tests run from each starting revision and a fresh schema.

- Both inputs use the authenticated upload route. It checks the
  request transport origin or configured deployment origin. Redis reserves
  both quotas in one script before the provider call. An uncertain reservation prevents dispatch.
- Existing charge reports use billable usage or settled ledger entries. The
  independent worker writes type `1103` with `billable = 0` after each executed
  invocation. The JSON metadata preserves nullable provider quantities and the
  full configured identifiers when they exceed the existing column widths.
- The Live Ask capture worklet already converts microphone samples to 16 kHz
  mono PCM. Dictation drains its final partial frame, releases capture before
  upload and treats a stale transcript as a discarded draft edit.
- MarkdownFlow now exposes the same input action in reading and listening
  modes. Listen binds the answer by the player's reported block because
  loading a marker sequence can reset the playback index.

## Decision Log

- 2027-01-01 UTC. Use the renderer's `renderInputActions` hook for each
  editable answer. Keep the `insertText` callback from the start of capture
  so the renderer can reject an outdated draft. Discard the result if the
  selection moves. The learner remains in control of submission.

- 2027-01-01 UTC. Route transcription through the same API proxy as image
  uploads. Keep login, body limits, private responses and access checks in
  the API. The proxy reports its internal port. Use browser same-origin
  metadata for mapped ports or the configured learner origin.

- 2027-01-01 UTC. Use one deployment model without a course switch. Check
  Redis only on upload and keep permissions tied to the input.

- 2026-12-30 UTC. Limit dictation to inserting text at the current selection.
  The existing composer owns submission, choices, attachments and question
  targeting. Dictation never invokes a submit handler or activates a button.

## Outcomes & Retrospective

The prototype verified authorization, quotas, private transport and metering.
The final implementation keeps both text inputs editable, including during
mobile question-by-question submission. See the [current checks](site-dictation.md).

## Context and Orientation

The model binding lives under `flaskr.api.dictation`. See
[operator setup](../../../INSTALL_MANUAL.md#course-dictation).

## Plan of Work

Check the input against the retained attempt, authorize the requested lesson,
admit one invocation and record usage independently of delivery.

## Concrete Steps

Follow the linked tickets in Progress. Keep implementation verification offline
with simulated providers. Use isolated Redis and test database instances for
quota and revision tests. Review applied migration history before adding
persistence and regenerate the repo indexes after documenting changes.

## Validation and Acceptance

Verify site activation and configuration-only rebinding. Transcription tests assert the exact provider and model, one wire
call, WAV integrity and preserved usage. Cover revision-specific authorization,
quota races, cleanup and nonbillable metering. Exercise both written inputs,
including cancellation, microphone ownership, editing, one submission and
analytics failure. Compare the input and surrounding row on desktop and mobile
during microphone startup, recording and transcription. Verify that cancellation,
failure and empty results restore the original dimensions and that Stop inserts
editable text with normal autosizing.

## Idempotence and Recovery

Clear `DICTATION_MODEL_ID` and restart to suspend deployment-wide usage.
Provider failures preserve typing. A failed or abandoned recording is discarded.

## Interfaces and Dependencies

Both composers upload PCM to the authenticated lesson transcription endpoint.
Only editable text returns to the client. See
[operations](../../references/course-dictation.md) for deployment details.

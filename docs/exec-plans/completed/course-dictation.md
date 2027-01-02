# Dictate written course inputs

## Purpose / Big Picture

One model per deployment lets learners dictate written follow-ups and
lesson answers. Learners can edit the draft before submitting it through
the existing written input path. [Spec and acceptance criteria](https://github.com/LollaFox/ai-shifu/issues/48).

## Progress

- [x] 2027-01-02 UTC. Verified worker reuse, saturation, timeout and recovery with 840 authenticated uploads against isolated MySQL and a simulated provider.

- [x] 2027-01-02 UTC. Verified lesson access, no teaching state queries and per-question submission across a mobile reload.

- [x] 2026-12-22 UTC. Verified transcription with simulated providers, including [DashScope](https://github.com/LollaFox/ai-shifu/issues/51).
- [x] 2026-12-22 UTC. Authorize recording uploads in [#53](https://github.com/LollaFox/ai-shifu/issues/53).
- [x] 2026-12-22 04:23 UTC. Integrate follow-up capture in [#55](https://github.com/LollaFox/ai-shifu/issues/55).
- [x] 2026-12-22 04:39 UTC. Integrate editable lesson answers in [#56](https://github.com/LollaFox/ai-shifu/issues/56).

- [x] 2026-12-22 04:58 UTC. Resolved the acceptance and standards review for lesson access, active answer controls, provider transport and telemetry. Verified the authenticated cleanup paths through both nginx configurations and repaired the Ask typewriter test dependency.

- [x] 2026-12-22 11:09 UTC. Checked resumed attempts, draft previews, configuration errors and microphone recovery.

- [x] 2026-12-30 07:11 UTC. Removed the recorder submission path. Verified that stopping only edits the draft and that ordinary submission still works.

- [x] 2027-01-01 UTC. Verified both input paths with the deployment model and kept course storage unchanged.

- [x] 2027-01-01 UTC. Removed transcription accounting. Confirmed that both preview and published lessons return text without creating usage records.

- [x] 2027-01-01 UTC. Reused the microphone waveform and MarkdownFlow input
  action. Verified shared course fixtures on desktop and mobile. Removed the
  extra gateway CI step and the prototype settings checks.

- [x] 2027-01-02 10:45 UTC. Removed per-learner and site hourly limits.
  Verified that 632 simulated recordings created no transcription counters.
  A provider rejection preserved the draft and allowed a new recording.

## Surprises & Discoveries

- LiteLLM provider transforms and its OpenAI transport helper work without
  global payload callbacks. DashScope needs its native speech path and
  returns the transcript in `output.text` or top-level `text`.
- Looking up course settings during lesson loads added eleven SQL statements
  and a Redis probe in a resumed lesson. The API now reports local model
  availability and checks lesson permissions on upload.
- Both inputs use the authenticated upload route. It checks the
  request transport origin or configured deployment origin.
- The Live Ask capture worklet already converts microphone samples to 16 kHz
  mono PCM. Dictation drains its final partial frame, releases capture before
  upload and treats a stale transcript as a discarded draft edit.
- MarkdownFlow now exposes the same input action in reading and listening
  modes. Listen binds the answer by the player's reported block because
  loading a marker sequence can reset the playback index.

## Decision Log

- 2027-01-02 UTC. Reuse eight provider threads per process. Bound admission
  separately because the standard executor accepts queued work. Give the
  transport the remaining request budget and let the caller stop waiting
  even if cleanup has to wait for a blocking resolver.

- 2027-01-02 UTC. Leave frequency policy to the deployment. Keep per-worker
  in-flight capacity bounded, preserve lesson access checks, and let a learner
  retry after a failed call. The provider determines when it will accept requests again.

- 2027-01-02 UTC. Share lesson authorization with Live. An authorized learner
  can transcribe from an old control. The upload needs no question identifier
  or saved attempt. Keep answer and follow-up checks on submission.
  Keep the provider deadline independent of UI cancellation. A timed-out
  transport holds its capacity until it stops.

- 2027-01-01 UTC. Use the renderer's `renderInputActions` hook for each
  editable answer and ordinary follow-up. Keep the `insertText` callback from the start of capture
  so the renderer can reject an outdated draft. Discard the result if the
  selection moves. The learner remains in control of submission.

- 2027-01-01 UTC. Route transcription through the same API proxy as image
  uploads. Keep login, body limits, private responses and access checks in
  the API. The proxy reports its internal port. Use browser same-origin
  metadata for mapped ports or the configured learner origin.

- 2027-01-01 UTC. Use one deployment model without a course switch.
  Keep permissions tied to the input. An editable
  answer retains its own permissions even when follow-ups are disabled.
  Imported courses and teacher edits cannot select a model.
  Ignore usage fields in responses.

- 2026-12-30 UTC. Limit dictation to inserting text at the current selection.
  The existing composer owns submission, choices, attachments and question
  targeting. Dictation never invokes a submit handler or activates a button.

## Outcomes & Retrospective

The learner course and history reads issue the same queries with and
without dictation. Browser coverage includes moving the selection during
transcription and submitting sibling answers one at a time across a mobile reload. The course tables remain unchanged.

## Context and Orientation

The model binding lives under `flaskr.api.dictation`. The API checks lesson
access. MarkdownFlow owns the answer draft and
submission. See
[operator setup](../../../INSTALL_MANUAL.md#course-dictation).

## Plan of Work

Authorize the requested lesson, validate the recording and return the transcript.

## Concrete Steps

Use simulated providers and a test database to verify lesson access,
repeated uploads and the absence of billing writes. Run the answer and
follow-up dictation Playwright suites against the learner app.

## Validation and Acceptance

Changing the deployment model takes effect on restart. Course settings and
exports contain no ASR configuration. Verify the provider, model, one
outbound request and WAV integrity. Cover lesson access, draft preview permissions,
provider rejection and cleanup. Exercise both written inputs,
including cancellation, microphone ownership, editing, one submission and
analytics failure. Compare the input and surrounding row on desktop and mobile
during microphone startup, recording and transcription. Verify that cancellation,
failure and empty results restore the original dimensions and that Stop inserts
editable text with normal autosizing.

## Idempotence and Recovery

Clear `DICTATION_MODEL_ID` and restart to disable dictation.
Provider failures preserve typing. A failed or abandoned recording is discarded.

## Interfaces and Dependencies

Both composers upload PCM to the authenticated lesson transcription endpoint.
Only editable text returns to the client. See
[operations](../../references/course-dictation.md) for deployment details.

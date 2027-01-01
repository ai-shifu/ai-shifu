# Dictate written course inputs

## Purpose / Big Picture

One model per deployment lets learners dictate written follow-ups and
lesson answers. Learners can edit the draft before submitting it through
the existing written input path. [Spec and acceptance criteria](https://github.com/LollaFox/ai-shifu/issues/48).

## Progress

- [x] 2026-12-22 UTC. Verified transcription with simulated providers, including [DashScope](https://github.com/LollaFox/ai-shifu/issues/51).
- [x] 2026-12-22 UTC. Authorize uploads and enforce shared quotas in [#53](https://github.com/LollaFox/ai-shifu/issues/53).
- [x] 2026-12-22 04:23 UTC. Integrate follow-up capture in [#55](https://github.com/LollaFox/ai-shifu/issues/55).
- [x] 2026-12-22 04:39 UTC. Integrate editable lesson answers in [#56](https://github.com/LollaFox/ai-shifu/issues/56).

- [x] 2026-12-22 04:58 UTC. Resolved the acceptance and standards review for lesson access, active answer controls, bounded Redis operations, provider transport and telemetry. Verified the authenticated cleanup paths through both nginx configurations and repaired the Ask typewriter test dependency.

- [x] 2026-12-22 11:09 UTC. Checked resumed attempts, draft previews, configuration errors and microphone recovery.

- [x] 2026-12-30 07:11 UTC. Removed the recorder submission path. Verified that stopping only edits the draft and that ordinary submission still works.

- [x] 2027-01-01 UTC. Verified both input paths with the deployment model and kept course storage unchanged.

- [x] 2027-01-01 UTC. Removed transcription accounting. Confirmed that both preview and published lessons return text without creating usage records.

- [x] 2027-01-01 UTC. Reused the microphone waveform and MarkdownFlow input
  action. Verified shared course fixtures on desktop and mobile. Removed the
  extra gateway CI step and the prototype settings checks.

## Surprises & Discoveries

- LiteLLM provider transforms and its OpenAI transport helper work without
  global payload callbacks. DashScope needs its native speech path and
  returns the transcript in `output.text` or top-level `text`.
- Looking up course settings during lesson loads added eleven SQL statements
  and a Redis probe in a resumed lesson. The API now reports local model
  availability and checks lesson permissions and quotas on upload.
- Both inputs use the authenticated upload route. It checks the
  request transport origin or configured deployment origin. Redis reserves
  both quotas in one script before the provider call. An uncertain reservation prevents dispatch.
- The Live Ask capture worklet already converts microphone samples to 16 kHz
  mono PCM. Dictation drains its final partial frame, releases capture before
  upload and treats a stale transcript as a discarded draft edit.
- MarkdownFlow now exposes the same input action in reading and listening
  modes. Listen binds the answer by the player's reported block because
  loading a marker sequence can reset the playback index.

## Decision Log

- 2027-01-01 UTC. Merged history identifies the current attempt independently
  of the speech provider. Reuse the existing lesson access and targeted answer
  checks on upload so a restarted or incompatible session cannot spend quota.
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

- 2027-01-01 UTC. Use one deployment model without a course switch. Check
  Redis only on upload and keep permissions tied to the input. An editable
  answer retains its own permissions even when follow-ups are disabled.
  Imported courses and teacher edits cannot select a model. The quota counters
  protect provider capacity. Ignore usage fields in responses.

- 2026-12-30 UTC. Limit dictation to inserting text at the current selection.
  The existing composer owns submission, choices, attachments and question
  targeting. Dictation never invokes a submit handler or activates a button.

## Outcomes & Retrospective

The learner course and history reads issue the same queries with and
without dictation. All 39 browser cases passed, including moving the
selection during transcription and submitting sibling answers one at a
time across a mobile reload. The course tables remain unchanged.

## Context and Orientation

The model binding lives under `flaskr.api.dictation`. The API checks lesson
access and reserves quota. MarkdownFlow owns the answer
draft and submission. See
[operator setup](../../../INSTALL_MANUAL.md#course-dictation).

## Plan of Work

Check the input against the retained attempt, authorize the requested lesson,
admit one invocation and return the transcript.

## Concrete Steps

Use simulated speech providers, isolated Redis and a test database to verify
quota admission, lesson access and the absence of billing writes. Run the answer and
follow-up dictation Playwright suites against the learner app.

## Validation and Acceptance

Changing the deployment model takes effect on restart. Course settings and
exports contain no ASR configuration. Verify the provider, model, one
outbound request and WAV integrity. Cover revision-specific authorization,
quota races and cleanup. Exercise both written inputs,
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

# Dictate written course inputs

## Purpose / Big Picture

Let learners dictate follow-ups and editable lesson answers. Teachers control
availability per publication. The operator selects one site model as described
in the [site dictation revision](site-dictation.md). The learner can edit the draft before submitting it through the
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

- Operator copies already use the draft clone, which carries both raw
  dictation switch. JSON export and import need explicit handling. The
  destination supplies the model.
- The authenticated route is shared by both written inputs. It derives the
  model from the current publication or authorized draft and checks the
  request transport origin or configured deployment origin. Redis reserves
  both quotas in one script before the provider call. An uncertain reservation prevents dispatch.
- Existing charge reports use billable usage or settled ledger entries. The
  independent worker writes type `1103` with `billable = 0` after each executed
  invocation. The JSON metadata preserves nullable provider quantities and the
  full configured identifiers when they exceed the existing column widths.
- The Live Ask capture worklet already converts microphone samples to 16 kHz
  mono PCM. Dictation drains its final partial frame, releases capture before
  upload and treats a stale transcript as a discarded draft edit.
- MarkdownFlow has no action slot in its answer input. The answer control
  mounts in the existing input group and dispatches an input event.
  Listen binds the answer by the player's reported block because
  loading a marker sequence can reset the playback index.

## Decision Log

- 2027-01-01 UTC. Route transcription through the same API proxy as image
  uploads. Keep login, body limits, private responses and access checks in
  the API. The proxy reports its internal port. Use browser same-origin
  metadata for mapped ports or the configured learner origin.

- 2026-12-31 UTC. Site dictation supersedes the prototype catalog, slot
  settings and fallback instructions below. Retain the activation switch.

- 2026-12-30 UTC. Limit dictation to inserting text at the current selection.
  The existing composer owns submission, choices, attachments and question
  targeting. The pinned answer renderer offers no custom action slot, so
  its adapter adds a microphone beside the mounted textarea and reports an
  input event. It never invokes a submit handler or activates a button.
- Skip microphone access and readiness checks on history reads when the
  deployment has no ready transcription catalog.

- 2026-12-21 UTC. Snapshot the deployment catalog when model routes are
  registered. Share slot membership and fallback rules with text. Select
  against known bindings before checking readiness.
- 2026-12-21 UTC. Use LiteLLM's one-shot OpenAI SDK transport with retries and
  redirects disabled. Keep vendor diagnostics out of the adapter result.

- 2026-12-22 UTC. Keep the applied prototype revision and initialize all
  course revisions to off and slot 1. Trial administrators who want to restore
  choices export the old physical IDs before upgrade and select the slots
  explicitly afterward. See the operator setup guide for rollback.

- 2026-12-22 UTC. Supersede the original recording controls in the spec.
  Keep Cancel, the level meter, and Stop in one row. Keep the editor
  mounted throughout capture and transcription. Collapse only multiline
  text and let the original editor size the restored or updated draft.
  The recording bar has no separate disclosure row. The operator guide
  continues to document provider handling of audio.

- 2026-12-22 UTC. Supersede attempt-specific dictation in the original spec.
  Read the current publication or authorized draft during lesson access checks.
  Keep the attempt source for content, history, progress and input permissions.
  Reject disabled or unresolved dictation before quota admission. Once admitted,
  finish with the same model even if a teacher republishes during transcription.

## Outcomes & Retrospective

The numbered catalog and OpenAI transport have simulated HTTP regression
coverage. The surrounding text, Live and course model selection regressions
also pass. The dev, latest and pinned Compose files validate with the new
environment template. DashScope and a synthetic raw-audio adapter passed
the provider and catalog suite, including configuration-only rebinding.
Authenticated upload tests verify pinned content, preview permissions and
provider dispatch. Disposable Redis races exercise the two allowances.
Both standard nginx configurations forward a maximum-length multipart
recording and clean up client uploads. The API rejects oversized bodies
before parsing files and returns error code `413` in its usual response. No live
transcription requests were made. Chromium exercised keyboard capture,
selection insertion, attachment-safe editing, duplicate activation, silent
recordings, cancellation during upload, course and lesson availability, localized
permission denial and quota rejection. Jest exercised the elapsed recording
and upload deadlines, stale lesson changes, Live ownership and analytics.
Reading and listening browser tests verified answer dictation with follow-ups
disabled, editable Stop, manual submission with authored variable, choices and
attachments, cancellation, mode changes, localized denial, silence and Live
microphone ownership.
Republication tests cover both inputs, a change during an admitted call,
unpublished changes and restoration without resetting progress. Browser
tests cover microphone visibility on reload and localized rejection while
preserving typed drafts. Answer analytics tests covered guest activation,
preview exclusion, terminal outcomes, tracking failure and stale drafts.

Review regressions verify free normal lessons without an order, rejection after
a paid order is deleted, and completed or advanced attempts. Stalled Redis
returns history with dictation unavailable and fails admission on one attempt.
Both provider transports cancel a slow exchange at the shared deadline.
Both nginx configurations leave no multipart temp files after accepted,
oversize, invalid PCM, provider failure, timeout, and client disconnect
paths. Stop drains the last partial frame before upload.
Identity replacement settles the dictation under its original analytics
identity. Dictation alone produces no submission event.

## Context and Orientation

The model binding lives under `flaskr.api.dictation`. The course editor
reads availability without learning the model identity. See
[operator setup](../../../INSTALL_MANUAL.md#course-dictation).

## Plan of Work

Bind the deployment model and transcription adapter. Connect it to the course
revision and transfer paths. Check the retained input against the attempt
and use the current course settings to admit a single invocation. Connect
the two learner inputs to that service and record provider usage and
analytics at the defined boundaries.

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

`get_dictation_model(app)` supplies the site model. Course settings persist
`dictation_enabled` and report read-only `dictation_status`.
`require_requested_lesson_access` returns the current authorized publication
or draft. Both the history reader and the upload route use that course for
dictation. `resolve_lesson_source` still supplies the retained teaching source
for follow-up permissions, lesson history and input validation.
A resolved adapter accepts WAV bytes and a timeout in seconds and returns a
transcript with optional provider-reported usage or a categorized failure.

The learner upload route is
`POST /api/learn/shifu/<course>/follow-up/<lesson>/transcription`. It accepts
multipart PCM and returns only `data.text`. An empty string is a valid no-speech
outcome. Course information supplies `dictation_enabled`. For started lessons,
history checks current availability and access, and identifies active
persisted elements with `is_dictation_anchor`. The browser can restrict
course availability with these checks. A stale lesson cannot enable the
microphone after the server rejects a recording. See
[operations](../../references/course-dictation.md) for deployment details.

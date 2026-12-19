# Follow-up dictation

## Purpose / Big Picture

Learners can speak into a draft or send a spoken question through the normal
text path. [The design](../../design-docs/learner-follow-up-dictation.md)
owns the interaction and analytics contract.

## Progress

- [x] 2026-12-17 07:22 UTC — Checked the #3543 baseline, provider transport and access rules.
- [x] 2026-12-17 07:35 UTC — Added bounded transcription and recording controls.
- [x] 2026-12-17 07:41 UTC — Verified submission, cancellation, limits and lesson access.

- [x] 2026-12-17 08:58 UTC — Verified that dictation fits the existing composer and identified the separate lesson-answer path.
- [x] 2026-12-17 09:03 UTC — Enabled dictation on editable lesson answers and required a configured model.
- [x] 2026-12-17 09:07 UTC — Verified eligibility, unchanged answer width, delivery and Voice Chat independence.

## Surprises & Discoveries

The Voice Chat meter includes playback and silence animation. The dictation
waveform must use the learner's input samples alone. A browser test exposed
a cursor reset when discarding and recording again. Restoring the selection
after recording keeps the next transcript in the right place. MarkdownFlow
owns its answer fields and Send controls. Keep those controls responsible
for serialization.

## Decision Log

Determine dictation eligibility from the active attempt's saved elements
when restoring a lesson. Use the history reader's existing rows and progress
ranking. Keep authorization in the transcription route and preserve typed
input on display-only and earlier feedback. Regression coverage includes
mixed attempts, event sequence gaps and switching from listening to reading.

Use the existing PCM16 worklet with explicit final-frame delivery. Wrap
validated samples in a WAV container on the server. A two-minute cap bounds
the upload and the provider cost. At the limit, return to editing.

## Outcomes & Retrospective

A mocked HTTP transport verified the model and multipart request. The
focused backend and frontend checks passed, including quota handling and
discard during a pending Send. At 360 and 960 pixels, Chromium captured
synthetic microphone input, discarded one take without upload, stopped a
second into a draft and sent a third exactly once with a stub transcript.
The five existing voice browser tests passed. Type checking reproduced the
same nine errors on the unmodified baseline. Recognition quality and real
devices still need evaluation on an enabled deployment.

The nickname answer measured 500px on desktop and 300px at a 360px viewport
with or without the dictation controls. Chromium confirmed that Stop edits and
Send keeps the original variable binding. The API rejected missing models and
non-text controls before transcription. No paid provider calls were used.

## Context and Orientation

AskBlock owns the draft in the read and listen views. Its two submission
paths already own history and keyboard behavior. The learning service owns
lesson authorization and the shared provider resolver owns model routing.

## Plan of Work

Gate the feature in runtime config, enforce access before paid calls, add
microphone-only capture and cover both input variants with tests.

The answer input reuses the same capture hook, access checks and quotas.
Check the actual editable control and the current interaction anchor in
reading and listening modes. Require a configured model before enabling
either dictation path and keep the Voice Chat microphone independent.

## Concrete Steps

Use the repository Python checks, run the learning route tests from src/api
and the AskBlock, audio and configuration tests from src/web.

## Validation and Acceptance

Check that Stop edits, Send submits once, pauses keep recording, muted calls
exclude dictation, late completions cannot submit, and invalid uploads never
reach the provider. Check the UI with synthetic audio.

## Idempotence and Recovery

Keep the draft on errors and reject stale completions. No automatic retries
on uncertain provider or question submissions. Disable via
`FOLLOW_UP_DICTATION_ENABLED` without changing lesson settings.

## Interfaces and Dependencies

Use the shared request client, the authenticated learning routes, existing
cache counters, LiteLLM and the OpenAI file transcription API. No migration.

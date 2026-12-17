# Let students speak and type in one GPT Live dialogue

## Purpose / Big Picture

Implement [fork spec #37](https://github.com/LollaFox/ai-shifu/issues/37) and
its seven tickets. A learner can finish a thought through an acknowledgment,
switch to typing, hear the reply and reopen exactly the displayed dialogue.

## Progress

- [x] 2026-12-17 08:31 UTC — Isolated fork baseline `3bc2e6fac`, reviewed tickets and the pinned Codex source.
- [x] 2026-12-17 08:36 UTC — Defined the [analytics contract](../../product-specs/gemini-live-follow-up-analytics.md) and reproduced the read-only composer.
- [x] 2026-12-17 08:49 UTC — Verified dialogue, typed input and account ownership through browser and server tests.
- [x] 2026-12-17 08:56 UTC — Exercised failed registration, resumed indexing and the authorization deadline during slow handover.
- [x] 2026-12-17 09:00 UTC — Passed the repository hooks and committed the implementation.
- [x] 2026-12-17 09:06 UTC — Reviewed standards and spec independently against fork baseline `3bc2e6fac`.
- [x] 2026-12-17 09:14 UTC — Verified the corrections in the complete learner browser suite and web unit suite.
- [x] 2026-12-17 09:52 UTC — Reproduced and corrected the typed startup, mute and ownership failures from [PR #45](https://github.com/LollaFox/ai-shifu/pull/45).

## Surprises & Discoveries

The Live transport supplies timed fragments. Codex also receives speaker
completion. The browser needs separate local estimates. A data-channel
receipt can arrive after speech. The client must keep listening while a
receipt is outstanding.

## Decision Log

- Port the active speaker slots, append-only final suffix and typed
  boundary from [Codex](https://github.com/openai/codex/blob/e60b55735945164ca1680d3c9d94c7ed8fdce86b/codex-rs/core/src/realtime_history.rs).
  Preserve the lesson's audible typed replies. Each student entry opens an
  exchange with zero or more teacher messages.
- Start fixes the initial context. A later question is serialized behind
  setup. Only an oversized formatted update needs a replacement. Keep the
  20-message history window. Startup token budgeting and crash recovery
  remain separate work.
- Keep service capacity accounting independent from current account
  ownership. Count three successful long-question replacements in a rolling
  15 minutes for each student account across all courses and devices.

## Outcomes & Retrospective

The learner loopback exercises real Chromium media and a simulated provider.
All 114 browser checks and 4,341 web unit tests passed. The broad backend
run and environment-corrected reruns covered 16,868 distinct passing tests
and 25 optional skips. Checks included isolated Redis contention and MySQL
persistence. The final provider and route changes passed 361 focused server
tests. Lint passed. Type checking reported the same eight unrelated errors
in existing navigation and lesson tests, with no new diagnostics.

### Standards review

The review identified five contract issues and four maintainability concerns.
The writer and transcript now share the same report sizing code. If a
caption would exceed the 60 KiB transport budget, the per-message bound
or the 200-turn session limit, the client stops before displaying that
caption and saves the visible prefix.
Preflight a typed turn before dispatch so its draft survives a full session.
Matched receipts and rejections remain measurable while paused or after a
later question. Cancellation and excluded populations have browser coverage.
New translation keys use lowerCamelCase. The provider registry owns admission
mode and registration policy. Shared acknowledgment and quiet measurement
code remove duplicate branches. Lifecycle names distinguish the current
attempt, predecessor and candidate.

### Spec review

Eight findings led to these corrections. Follow a lost request by its ID
during the bounded admission window and retire only that offer if it issues.
Preserve the session when hiding during a microphone prompt or handover.
Permission denial leaves typing available. Freeze both media directions
while provisioning from the exact visible snapshot, then restore the same
tracks only on a verified refusal. Keep Gemini's existing draft comparison.

Use decoded quiet and queued caption timing to recognize interruptions and
fresh replies. A fresh input caption can precede local microphone detection.
Recalibrate unpublished speech on later playback. Once a new student message
appears, an unseen interrupted teacher caption cannot be inserted above it.
Preserve the first-display order of all other replies.

### Pull request review

On the original branch, Chromium received zero input packets on a typed
start and joined two distinct questions across a muted answer. The browser
now sends generated silence until the learner enables capture. The initial
question stays in the startup context once, as described in the
[Live startup guide](https://developers.openai.com/api/docs/guides/live-conversations#greet-before-the-caller-speaks).
On replacement, the server reads saved dialogue from lesson history and
appends only the unsaved messages that the client supplies.

A status check can arrive before a lost offer reaches Redis. Follow missing
and pending results for up to 15 seconds without resending the question.
Preserve the server's pending status and retry hint internally.
Keep the draft editable during cleanup. A manual retry waits for the check
and verifies ownership before submitting a new offer. Only an identified
GPT owner can be replaced by GPT.

Repeated Chromium runs also exposed microphone samples queued across Send.
During setup these created an empty question that hid the actual reply in
7 of 16 runs. The client waits 120 ms before accepting a new onset from the
meter alone after Send. It still accepts fresh timed captions immediately.
All 16 repetitions passed after the fix.

### Timing evidence and limits

Local synthetic speech produced an 832 ms mid-question pause, a 640 ms
teacher clause break and a 422 ms acknowledgment. The starting thresholds
are 1,200 ms of measured learner quiet (480 ms after terminal punctuation),
720 ms for the teacher and 320 ms of grace after a caption. Playback
suppression checks 220 ms of decoded silence. A distinct onset after at
least 65 ms of measured quiet can resume earlier outside the interrupted
caption intervals. Missing samples cannot prove silence. RTP carries no
per-reply identity here. A teacher caption can span up to 220 ms of measured
quiet within one reply. After a measured breath, the next phrase can lead
its playback window by up to 80 ms if at least half the phrase reaches
playback and its end was audible. After a deliberate mute, the next learner
onset opens a new question if one teacher reply played for at least 720 ms
during mute. A gap over 120 ms resets that count so separate acknowledgments
cannot combine into a longer answer. Pre-mute captions get up to one
second to reach their original message before new speech. Short answers,
long acknowledgments and continuous audio across interruptions remain
ambiguous. No paid calls were made. The running
update tokenizer assumes `o200k_base`. Total startup token budgeting,
compression and crash recovery remain out of scope.

## Context and Orientation

The learner composer lives under `src/web/src/app/c/[[...id]]/components/chat`.
The GPT controller, WebRTC peer, transcript and ordered writer live under
`src/web/src/components/live-follow-up`. The learn service in
`src/api/flaskr/service/learn` owns admission, history and the provider.

## Plan of Work

Use the existing ordered writer and history reader for #38. Separate
reservations from active ownership for #39. Replay overlapping speech and
interruptions for #40–41. Enable typed starts and updates for #42–43 and
connect the replacement operation to both ends for #44.

## Concrete Steps

Run focused Jest and pytest tests in the corresponding package directories.
Run `npm run test:e2e -- live-voice-session.spec.ts` from `src/web` for the
loopback media flow. Check type errors against baseline, run full suites,
then run repository harness, boundary checks and hooks.

## Validation and Acceptance

Reopen unanswered questions, repeated replies and interrupted answers in
display order. Compare actual microphone tracks, audible playback, typed
payloads, connection counts and recovered drafts. Race student starts and
last-slot reservations in isolated state. Keep Gemini and written courses
working. Use synthetic speech for timing and record any unverified cases.

## Idempotence and Recovery

Match saves by session, exchange and message identity. Look up ambiguous
operations by request ID. Refusal leaves the old call usable. Failure after
handover ends the call and retains the draft for manual Send.

## Interfaces and Dependencies

Use the existing Live REST and WebRTC transports, adding initial question,
replacement and registration fields. Size the complete formatted
`session.thinking.append` content with the o200k_base tokenizer. Keep
receipts, actual playback, analytics and durable saves independent.

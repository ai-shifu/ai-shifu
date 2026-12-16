# One saved exchange for a long GPT-Live question

## Purpose / Big Picture

Start a fresh WebRTC session with the microphone off for oversized input. Preserve one
learner question and its explanation across gaps in caption delivery.

## Progress

- [x] 2026-12-16 12:15 UTC: Reproduced caption gaps with a simulated peer.
- [x] 2026-12-16 12:19 UTC: Verified full initial input, draft handling and replacement.
- [x] 2026-12-16 12:23 UTC: Verified delayed captions, interruption and quota checks.

## Surprises & Discoveries

The default credential ledger outlives the closed session. The timer measures
caption arrivals and can expire while the tutor is answering.

## Decision Log

Keep the existing text submit event and its allowlisted payload once per
learner submission. Use existing connection attempt and result events per
connection. Never put question content in analytics or admission metadata.

## Outcomes & Retrospective

A simulated 15-second pause kept the explanation together. The route
suite and disposable Redis and MySQL tests passed. In a paid GPT-Live
test with synthetic lesson data, a fresh connection accepted a 5,508-character
question. Closing the tab produced one report. Reopening the local lesson
database returned the full question and 1,960 characters of answer text,
matching the reported captions after whitespace trimming. The turn was
marked interrupted, so full audio playback was unverified. No live Gemini
check was run. An abrupt crash before finalization can lose the in-memory turn.

## Context and Orientation

The session API checks course access and builds history. The learner hook
owns admission, draft acknowledgement, transport and ordered writes.

## Plan of Work

Test the GPT request, then simulated WebRTC and credential replacement.
Keep Gemini behavior and ordinary short input unchanged.

## Concrete Steps

Run pytest for Live routes and Redis admission, then Jest for learner chat,
type checks, lint, architecture and repository checks.

## Validation and Acceptance

One full question ends the initial input. Delayed captions extend the same
answer. The next question, pause or end flushes one ordered report.

## Idempotence and Recovery

Preserve the draft on startup failure and never replay ambiguous requests.
Wait for previous history before starting a successor.

## Interfaces and Dependencies

See the [Live contract](../../references/gemini-live-follow-up.md).

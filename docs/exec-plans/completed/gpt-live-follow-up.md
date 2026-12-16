# GPT-Live as a course follow-up option

## Purpose / Big Picture

Teachers can select GPT-Live or Gemini Live for spoken follow-ups without
changing the primary teaching model. A GPT-only installation needs no Google key.

## Progress

- [x] 2026-12-16 09:22 UTC: Inspected course settings, admission, transport,
  transcript persistence, OpenAI WebRTC documentation and neighboring tests.
- [x] 2026-12-16 09:42 UTC: Implemented independent model selection and session
  setup. Kept both transports on the shared admission and turn-report paths.
- [x] 2026-12-16 09:44 UTC: Verified offline behavior, isolated Redis and
  MySQL integration, and a paid GPT-Live browser connection.

## Surprises & Discoveries

GPT-Live returns an SDP answer and timed transcript fragments without turn-end
events. A catalog request returned a region error, while direct session
creation succeeded. Chromium required a muted media element for decoding
and a silent outbound track to keep typed input working without mic access.

## Decision Log

Keep the existing Gemini token and socket path. Reuse ask_model, live_voice,
server-bound context, Redis ownership, and the turn writer. Require explicit
GPT enablement because sessions incur duration charges. Leave existing courses
and teacher permissions unchanged. Use the analytics contract in
[Live analytics](../../product-specs/gemini-live-follow-up-analytics.md).

## Outcomes & Retrospective

The teacher picker saved GPT-Live with the selected voice. A Chromium test
used the server exchange and browser audio and connection modules against
OpenAI. A typed question and a different synthetic spoken question produced
the correct answers, two audio outputs and two distinct turn reports. The
session acknowledged closure and released media. This test did not exercise
a physical microphone or the entire deployed app. Gemini verification was
offline because no key was available. Its separate provider and hardware
acceptance stays in the [Gemini plan](../active/gemini-live-voice-follow-up.md).

The focused suites passed 589 web and 491 API tests. The separate 95-test
Redis/MySQL run covered the 87 skipped integration cases. Type checking,
lint and the architecture check with the Live changes passed. The full
checkout had unrelated cross-route imports in the card preview.

## Context and Orientation

The follow-up catalog feeds ShifuSetting. Live routes resolve the course before
minting. The controller owns audio, admission, and turn reports in all modes.

## Plan of Work

Remove single-provider assumptions from selection and attribution. Isolate
OpenAI signaling and media. Verify saved choices, disabled behavior, transcript
handling and cleanup with both providers represented in tests.

## Concrete Steps

In src/api run `python -m pytest tests/service/learn/test_live* tests/service/learn/test_gemini_live_token.py tests/test_llm_routing.py`.
In src/web run `npm test -- --runInBand src/components/live-follow-up/ src/components/shifu-setting/ src/lib/live-voice-follow-up.test.ts`.
Use [the setup guide](../../references/gemini-live-follow-up.md) for a
paid check with synthetic input. End the connection after both answers.

## Validation and Acceptance

A GPT-only course should submit an offer after user action, hear a response,
retain transcripts, and release media. No OpenAI secret should reach the browser.
Existing Gemini selection and session tests must still pass.

## Idempotence and Recovery

Disable GPT_LIVE_ENABLED to stop new sessions. Retain saved selections,
admission leases and history. Never retry an ambiguous paid request.

## Review follow-up

Devin's four findings on [PR #3542](https://github.com/ai-shifu/ai-shifu/pull/3542)
share the same GPT-Live caption and playback path. Each fix starts with a
failing regression. Test delayed captions after short typed and spoken input,
new speech overlapping the tutor while earlier speech captions arrive late,
old output around a matched typed acknowledgement, and the WebRTC playback
gain across pause, resume and fresh typed or spoken input. The follow-up
uses simulated provider events and an audio graph test. The fifth commit
removes the caption timer and derives speaking state and text interruption
attribution from WebRTC playback. In headless Chrome, a local WebRTC pair
played synthetic audio through a 2.2-second caption gap. The indicator stayed
active through the gap, cleared on silence, and the next explicit boundary
saved both captions as one answer. The paid provider and physical microphone
were not exercised for the follow-up fixes.

## Interfaces and Dependencies

Use OpenAI Live sessions over WebRTC. Keep project credentials in Flask.
No new schema, SDK or transport service is needed.

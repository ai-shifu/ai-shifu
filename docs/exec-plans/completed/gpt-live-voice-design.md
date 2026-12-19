# Redesign GPT Live for spoken follow-ups

## Purpose / Big Picture

Give learners the same Start, microphone mute and End controls with either Live model. A learner who mutes should still hear the teacher. Let each provider interpret its own audio and conversation events independently.

## Progress

- [x] 2026-12-17 01:18 UTC — Compared [voice UI #3543](https://github.com/ai-shifu/ai-shifu/pull/3543) at `83834591c` with [draft #3542](https://github.com/ai-shifu/ai-shifu/pull/3542) at `22112912a`. Reviewed all 28 draft review threads and the two UI threads.
- [x] 2026-12-17 01:20 UTC — Traced authoring and learner model selection. Recorded provider independence.
- [x] 2026-12-17 01:28 UTC — Confirmed one Live provider at a time, shared controls, spoken transcripts and microphone permission before paid setup.
- [x] 2026-12-17 01:36 UTC — Selected Text or Live, one session per user, shared transcript storage and separate provider context. Record provider attribution for shared analytics.
- [x] 2026-12-17 01:38 UTC — Verified the account-wide limit. Keep existing server ownership, replacement, expiry and quota rules for both providers.
- [x] 2026-12-17 01:41 UTC — Confirmed disabled Start with a caption on other Live screens and separate turns for spoken interruptions.
- [x] 2026-12-17 01:42 UTC — Match Gemini when a learner hides the tab and returns.
- [x] 2026-12-17 01:46 UTC — Count a spoken acknowledgment as a full GPT answer. Assign older Live transcripts to Gemini and end GPT sessions on connection failure without retrying.
- [x] 2026-12-17 01:50 UTC — Confirmed the 15-minute GPT session limit and recorded [what v1 excludes](#out-of-scope-for-v1).
- [x] 2026-12-17 02:12 UTC — Began [implementation of #34](https://github.com/LollaFox/ai-shifu/issues/34). Defined the provider analytics contract and captured the UI base type-check results.
- [x] 2026-12-17 02:19 UTC — Added the course picker, provider-specific admission and history filtering. Verified GPT-only and Gemini-only configurations with simulated credentials.
- [x] 2026-12-17 02:35 UTC — Verified settings, provider-scoped context, account ownership and real voice controls in Chromium. Repeated interruption checks against a loopback peer.
- [x] 2026-12-17 02:36 UTC — Completed the initial offline acceptance scope of [#34](https://github.com/LollaFox/ai-shifu/issues/34).
- [x] 2026-12-17 02:50 UTC — Addressed the code review of `ded73b121`. Rechecked playback intervals, manual restart, admission ownership, recovery of outstanding writes and analytics with simulated peers.
- [x] 2026-12-17 03:00 UTC — Ran four approved paid GPT sessions with synthetic speech. Corrected the timing issues from the first two and verified both cases on fresh connections.

## Surprises & Discoveries

The UI base starts connecting before [microphone permission resolves](https://github.com/LollaFox/ai-shifu/blob/83834591c/src/web/src/components/live-follow-up/use-live-voice-follow-up.ts#L2101-L2126). A denied mic leaves a connection usable for keyboard input while the [End button requires an attached microphone](https://github.com/LollaFox/ai-shifu/blob/83834591c/src/web/src/components/live-follow-up/LiveVoiceFollowUpControls.tsx#L89-L112). Copying that sequence to voice-only GPT could leave a paid session running without a visible End action.

### Standards

1. [The learn module](../../../src/api/flaskr/service/learn/AGENTS.md) assigns provider logic to adapters. The [draft route](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/api/flaskr/service/learn/live_follow_up_routes.py#L865-L901) chooses handshake details and classifies provider failures itself.
2. The [analytics contract](../../product-specs/gemini-live-follow-up-analytics.md) counts a played answer. The [GPT turn writer](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/web/src/components/live-follow-up/gpt-live-connection.ts#L309-L320) puts all captions in both transcript fields. A caption received before any audio plays can count as an exchange.
3. Design concern. [GPT imports Gemini conversation types](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/web/src/components/live-follow-up/gpt-live-connection.ts#L1-L14). The same controller manages both transports, caption handling and typed restart decisions. Model checks recur in configuration, tracing and persistence. Each change risks affecting the other provider.

### Spec

1. [Delayed learner speech](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/web/src/components/live-follow-up/gpt-live-connection.ts#L183-L219). If the learner's second caption arrives after the second answer, the first question can receive both answers. Compare the [spoken interruption thread](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4946657611).
2. [Pause and resume](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/web/src/components/live-follow-up/gpt-live-connection.ts#L163-L181). Delayed input and output that begin exactly at the previous recorded endpoints can pass both timestamp checks and reopen old audio. This is distinct from microphone mute, which must leave output alone.
3. [Manual End then Start](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/web/src/components/live-follow-up/use-live-voice-follow-up.ts#L1470-L1504). With rotation enabled the same page can request history while the last save is pending. The [automatic renewal fix](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4947178185) depends on retaining the audio context.
4. [Close during expiry](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/web/src/components/live-follow-up/use-live-voice-follow-up.ts#L1386-L1395). The draft reports a network failure even when expiry is due. The UI base distinguishes expiry and preserves mute across eligible renewals.

These are static findings. The three standards findings include one design concern. Of the four behavior findings, the main conversation risk is saving an answer against the wrong learner question. The main standards risk is counting unheard answers.

## Decision Log

- Start from the fork's `codex/voice-ring` branch. Use draft #3542 for comparison and edge cases only.
- [Separate GPT and Gemini session logic](../../adr/0001-independent-live-providers.md).
- Use the second teacher settings layout, **Text or Live**. The teaching model stays independent. Under Follow-ups, Text shows the existing text model picker. Live voice shows a single Live model picker, then a voice picker restricted to that model. The editor cannot select both Live providers.
- [Share saved transcripts and isolate each provider's context](../../adr/0003-live-transcript-context.md). The learner can reread both providers' exchanges in the same lesson history. All legacy Live transcripts belong to Gemini. Assign them that identity without verification. Ordinary text history is unaffected.
- [Keep the existing account-wide limit](../../adr/0002-one-live-session-per-user.md) across courses, providers, tabs and devices. Do not add a device quota, provider quota or new replacement exception. Keep the original controls on the active screen. Other Live screens that detect this session keep the Start waveform visible, gray and disabled. Put a brief caption inside the input area. Suggested copy is “Live is already active elsewhere.” Preserve any draft and never substitute a send arrow in this state. Ordinary text courses are unaffected.
- Use common Live analytics definitions. Attribute provider-specific counts with the bounded field `live_provider` using `openai` or `google`. Treat older events without a value as unattributed. Keep all conversation content and media out of analytics.
- Match Gemini when the lesson tab becomes hidden. Stop microphone capture and teacher playback, discard the unplayed part of the answer and retain the session while valid. Returning to the tab alone cannot activate the microphone. Explicit resume rechecks ownership. Closing the page ends the local session.
- A spoken GPT acknowledgment such as “Mm-hmm” is a complete answer even if it lands in the middle of the learner's sentence. Keep it with the words spoken before it. The learner's next words start a new question, even if they finish the same sentence. No minimum answer length or semantic completeness check applies. Use the order of speech to place turns. Caption delivery order alone does not establish who spoke when.
- When a new spoken question interrupts a teacher reply, stop playback immediately. Retain only the part already played with the previous question. Start a new exchange for the interruption and keep late fragments of the previous answer out of it. Each provider handles this independently.
- Use the same visible Start, microphone and End controls. Muting silences only the learner. End works while muted.
- End GPT Live at the existing 15-minute server deadline, including while muted or paused. Save the available transcript, release the microphone and connection, and wait for the learner to press Start again. The deadline runs from admission. Speaking, muting and pausing do not reset it. Gemini keeps its existing renewal behavior.
- If GPT setup or an established GPT connection fails, end the attempt, stop audio, release the microphone and preserve available history. No automatic retry, reconnect, provider fallback or replay of learner input. A new attempt requires an explicit Start and stays subject to normal admission. Gemini's existing recovery rules continue unchanged.
- Require a working microphone before requesting a paid GPT session. Cancellation or denial returns to Start. A late permission result must not open a cancelled session.
- Keep spoken captions, turn grouping and transcript history in the voice prototype.

## Out of scope for v1

| Feature or change | Decision and references for future work |
| --- | --- |
| Typed questions in GPT Live | GPT starts from the microphone only. Skip keyboard starts, typed interruptions, mixed speech and text, and text tests. Leave ordinary text and Gemini input behavior intact. See the [late caption](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4946277822) and [overlapping speech](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4947246350) cases before adding typed input. |
| Long typed questions | Omit the draft's tokenizer, initial question, replacement connection and special restart allowance. Revisit [draft preservation and session retirement](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4946657669) if typed questions return. |
| Automatic GPT renewal at 15 minutes | A healthy session ends at expiry. A later renewal design would need to [save the last exchange first](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4947178185), preserve mute and avoid replaying input. |
| Automatic GPT retry or reconnection | Setup failure or connection loss ends the attempt. If revisited, distinguish a confirmed disconnect from a paid start whose result is unknown. |
| Text and Live together | Keep one follow-up selection per course version. No parallel text model, automatic fallback, or send arrow in place of a busy Live control. |
| Mixing providers | No simultaneous GPT and Gemini selection, learner switching, cross-provider voice reuse or passing one provider's Live exchanges to the other. Shared learner-visible history remains in scope. |
| New session limits | Keep account-wide ownership, quota and replacement policies. No per-device or per-provider allowance. |
| Deployment | This phase covers a voice prototype only. Production rollout and release acceptance remain separate work. |

## Outcomes & Retrospective

The prototype runs independent GPT WebRTC and Gemini WebSocket transports.
Enable GPT explicitly with `GPT_LIVE_ENABLED=true` and a server-side
`OPENAI_API_KEY`. The default is off. Apply the same code to readers and
writers before saving GPT courses because older versions validate voices
against the Gemini catalog. The prototype changes no database schema.

The learner can mute, interrupt or end a call. The browser samples local
playback as an estimate of what the learner heard. Separate timed caption
fragments remain revisable across two exchanges. A late caption beyond that
window cannot rewrite a committed exchange. A quiet first microphone frame
initially consumed some speech onsets. Using separate onset and release
thresholds fixed this in repeated synthetic browser checks. No silence timer
decides turn boundaries. The transcript matches caption intervals to measured
audio. An interruption within a single caption keeps an estimated prefix
ending at a word boundary. A brief gap in the discarded answer cannot
restore playback while the interrupting learner is still talking.

When the server rejects a skewed device clock, the browser saves the
correction for the next manual Start without replaying the offer. The server
waits at most ten seconds for GPT setup. A late response cannot complete
admission. A definite failure before disclosure releases capacity, while
an uncertain outcome retains the credential reservation.

The first ownership validation must succeed before the browser applies a
GPT answer. A lost response allows a metadata lookup to retire the matching
issued session only. The credential reservation remains. The browser uses
the beginning of the admission request as the conservative bound for the
server's remaining lifetime, so a delayed response can shorten a call by
up to the request duration. Neither pause nor microphone mute extends it.

The focused server, Redis, settings and browser checks completed the voice
prototype acceptance in [#34](https://github.com/LollaFox/ai-shifu/issues/34).
The updated UI base at `2fb0a27bc` has nine web type errors in existing tests.
[Deferred work](#out-of-scope-for-v1) covers typed questions and deployment,
including physical microphone checks before release.

### Paid voice checks

Use a separate development credential only when paid traffic is authorized.
In a temporary Chromium harness, mount the existing Live composer, substitute a
synthetic microphone and capture the turn report in memory. Pass each fresh
offer once through the server's GPT adapter with the selected voice and a
short arithmetic lesson. Keep the API key on the server. The owner,
heartbeat and persistence endpoints in this smoke check were local test
doubles. The OpenAI exchange, media track and captions were real.

1. With Marin, play a spoken request to add two and three. Check for audible
   speech, one paired turn with the answer five, then End and a stopped track.
2. With Cedar, ask for a slow count from one through six. Mute as the answer
   begins. Check for continuing speaker output, all six numbers together in
   one answer and a stopped track after End while muted.

Both initial connections delivered sound. In the first call, the provider
caption timestamp led local playback by about 1.3 seconds. The initial
transcript omitted the answer. In the second, a trailing learner caption
split the question and some words fell outside the sampled playback windows.
Both fresh verification calls produced the expected paired turn.
Offline review cases also cover audio arriving before the first caption.
The browser keeps local playback intervals until it can measure the offset
against a caption. Earlier words can revise that estimate while the exchange
is still editable. A caption that spans a new microphone onset belongs to
the new utterance if at least half the interval follows the onset. Moving
a question boundary does not move the point where playback stopped.
The offline timing cases are in
[`gpt-transcript.test.ts`](../../../src/web/src/components/live-follow-up/gpt-transcript.test.ts).
This check did not exercise a physical microphone or a deployed database.

## Context and Orientation

A course owner or collaborator with edit permission selects a main teaching model and a follow-up model. Publication has its own permission. Preview normally reads the draft, new learners use the published version and a resumed attempt can keep its earlier version. See [lesson source resolution](../../../src/api/flaskr/service/learn/agent/lesson_source.py).

The built-in text choices use the same [configured model slots](../../../src/api/flaskr/api/llm/model_selection.py) independently. Missing selections resolve to slot 1. A configured slot that cannot run reports an error. The [follow-up text picker](../../../src/web/src/components/shifu-setting/AskSettingsSection.tsx) also checks debug eligibility. Live occupies the follow-up selection. The base picks its first Live option, Gemini. The draft adds an explicit GPT option and model-specific voices. The learner has no provider picker.

The merged [Gemini feature #2744](https://github.com/ai-shifu/ai-shifu/pull/2744) introduced keyboard and microphone input together. On the [shared base of both PRs](https://github.com/ai-shifu/ai-shifu/blob/8ed064836/src/web/src/components/live-follow-up/use-live-voice-follow-up.ts#L2361-L2374), submitting a keyboard question already starts or reuses a session. A [typed Live question](../../../src/web/src/app/c/[[...id]]/components/chat/AskBlock.tsx) uses the Live connection even before microphone activation. There is no parallel saved text model for that follow-up. The new GPT experience accepts spoken input only.

### What happens without Live

When a lesson allows questions, a course set to Text can still accept typed questions without a Live API. A course set to Live loses both input methods if its selected Live model is unavailable. The [lesson mode resolver](../../../src/api/flaskr/service/learn/learn_funcs.py#L339-L350) returns `disabled` for that selection and [the text handler](../../../src/api/flaskr/service/learn/ask/handler.py#L272-L277) rejects Live selections. Having a working text teaching model or other configured text slots does not create a fallback. If the provider fails after the availability check, the Live request can fail instead of the page initially showing a disabled state.

### Consequences for the UI base

- **Other screens.** The [existing Live submit path](../../../src/web/src/components/live-follow-up/use-live-voice-follow-up.ts#L2361-L2374) calls start. Replacing the icon alone leaves an implicit way to open or replace a session. Text courses have a working text route. Check the [same-page input handler](../../../src/web/src/app/c/[[...id]]/components/chat/AskBlock.tsx#L591-L598) too. Typing in another expanded block can currently stop the active microphone. Use an explicit busy state for a Live input when the account already has a session elsewhere. The [composer](../../../src/web/src/components/live-follow-up/LiveVoiceFollowUpControls.tsx#L85-L119) currently selects a send arrow when not ready or when a draft is present. In the busy state retain the waveform even with a draft, keep the caption accessible and block activation by pointer, touch and keyboard. Recheck availability after the owner ends. A retired session record alone must not trigger the caption.
- **Tab visibility.** In [the UI base](../../../src/web/src/components/live-follow-up/use-live-voice-follow-up.ts#L2468-L2488), switching from the lesson tab to another tab hides the page. Gemini [stops capture and clears playback](../../../src/web/src/components/live-follow-up/use-live-voice-follow-up.ts#L2223-L2269) but can keep the connection open until expiry. Returning alone does not restart capture or replay the discarded reply. Leaving the page fires a separate end path. GPT must preserve these distinctions through its own audio and connection handling.
- **History.** The [transcript writer](../../../src/api/flaskr/service/learn/live_follow_up_persistence.py#L180-L193) identifies the session and turn but omits the provider. The [context builder](../../../src/api/flaskr/service/learn/ask/context.py#L338-L388) currently has no provider filter. Keep existing learner, lesson, attempt and passage boundaries. Give each new Live question and answer an explicit provider identity from the server session. Treat older Live entries without this field as Gemini on read. Keep those exchanges visible to the learner and out of GPT context. This transcript rule does not relabel historical analytics.
- **Spoken turns.** The [draft test for contiguous learner speech](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/web/src/components/live-follow-up/use-live-voice-follow-up.test.tsx#L3855-L3895) groups the learner's words even when the teacher has started responding. For GPT v1 a teacher remark that actually played separates the exchanges. A delayed caption for earlier speech does not create a new exchange by itself. Multiple partial captions for one uninterrupted reply can still form a single answer.
- **Planned expiry.** The [UI base](../../product-specs/gemini-live-follow-up-analytics.md#minimal-controls-and-continuous-voice-revision-2026-09-07) renews an eligible active session at its scheduled limit. The [GPT draft](https://github.com/LollaFox/ai-shifu/blob/22112912a/src/api/flaskr/service/learn/live_follow_up_routes.py#L967-L985) also derives expiry from admission. The prototype ends at that deadline and records a timeout separately from a network failure. Neither event starts another connection.
- **Ownership.** The [server](../../../src/api/flaskr/service/learn/live_follow_up_admission.py#L218-L237) currently permits takeover when rotation is enabled. The [original browser scenario](../../../src/web/e2e/live-follow-up-takeover.spec.ts#L139-L153) expected the second tab to win. The updated scenario permits replacement of retired owners only. Preserve those server semantics. Use [the existing account owner record](../../../src/api/flaskr/service/learn/live_follow_up_admission.py#L346-L368) to distinguish a current session from a retired record. The [default configuration](../../../src/api/flaskr/common/config.py#L770-L781) disables rotation. With rotation off, an outstanding credential can block a new start until its reservation expires even after the session ends. A credential limit alone does not prove that another tab is active.
- **Analytics.** The [UI base](../../product-specs/gemini-live-follow-up-analytics.md#population-triggers-and-deduplication) counts actions such as deliberate mute changes. The [draft](https://github.com/LollaFox/ai-shifu/blob/22112912a/docs/product-specs/gemini-live-follow-up-analytics.md#L58-L75) labels the provider on teacher settings saves only. Extend learner reporting to compare connection results by provider and distinguish a user already in Live from a provider outage. Follow the [analytics contract checklist](../../references/frontend-product-analytics.md) before implementation.

## Plan of Work

Build the voice prototype on the UI base within the [v1 scope](#out-of-scope-for-v1). Compare the agreed behavior against [Gemini's contract](../../references/gemini-live-follow-up.md) and [the UI controls](../../../src/web/src/components/live-follow-up/LiveVoiceFollowUpControls.tsx). Keep checks about provider behavior separate from tests of the learner's controls. Define the analytics decision, trigger, population, deduplication, payload and consumer before adding new interactions.

## Concrete Steps

Reproduce the comparison from the repository root after fetching the fork branches.

```sh
git log --oneline 8ed064836..22112912a
git diff 8ed064836...22112912a -- src/api/flaskr/service/learn src/web/src/components/live-follow-up
git diff 8ed064836...83834591c -- src/web/src/components/live-follow-up
python scripts/check_repo_harness.py
```

## Validation and Acceptance

Use the following voice scenarios when defining acceptance. A resolved thread is evidence of a scenario, not a guarantee about the new design.

| Scenario | What to observe |
| --- | --- |
| Teacher acknowledgment mid-sentence | Save “What happens if…” → “Mm-hmm” as the first exchange, then “…the list is empty?” → “The loop never runs.” as the second. Preserve that split after reload even when the learner fragments touch in time. |
| Legacy Live history | An older Live exchange without a provider field is visible to the learner and eligible only for Gemini context, even if the current course selects GPT. |
| GPT reaches 15 minutes while speaking, muted or paused | End once, retain the available played transcript and stop audio. No new connection opens at expiry or on returning to the tab. Only an explicit Start can request a new session under normal admission rules. |
| Failed GPT startup or dropped connection | Stop the microphone and playback, preserve the available transcript and end the session. There is no automatic second connection attempt. |
| [Long caption gap](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4946124012) | Two captions separated by silence can still describe one answer. The ring follows audio. |
| [Learner interrupts](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4946124240) | Stop the current reply on interruption. After reload the first question retains its played answer prefix and the next question has its own reply. Cover delayed captions and interruption before the first caption. Keep continuous learner speech together only when no teacher reply intervenes. |
| [Output precedes input](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4946657628) | A late learner caption must not cause the new answer to disappear or join the preceding question. |
| Two simultaneous starts, including one GPT and one Gemini | Both use the existing shared admission checks. Only one owner is current. A stale caller cannot invalidate a newer revision. |
| Another tab, device or lesson while Live is active | The active screen retains Live controls. Other Live inputs show a gray disabled waveform and a short in-field caption. No send arrow appears and no second connection starts from that control. Preserve the server’s existing replacement and recovery rules. |
| Saved exchanges from both providers | The learner sees both in the applicable history. Neither provider receives the other provider's prior Live transcript. |
| Hide the lesson tab while the teacher speaks, then return | Both directions stop. Returning stays silent. Explicit resume revalidates the existing session and does not replay the interrupted answer. Other Live inputs remain unavailable while that session is current. |
| Mute, unmute, End | Teacher audio continues during mute. End releases the session and microphone even while muted. |
| [Keyboard start](https://github.com/ai-shifu/ai-shifu/pull/3543#discussion_r4955727401) | The base suppresses Enter and Space on the focused Start button. Track the UI issue separately from text input. |
| [Cancelled setup](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4947246394) | A cancelled local WebRTC offer creates no paid session. A lost response after submission has an uncertain outcome. |

## Idempotence and Recovery

Do not replay an uncertain paid start. Distinguish confirmed rejection from an unknown outcome and [failed reservation cleanup](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4947881852). The draft's [restart exception](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4947881878) depends on an initial typed question. It is outside this voice scope. Review [older readers](https://github.com/ai-shifu/ai-shifu/pull/3542#pullrequestreview-6371717620) before saving a new voice identifier. Older publish, copy and import code validates against the Gemini catalog.

## Interfaces and Dependencies

Gemini receives WebSocket messages, audio chunks and explicit turn boundaries. The draft's GPT WebRTC peer receives an audio track and separate timed captions. The [Gemini accumulator](../../../src/web/src/components/live-follow-up/gemini-live-turn-accumulator.ts) measures playback using audio bytes. GPT needs independent evidence of playback. Review [endpoint validation](https://github.com/ai-shifu/ai-shifu/pull/3542#discussion_r4946277769) before any provider integration. Keep credentials, connection descriptions and conversation content out of diagnostics and analytics.

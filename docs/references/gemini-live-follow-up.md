# Live voice follow-up implementation contract

## Choosing a model

Enable `GPT_LIVE_ENABLED=true` and set the server's `OPENAI_API_KEY` to
offer GPT-Live (`gpt-live-1.1`). The default is off. If set, `OPENAI_BASE_URL`
must support the Live session endpoint relative to the configured API root.
Deploy the matching web and API versions before enabling this flag. Gemini
Live keeps its existing flag, key, capability discovery and WebSocket setup.
Each provider works independently. In course settings select a live model
under the follow-up model control, choose a voice and save. Preview uses the
draft. Publish to change the learner experience. Existing courses retain their
selection. Disabling a provider hides that option and blocks new sessions for
its courses without switching them to text or another provider.

### GPT-Live transport

After the normal origin, access and lesson checks, a GPT course returns
`offer_required` before admission. The browser submits its WebRTC offer with
the same request ID. Only an admitted request can start a paid session.
Flask supplies the saved voice, tutor instructions and recent dialogue to
[OpenAI Live](https://developers.openai.com/api/docs/guides/voice-webrtc).
The response contains the SDP answer and normal ownership metadata. Keep SDP,
API credentials and prompts out of Redis admission records and analytics.

WebRTC carries microphone and playback audio. With the microphone off, a
silent outgoing track keeps the session running for typed questions.
The GPT connection receives timed captions without a turn-complete event.
For typed and spoken questions, audible WebRTC playback drives the speaking
indicator. A gap between captions neither changes the indicator nor closes an
exchange. Later captions extend the same answer. The next question, pause,
replacement, or end finalizes the open exchange.
Captions approximate playback and can differ from the audible prefix on
interruption. A browser crash before finalization can lose the open turn.

When speech begins over the tutor's answer, the browser excludes output that
began before the end of the learner fragment opening the new exchange or before
the end of the last known tutor caption, whichever is later. GPT-Live caption
times are approximate and the events carry no turn identifiers. For a typed
interruption the browser matches OpenAI's commentary acknowledgement to the
submitted question and excludes captions from before that timeline boundary.
Submitting a typed question during playback mutes the peer until a caption
passes that boundary. When pausing discards an answer, the peer's playback
stays muted across resume until a caption belongs to fresh input, even when
playback started before any caption arrived. The WebRTC audio track carries no
answer identifiers.

### Long typed questions in GPT-Live

The composer keeps its 8,000-character limit. [OpenAI Live](https://developers.openai.com/api/docs/guides/live-conversations)
accepts 500 tokens per context event and 8,192 tokens across startup messages.
A framed question of at most 500 UTF-8 bytes fits directly. For larger
questions, load the browser's local o200k tokenizer and allow up to 480
estimated tokens including framing for one commentary event. Never split
the learner's question into background messages.

For an oversized event, use the initial WebRTC offer if still available.
Otherwise stop capture, send `session.close`, await closure or a three-second
local disconnect timeout, and wait for the writer to save history and confirm
server retirement before provisioning a replacement. A failed retirement request
gets one retry within the closing budget. Keep the draft if retirement cannot
be confirmed. Retain the activated audio graph with the microphone off.
The GPT-only offer carries `initial_question` in the sensitive POST body.
Exclude it from operation status, Redis metadata, analytics and logs.

The server reserves space for the complete question and a trusted developer
message requesting an immediate spoken explanation. Fit recent whole history
messages before those two items. The browser caps the raw question at 7,750
estimated tokens. The server uses LiteLLM's local o200k estimate with 7,800
tokens for all message text, leaving room for framing. Reject oversized
input before minting. Keep the draft until the server confirms
`initial_question_accepted` and the new peer starts. No automatic replay.

A pause during speech retains the available answer prefix. On page exit use
the existing bounded finalization request.

### Lifetime and billing

OpenAI charges for session duration independently of AI-Shifu credits. The
existing Live preview policy charges no learner credits. Pausing releases
capture but retains the connection and can incur charges. End the session to
disconnect. The app uses the shared 15-minute admission window, ownership
heartbeats, rotation policy and capacity limits. This window is enforced by
AI-Shifu and its client, not a provider-side spending cap. Use provider usage
reports for cost checks. Never retry a lost paid response automatically.

## Input, history and lifetime

Live is embedded in AskBlock, with one controller in the reading/listening
parent and `useAskStateStore` as the message owner. Merge provisional messages
by session, turn and role, then bind the turn-report acknowledgement IDs.
Gemini keyboard input uses `realtimeInput.text`; microphone capture requires explicit
activation. Never replay a question automatically after an ambiguous disconnect.
Gemini uses AUDIO-only setup, automatic VAD and native safety.
Course Prompt remains excluded from Live context; use committed server history.

Collapse or visibility pause releases microphone/audio exclusivity, clears
playback and suppresses late output from the discarded turn while retaining
its played-prefix history. Explicit input revalidates the binding before
resuming. Page exit, scope/anchor change, ending and internal expiry retire the
connection. The listen custom-action panel owns lesson pause/resume; an open
panel must not resume lesson narration. Ending Live does not erase ask history.

## Admission and replacement

Authenticated same-Origin ownership uses revision-checked replacement; concurrent
contenders have one winner, and stale callers never reclaim automatically.
Logical owners and outstanding credentials are separate ledgers. Replacement
retains disclosed or uncertain credential risk until expiry. Rotation disabled
denies early takeover but continues accounting while the records are retained.
Never clear ledgers for capacity. A confirmed GPT refusal releases only the
credential reservation for that attempt.
Uncertain responses and failures saving a created session retain it until expiry.
With rotation off, a GPT startup question can replace only an issued and
subsequently retired GPT session at the same course, lesson, anchor and
preview mode using the predecessor ID and revision. This uses the
configured per-user credential quota while retaining the rotation-off
worker and global limits. All old reservations and mint rate checks remain.
Gemini keeps its existing single-credential guard when rotation is off.

Redis policies that evict keys, including `volatile-lru` and `allkeys-lru`, are
accepted alongside `noeviction`; acceptance is not a guarantee that the risk
ledger survives memory pressure. Eviction can remove ownership and credential-risk
records before issued credentials expire. Capacity guarantees therefore depend
on retaining those records until their risk expires. Record the deployed policy
and retention assumptions during real-Redis acceptance; do not equate an evicting
store with retained accounting. Privileged same-process Redis `RESTORE` remains
prohibited unless admission is drained.

`live_follow_up_admission.py` owns this limitation. The readiness policy and
credential-capacity tests in `test_live_follow_up_admission.py` verify accepted
policies, restart guards and reservations while records exist; they do not prove
safe accounting after real eviction.

The central configuration registry owns limits: defaults are 96 global
credentials, 8 per user, 24 active owners, 4 user mints/minute and 24 global
mints/minute. Use the five `GEMINI_LIVE_*_LIMIT` definitions in
`src/api/flaskr/common/config.py` and admission boundary tests as the source
when changing them. Older worker quotas in the journal are superseded.
The separate capacity plan owns proposed US overrides and rollout acceptance.

## Verification and analytics

See the [GPT-Live verification record](../exec-plans/completed/gpt-live-follow-up.md)
for the paid WebRTC check and its limits.
Read the [analytics contract](../product-specs/gemini-live-follow-up-analytics.md)
for exact eligibility, events, payloads and consumers. Analytics must remain
independent from admission, billing and user operations.

Run adjacent Live admission/session and frontend controller/AskBlock tests when
changing behavior. Real-provider, Redis/MySQL and physical browser acceptance
are tracked in `docs/exec-plans/active/gemini-live-voice-follow-up.md`.
The [dated journal](../history/gemini-live-voice-follow-up-through-2026-09-26.md)
retains past decisions and test evidence; it is not an alternate current contract.

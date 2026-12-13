---
title: Profile onboarding startup
status: implemented
owner_surface: frontend
last_reviewed: 2026-12-13
canonical: true
---

# Profile onboarding startup

## Operator questionnaire configuration

Insert default prompt replaces the editable questionnaire with the built-in
MarkdownFlow for the current admin language. The existing AI-assisted answer
prompt stays in the draft. The editor shows its existing document-change notice
if that prompt was prepared for a different questionnaire. Changes take effect
when the operator saves the configuration.

An open preview uses the questionnaire draft from the start of that session.
After editing the document or inserting the default, use **Restart preview**
to preview the updated draft.

### Default prompt analytics

This follows the [frontend product analytics contract](../references/frontend-product-analytics.md).

- Decision and metric. The operations product team reviews weekly raw Umami
  counts of `operator_profile_default_prompt_applied` to assess how often
  operators use the built-in questionnaire to replace their drafts. The metric
  counts accepted uses without a denominator.
- Trigger and population. Emit after an authorized operator applies the
  default in the configuration editor. The configuration must be loaded, the
  editor must be idle for saving and prompt generation, and the questionnaire
  must differ from the default. Automatic initialization, guest and learner
  views, preview sessions, and no-op clicks are excluded.
- Deduplication. The current draft value prevents repeated clicks from
  counting once it matches the default. Applying the default again after a
  subsequent edit counts as another use.
- Payload and correlation. The payload is exactly `{}`. It contains no prompt
  text, identifiers, or join keys.
- Compatibility and verification. This event is additive. Regression tests
  verify the trigger, exclusions, exact payload, and that a tracking failure
  does not affect the draft edit.

## Questionnaire execution

Profile onboarding and operator questionnaire previews use the shared
MarkdownFlow 2.0 library through the shared `flaskr.api.markdownflow` binding.
The application-independent implementation lives in `src/api/markdownflow/`;
see the [library design](../design-docs/markdownflow-engine-library.md).
Both profile entrypoints always use 2.0.

The entire frozen questionnaire is the script of one native engine Session.
The engine owns script progression, deferred interactions, accepted answers,
typed message history and completion. The Profile host never executes individual
authored blocks or advances an authored cursor. Published MarkdownFlow notation remains
supported by the engine and the publication validator; source parsing is not
runtime orchestration.

One engine turn may raise several interactions. The Session preserves all of
those pending tool calls and the host displays only the first. Native answer
handling collects each deferred result and resumes the model when all calls
have answers. Named questions read only the matching submitted variable field;
unnamed questions combine the submitted values. Choice-plus-text controls retain
both selected values and free text. Invalid answers leave their native question
pending. Cached controls must remain renderable before redisplay or submission.
Responses rejected by native tool validation contribute no public text or
accepted learner evidence. Public content is classified through the shared
pager and course element adapter, then delivered in the Profile SSE envelope.
The Profile host buffers the validated turn until its Redis write succeeds.
Clients use each element's `is_final` signal to sequence text and rich content
with the same reading-mode renderer as the course.

When a new request resumes a pending question without an answer, return the
same first control and its interaction ID, followed by `done`. This advances
the host request revision only. It leaves native history, answers and the
pending queue intact and makes no model call. Clients retain the model's
original prose. The host never turns a question binding, translation or
correction into a new `content` event. An exact retry of the latest request
still replays its original events, including any model prose.

The private learner profile is a separate transformation of native accepted
interaction answers, including unnamed answers, plus validated supplemental
assistant evidence. Instructions, questions, model-generated memory notes,
confirm clicks and the separately collected nickname are not personal profile
evidence. Option display/value mappings are supplied as question context so
stored machine values retain their meaning; unselected options are not facts.
Input placeholders are also preserved as question context, including unnamed
text questions whose prompt is empty. This context explains the accepted
answer and is never itself learner information.
Both manual completion and assistant import use the same private
transformation function, existing profile prompts and nonbillable provider.
The private summary is never appended to the public questionnaire script and
never enters a `content` event. A `phase` event with `{phase: "summary"}` lets
clients show the existing summary state. The result appears only as
`profile_draft` in the terminal `done` event.

The session API exposes `turn_index`, a host request revision, and submissions
use `expected_turn_index` with `request_id`. This revision prevents stale writes
and supports exact retries; it neither indexes script blocks nor equals native
Engine.turn (answering one of several pending calls may not invoke the model).
Terminal events include `next_turn_index`, `input_accepted` and the native
`pending_interaction_ids`. Clients continue only when the native turn has no
pending interaction and has not finished. They never count authored blocks.
An interaction event carries its native `interaction_id`; an answer must submit
that value as `expected_interaction_id`. Exact retries preserve the complete
request identity, including this question token. Only an accepted answer marks
its corresponding frontend control as answered. Content and question display
identities are separate, and a retry replaces uncommitted controls.

The terminal response lists the accepted answers available for editing in
`rewindable_interaction_ids`. An edit posts to the same run endpoint with
`rewind: true`, replacement `user_input`, the answered question's
`expected_interaction_id`, and the current request revision and request ID.
The host restores the checkpoint before that answer, then runs the replacement
on a detached session. A successful save replaces later answers and any stale
draft, advances the request revision, and emits a `rewind` event naming the
target before its replacement content. A rejected answer keeps the old branch
and returns its unchanged revision with `input_accepted: false`. Exact retries
include the edit operation in the request identity. Existing Redis sessions
remain usable, and only answers with stored checkpoints are offered for editing.
Older terminal responses without capability metadata keep answered controls
read-only. Roll out rewind support to the API workers before the web client
starts sending edits.

An SSE validation error (`transient_markdownflow_invalid`) on an answer edit
shows a localized toast and automatically starts a new session from the first
question. The client discards the retired session's unsaved questions, answers,
draft, queued work and completion guard, and ignores its late callbacks. The
replacement draft becomes reviewable and saveable. Fresh-session creation
failure uses the existing creation retry instead of looping automatically.
This restart does not save or alter the account's current Profile. Ordinary
answer validation, assistant-import validation, native answer rejection,
transport failures, busy sessions, model/summary failures and uncertain writes
retain their existing handling and exact-request retries where applicable.
Expired sessions still restart only when the learner selects Retry; that path
also resets completed-draft state so its new result can be reviewed and saved.

### Answer-edit restart analytics

- Decision and metric: monitor daily raw
  `learner_profile_answer_edit_restarted` counts divided by existing
  `learner_profile_answer_edit` attempt counts, grouped by source and
  presentation, to decide whether edit compatibility needs investigation.
  This is an aggregate ratio rather than a matched-request funnel.
- Trigger and population: once when an active learner onboarding/settings
  edit receives the validation error and starts fresh-session creation, after
  the existing failed edit outcome. Operator preview, ordinary answers,
  imports, network/busy errors and explicit retries are excluded.
- Count unit and deduplication: one automatic restart per edit attempt. The
  retired attempt token rejects duplicate and late events before notification
  or analytics. Creation failure remains an attempted restart.
- Payload: exactly `source=guided|settings` and
  `presentation=blocking|hidden`. No answer, prompt, question/session ID,
  Profile text, nickname or raw error is collected.
- Consumer: Profile product owner reviewing Umami daily restart counts and
  existing answer-edit attempt totals; no repository dashboard/query exists.
- Compatibility: additive event; existing attempt and terminal outcomes retain
  their meanings. No rename, dual writing or backfill is needed.
- Verification: hook and full-dialog regressions cover trigger timing,
  deduplication, exclusions, exact payload/privacy, toast/analytics failure
  isolation, and the replacement result's explicit review and save.

### Independent browser sessions

Each browser dialog creates an independent owner- and purpose-bound session.
Several sessions for the same account can run concurrently. Creating, running,
importing answers into, or deleting one session affects only that session ID.
Per-session locks prevent concurrent operations inside one questionnaire, and
its revision and exact-request replay remain local to that questionnaire.
Existing Redis session payloads continue to load. Retired owner-wide active
pointers and locks are ignored and expire with their original TTL. Roll out the
independent-session API workers together so an older worker cannot retire
another browser's questionnaire.

Questionnaire completion prepares a draft for explicit review and save. The
last successful explicit profile save becomes the account's current profile,
regardless of which questionnaire started or finished first. Saving or skipping
cleans up only the supplied session ID. A request without a session ID leaves
questionnaires to expire through their existing TTL.

Concurrent dialogs count as separate existing collection journeys. The existing
analytics event names, payloads, and per-request terminal scopes keep their
meaning, so this change requires no new event family.

Session locks, exact-request replay, thirty-minute expiration, frozen
configuration, nonbillable metering and existing product analytics remain in
the Profile host. Schema 3 stores the full native Session. Schema 1 and 2 cached
per-block sessions expire as incompatible: callers receive the existing
session-not-found response and can start a fresh questionnaire. Roll out the API
workers and web clients together; old block-based clients cannot call the new
turn-revision API. Rollback requires expiring schema-3 active sessions or waiting
for their thirty-minute lifetime before restoring the old runtime.

## Course entry

Profile collection starts after account initialization and any WeChat OpenID
preparation that could navigate away from the course. Both automatic onboarding
and the personalization menu wait for preparation. The existing guided flow,
save, skip, and learner-profile API remain unchanged.

The parent course layout owns authorization readiness and navigation for the
whole route. Its missing-code OAuth and the page's OpenID recovery share this
state. Readiness is closed before child effects run, including when an account
already has an OpenID. A retained store code does not replace a missing URL
code; an incoming URL code must first hydrate the store before binding begins.
Runtime configuration must also finish loading before Profile can start.

Inside WeChat, outside mini programs, with the WeChat code flow enabled:

- Wait for the authenticated account profile before deciding whether an OpenID
  needs recovery. Exchange a fresh OAuth code once, including for a bound account
  whose current WeChat account may have changed.
- Finish any required account refresh before allowing Profile. Refresh failure
  after successful exchange does not start another OAuth redirect.
- An unbound account with no usable code may recover through one browser-session
  OAuth redirect. Profile stays closed while that navigation starts.
- Missing recovery configuration, inaccessible session storage, or an exhausted
  recovery marker allows startup to continue without another redirect.
- Account-profile waiting, code exchange, and account refresh share a ten-second
  preparation deadline. After the deadline, late results cannot start OAuth or
  refresh an account on behalf of the retired attempt.
- Once either path issues OAuth navigation, Profile remains closed until the
  document is replaced. A timer, menu click, or child-page remount cannot cancel
  navigation or release this gate. A synchronous navigation exception can
  safely release startup because navigation did not begin.
  When the layout's missing-code navigation throws, clear any retained store
  code and wait for that cleared value before releasing binding preparation.
- A persisted `pageshow` after an issued navigation proves the browser restored
  this document from its back-forward cache. Retire that navigation and abandon
  automatic authorization preparation for the restored layout: do not redirect
  again or exchange its old code. Learning and Profile with a known account may
  resume; a fresh document follows normal authorization preparation.
- If the account profile is still unavailable at the deadline, learning may
  continue. Profile itself waits for a known account identity, avoiding a
  collection that would be replaced when that identity arrives.

Other browsers, mini programs, and disabled WeChat code flows keep their existing
behavior. Learning from an authorized draft uses the same account Profile
startup and readiness checks as the published version. Old account, token, or
code work cannot affect a new identity. React effect replay reuses a pending
exchange rather than spending a single-use code again.

## Existing Profile analytics timing

This extends the timing contract under
[frontend product analytics](../references/frontend-product-analytics.md).

- Business question: how often do eligible learners start Profile collection,
  then complete, defer, or encounter a collection failure?
- Metric: existing aggregate starts and failures per release or reporting window;
  these best-effort event totals do not form an exact joined funnel.
- Events: `profile_onboarding_shown` and `profile_onboarding_runtime_failed` keep
  their existing names and payloads. `shown` means collection started, not that
  every personalization dialog opened.
- Triggers: the dialog controller's `beginCollection` owns `shown`; a real
  collection error owns `runtime_failed`. Parent OAuth waiting, OpenID waiting, recovery navigation,
  and abandonment of binding emit neither event.
- Population and count unit: one event per eligible collection journey.
  Guided collection includes eligible signed-in learners using either the
  published version or an authorized draft. Settings entry remains eligible
  through its existing trigger. Guests and Editor Debug remain excluded.
  Preparation does not create an extra journey or event.
- Consumers: existing Profile start/failure reports and operational queries.
  Release comparisons should account for removal of starts interrupted by
  recovery navigation and inclusion of authorized draft learning. These
  account-wide events do not segment by course or content version. No dual
  writing, renaming, or backfill is needed.
- Privacy and correlation: no new fields or identifiers; never collect OpenIDs,
  OAuth codes, credentials, account information, or URLs.

| Event | Existing fields | Allowed values |
| --- | --- | --- |
| `profile_onboarding_shown` | `source`, `presentation`, `has_profile` | `guided` or `settings`; `blocking` or `hidden`; boolean |
| `profile_onboarding_runtime_failed` | `stage`, `presentation` | `guided`; `blocking` or `hidden` |

Route regressions prove that preparation precedes eligibility and collection
entry. Existing dialog/controller regressions prove the actual event triggers,
allowlisted payloads, and analytics failure isolation. Binding failure or a
deadline must never require successful analytics delivery to release startup.

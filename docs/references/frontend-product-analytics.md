# Frontend Product Analytics

This reference is the canonical contract for new or changed Web frontend Umami
product-behavior events. Existing events are grandfathered only while they
remain untouched. Legacy behavior described at the end of this document is
debt to migrate, not a precedent for new code.

## Scope and System Boundaries

Use Umami to answer product-behavior questions such as whether a user saw,
started, completed, cancelled, or failed an interaction. An Umami event is a
versioned data contract between its producer and every query, dashboard,
experiment, or report that consumes it.

Umami is not the source of truth for:

- model and prompt traces, which belong in Langfuse;
- billing, credit consumption, or financial records;
- authorization, entitlements, compliance, or audit records; or
- application logs, errors, metrics, and operational traces.

Analytics must be fail-open. Missing configuration, a blocked script, an
identify failure, or an event delivery failure must never block, delay, or
change the user workflow. Product behavior must not depend on an event being
accepted by Umami.

This document is intentionally not a registry of all events. It defines the
contract required whenever a Web frontend Umami event is added or changed.

## Contract-First Changes

Write or update the event contract before changing a producer. Treat changes to
the event name, meaning, trigger, measured population, count unit,
deduplication, payload fields, or enum values as contract changes. Coordinate
the producer, known consumers, documentation, and tests in the same change or
in an explicitly staged compatibility migration.

Adding a field is not automatically harmless: queries may group by it, its
cardinality may raise cost, and its contents may change the privacy posture.
Removing or renaming an event or field requires identifying consumers and
defining how historical and new data will coexist. Do not silently reuse an
old event name for a new meaning.

## New UI Feature Requirement

Product analytics is part of the definition of done for every new user-facing
Web frontend capability or interaction path. The same feature change must include:

- a documented new or extended event family with a business question and
  metric definition;
- at least one decision-relevant signal for meaningful feature exposure,
  accepted use, or a meaningful outcome;
- the producer implementation through the shared tracking path; and
- focused tests for the trigger, eligible population, deduplication, payload,
  prohibited fields, and failure isolation.

Add an exposure event when the metric requires an eligible-view denominator.
Use separate attempt and terminal-result events when an asynchronous workflow
cannot be measured accurately with one signal. Do not create render-count or
incidental-click noise merely to satisfy this requirement; the event must
represent the feature's documented adoption or outcome question.

An existing generic SPA pageview does not satisfy this requirement unless
entering that route is itself the documented feature-adoption signal.
An existing event family may satisfy the requirement only when its contract is
explicitly extended in the same change and remains semantically accurate for
its producers and consumers.

A new action, control, route, workflow, interaction mode, or user-visible state
transition counts as new functionality. So does any new user-observable
invocation path, including one introduced for keyboard, screen-reader, or other
accessibility use. Pure visual styling, copy-only edits, performance-only work,
test-only changes, and behavior-preserving refactors do not require a new
event. If such work changes behavior already covered by analytics, update that
existing contract. If a privacy-safe, decision-relevant contract cannot be
designed, do not ship the new capability until the product and privacy decision
is resolved.

## Contract Template

Every new event family, and every changed existing event, must document the
following information in its product spec or ExecPlan. Keep the contract close
to the feature decision; link back to this reference rather than copying these
rules.

```markdown
### <event family>

- Business question: <the decision this data will support>
- Metric definition: <numerator, denominator, time window, and distinctness>
- Event name(s): <stable snake_case names>
- Actor and surface: <who can emit it and the fixed surface enum>
- Trigger: <the exact state transition or user action>
- Population: <guest/member/teacher coverage and explicit exclusions>
- Count unit: <event, attempt, user, session, course, or another named unit>
- Deduplication: <key, time or lifecycle boundary, and storage mechanism>
- Correlation: <required stable identifiers and what they may be joined to>
- Consumers: <queries, dashboards, reports, experiments, or owners>
- Compatibility: <additive, dual-write, rename, backfill, or new version>
- Verification: <producer, exclusion, deduplication, privacy, and consumer tests>

| Field     | Type                  | Allowed values          | Cardinality | Privacy class             | Why required          |
| --------- | --------------------- | ----------------------- | ----------- | ------------------------- | --------------------- |
| `<field>` | string/number/boolean | enum or validation rule | low/high    | non-personal/pseudonymous | <metric or join need> |
```

The business question and metric definition are required. “Track usage” is not
a metric definition. State whether the metric counts raw events, distinct
users, distinct sessions, or distinct business objects, and state the time
window. If click and result events cannot be correlated one to one, document
that limitation rather than presenting their aggregate ratio as an exact
conversion rate.

## Ask reporting compatibility

The Ask rename preserves the existing text, voice, image and course-settings
series. Keep `learner_follow_up_submit`, the `learner_voice_follow_up_*` family,
the image surface `follow_up` and model-selection payload keys unchanged.
The dashboard and operations question pages accept both `/asks` and
`/follow-ups`. Count each normal route view once using its existing sanitized
`/admin/dashboard/:dynamic/follow-ups` or `/admin/operations/:dynamic/follow-ups`
path so historical reports continue across releases. No course identifier,
filter, query or fragment enters that path. Aliases do not emit an extra event.

From the dictation deployment onward, an accepted dictation Send contributes
one `submission_method=button` event to the active Ask series. Stop only
edits the draft and contributes no submission event. Reports comparing button
use across the deployment include the new input path from that date onward.

## Event Names and Semantics

- Use stable lowercase `snake_case` names. Prefer
  `<actor>_<object>_<action-or-state>` when one actor owns the event. A shared
  event may omit the actor when a fixed `surface` field distinguishes the
  contexts clearly.
- Keep dynamic IDs, labels, locales, titles, and state in reviewed payload
  fields. Never interpolate them into an event name.
- Name a state that actually occurred. Emit from an event handler or effect
  tied to the documented transition, never during React render.
- A `click` records one accepted user interaction after re-entry or disabled
  guards. An `attempt` records the point at which the product starts an
  operation after local validation. A `success` records confirmed completion.
  A `failed` result records a terminal failure. A `cancelled` result records an
  explicit user cancellation and is not a failure.
- If an interaction needs both intent and outcome measurement, use separate
  intent and terminal-result events. Emit at most one terminal result for each
  accepted attempt.
- Define whether guests are included, whether teacher or learner preview is
  included, and whether internal/test traffic is excluded. Do not let the
  current rendering location answer these questions implicitly.
- Define the deduplication boundary even when the answer is “none.” For
  visibility events, state whether deduplication is per mount, route visit,
  browser session, user, or persisted lifecycle. For actions, prevent render,
  retry, and double-click behavior from inflating counts unless repeat actions
  are the intended count unit.

Enum values are stable API values, not localized display text. Use short
English `snake_case` values and document the complete allowed set. Adding,
removing, or changing an enum value is a contract change.

## Payload Shape and Cardinality

Event payloads must be explicit, flat records of scalar strings, finite
numbers, and booleans.

- Spell out every field at the call site or in a feature-owned typed helper.
  Do not spread a form, store, API response, configuration object, error, or
  arbitrary metadata object into analytics.
- Use stable `snake_case` field names. Keep enum fields low-cardinality and
  bounded by the documented allowed values.
- Add a high-cardinality stable machine identifier only when a named metric,
  join, or deduplication rule requires it. Examples include a course bid or a
  workflow/session ID. Do not add a duplicate user identifier when the shared
  tracking context already supplies identity.
- Send durations as finite numeric values with the unit in the field name,
  such as `duration_ms`. Send timestamps only when the event's metric requires
  a business timestamp that differs from Umami's ingestion time; serialize it
  as UTC ISO-8601 with a trailing `Z`.
- Map failures to a reviewed, bounded error category or code. Never send an
  exception message, stack, response body, or arbitrary provider error.
- Do not rely on field order, automatic string conversion, truncation, or the
  transport's fallback serialization as part of an event contract.

The shared transport currently caps event names at 50 characters, keys at 64
characters, string values at 240 characters, payloads at 30 fields and 1,024
JSON characters, and pageview URL/referrer values at 500 characters. These
limits are delivery safeguards, not authoring targets. Silent truncation or
dropped fields can corrupt a metric, and sanitation does not make prohibited
data safe to collect.

## Privacy Default: Deny

Do not collect a field unless the contract explains why it is necessary. New or
changed application-event payloads and identify session metadata must not
include:

- nickname, name, email address, phone number, or other direct identifiers;
- learner profile/background content or personalization answers;
- prompts, model input/output, chat content, or free-form user text;
- course, lesson, chapter, document, or conversation titles and descriptions;
- discount/coupon codes, credentials, secrets, authorization values, or tokens;
- raw errors, exception messages, stack traces, or provider response bodies; or
- complete URLs, query strings, fragments, or referrers.

Necessary stable machine IDs, booleans, finite numbers, durations, and reviewed
low-cardinality enums are allowed when declared in the contract. Stable machine
IDs remain pseudonymous data: minimize them, scope access appropriately, and do
not expose them in user-facing reports.

The shared identify path is not an exception to this privacy rule. Any new or
changed identity field must have a documented analytics need and explicit
privacy review. Prefer the one stable pseudonymous distinct ID; do not attach
direct identifiers, free text, or duplicated identity without a defined metric.

Hashing, encoding, or truncating a prohibited value does not make it approved.
If a URL-derived distinction is necessary, define a bounded route or source
enum instead of sending the URL. Pageview URL handling is transport-owned and
is not permission for application events to add URL or referrer fields. New or
changed pageview handling must remove query strings, fragments, credentials,
and sensitive path values before delivery; a complete referrer requires its own
documented contract and privacy review.

## Transport Invariants

- Product code emits events through `useTracking` or a shared, reviewed
  tracking helper. It must not call `window.umami`, `umami.track`, or
  `umami.identify` directly.
- `UmamiLoader` is the single owner of SPA pageviews. Keep
  `data-auto-track="false"` so Umami does not install automatic pageview,
  history, or click handlers; route changes are deduplicated, and feature
  components do not emit pageviews.
- Preserve the identify → queue → drain order. Pageviews and events that occur
  before Umami and user identity are ready are queued with their captured
  context, then drained only after that identity completes. Replacing a pending
  identity discards its queued calls; they must never be replayed under the new
  account. If the loaded tracker has no `identify` capability, keep the bounded
  queue instead of delivering un-attributed calls.
- Apply the shared [analytics user exclusion policy](#analytics-user-exclusions)
  before identifying an account, queuing or sending its events, or emitting
  pageviews.
- Preserve transport-level name, key, value, field-count, JSON-size, URL, and
  referrer sanitation. Feature code must still satisfy the stricter contract
  before sanitation.
- Tracking calls and identify/pageview work remain fail-open. Callers do not
  await analytics before navigation, native browser actions, or user-visible
  success/failure handling.
- Do not emit during render. Use the true user handler or a guarded effect for
  a documented visibility/state transition.

## Analytics User Exclusions

Set the backend environment variable `ANALYTICS_EXCLUDED_USER_IDS` to
comma-separated account `user_id` values, for example:

```dotenv
ANALYTICS_EXCLUDED_USER_IDS=user-1,user-2
```

The shared exclusion policy is independent of the analytics provider. Its
current consumers are browser and backend Umami tracking; future tracking
integrations can reuse `is_analytics_user_excluded(user_bid)` from
`src/api/flaskr/service/common/analytics_policy.py`.

This prevents internal or test accounts from contributing to adoption,
funnel, and retention metrics in those integrations. IDs match exactly and
are case-sensitive; surrounding whitespace and empty entries are ignored.
An unset or empty value
preserves existing eligibility. Use account business identifiers (`user_bid`),
which existing API responses expose as `user_id`, rather than database row
numbers, email addresses, phone numbers, or nicknames. New internal policy
parameters and variables use `user_bid`; existing public `user_id` fields and
interfaces keep their compatibility contract. Restart the backend after
changing the environment and reload open browser sessions so their user-info
responses pick up the new policy.

The shared user-info response adds `analytics_enabled`, which is `false` for
an excluded account. This is the only policy value sent to the browser: the
exclusion list remains server-side and is never included in Umami payloads.
Older responses without this field retain existing tracking behavior. All
login, current-user, and temporary-user responses use the same user-info DTO.

Once the account is known, the browser drops its pending queue and sends no
identify, business events, or SPA pageviews for that account. Switching to an
eligible account, including a newly issued guest identity, resumes tracking
without replaying the excluded account's calls. When eligibility resumes,
`UmamiLoader` records the current normalized route once even if the pathname
and initialization state have not changed. This uses the existing pageview
deduplication and identify-before-drain rules, with no excluded-account
referrer carried into the eligible session. Ordinary eligible identity
refreshes do not create another pageview.

Backend CLI identify/pageview pairs and legacy external-client events with a
known account use the same policy before entering the delivery queue.
Policy lookup failures suppress
telemetry while allowing the underlying product operation to continue.

Anonymous activity before an account can be identified cannot be matched to
this list. Events already sent or queued for network delivery cannot be
recalled, and this setting does not delete historical Umami data. Normal guest
tracking remains eligible unless that guest's own `user_id` is listed.

The decision, event triggers, deduplication rules, names, and payload schemas
stay as defined by each event family; this policy adds an account-level
population exclusion. Existing dashboards, funnels, and periodic Skill
reports must treat the deployment as a population change and apply it to both
numerators and denominators. Historical data retains the earlier population;
do not interpret the resulting count decrease as a product-usage decline.

## Positive Example: Course Sharing

`course_share_click` and `course_share_result` demonstrate a small event family
with stable names, explicit fields, terminal outcomes, and no course content.
They are an example, not the start of an event registry.

### Business and metric contract

- Business question: which eligible share surfaces lead users to initiate a
  share, and which method/outcome completes the attempt?
- Actors and population: teachers in the authoring header and eligible
  learners, including guests when the learner share control is rendered.
  Learner preview is excluded. Teacher drafts are included because sharing is
  independent of publication.
- Count unit: one accepted share-button interaction. Concurrent re-entry is
  blocked; later deliberate interactions count again. There is no persisted
  cross-session deduplication.
- Metric limitation: `shifu_bid` supports aggregate grouping by course, but
  there is no per-attempt correlation ID. Click/result counts must not be
  presented as exact row-level joins.
- Consumer: aggregate course-sharing adoption and outcome analysis.

Course destinations follow the effective entry domain: official entries share
official links, and verified customer entries share links on that exact customer
host. This presentation/destination change preserves the existing share and
`creator_publish_link_copy` event names, triggers, eligibility, deduplication,
and payloads. Consumers continue grouping by course and surface; no domain,
complete URL, brand asset URL, or merchant configuration is added to telemetry.

Teacher and learner entries now open a shared popover:
`course_share_click/result` still measure the actual ordinary share action
inside that popover, not opening the popover.
The additive `teacher_course_share_open`, `teacher_poster_prompt_copy/result`,
`learner_course_share_open`, and `learner_poster_prompt_copy/result`
contracts live in `docs/exec-plans/active/course-sharing.md`. Consumers comparing
historical activity must distinguish share attempts from popover opens;
prompt-copy success is not proof of poster generation in an external assistant.
Teacher event names and populations remain unchanged. Learner events include
eligible guests and exclude preview and missing or stale course data; their
surface is `learner_desktop_header`, `learner_mobile_header`, or
`learner_mobile_fullscreen`. New events contain only `shifu_bid`
and `surface`, with `success` or `failed` added as `outcome` on copy results.
The weekly consumer compares aggregate attempts per open and outcomes by
actor/surface, with no exact per-attempt joins. No checked-in query or dashboard
requires migration; historical direct learner clicks remain ordinary-share
attempts and must not be reinterpreted as opens of the new menu.

### Events and feature-owned payloads

| Event                 | Trigger                                                                                        | Feature-owned fields                        |
| --------------------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `course_share_click`  | After the re-entry guard accepts the deliberate click and before URL resolution/native sharing | `shifu_bid`, `surface`                      |
| `course_share_result` | Once after the accepted interaction reaches a terminal outcome                                 | `shifu_bid`, `surface`, `method`, `outcome` |

| Field       | Type   | Allowed values                                                                                   | Cardinality | Privacy class           | Why required                                 |
| ----------- | ------ | ------------------------------------------------------------------------------------------------ | ----------- | ----------------------- | -------------------------------------------- |
| `shifu_bid` | string | stable course bid                                                                                | high        | pseudonymous machine ID | group adoption by course                     |
| `surface`   | string | `teacher_header`, `learner_desktop_header`, `learner_mobile_header`, `learner_mobile_fullscreen` | low         | non-personal enum       | compare entry points and infer actor context |
| `method`    | string | `native`, `clipboard`                                                                            | low         | non-personal enum       | compare completion paths                     |
| `outcome`   | string | `success`, `failed`, `cancelled`                                                                 | low         | non-personal enum       | measure terminal result without raw errors   |

This table is also the complete application-event payload delivered to Umami.
The shared `useTracking` helper does not append identity, device, localized
timestamps, or other implicit business fields. The transport establishes the
one pseudonymous distinct ID separately through `umami.identify`, and it
overrides URL, referrer, and title with privacy-normalized routing context. The
standard Umami tracker envelope may still provide `website`, `hostname`,
browser `language`, and `screen`; these are platform fields, not application
event data. Consumers must not expect identity or page context to be duplicated
inside event data.

The producer tests assert the exact fields for native success, clipboard
success/failure, cancellation, and invalid input. They also assert that course
title, description, and URL never enter the producer payload. Separate
transport tests prove that the helper does not enrich those fields and that the
final payload remains a flat scalar allowlist.

## Verification

For every new or changed event, add focused tests that cover:

- exact event names, trigger order, and feature-owned payload keys, types, and
  enum values;
- every terminal result, including cancellation and failure when applicable;
- guest/member/teacher and preview inclusion or exclusion;
- re-render, retry, double-click, route-change, and deduplication behavior;
- absence of prohibited or incidental fields; and
- consumer calculations or fixtures when an existing query/dashboard changes.

The contract review must also record the complete delivered payload. A
feature-level test that mocks `useTracking` verifies only the producer boundary;
pair it with the shared transport tests when claiming that the final delivered
schema is compliant.

When changing the shared transport, also cover identify-before-drain ordering,
events emitted before script readiness, SPA pageview deduplication, sanitation
limits, and fail-open behavior. Local producer tests prove the code contract;
they do not prove that a production Umami site, filter, or dashboard is current.
Verify deployed analytics separately before reporting live coverage.

## Grandfathered Legacy Debt

The shared transport no longer preserves the previously grandfathered
localized `timeStamp`, implicit event identity/device fields, object
serialization, raw pageview URLs, or direct identify metadata. Any dashboard
that consumed those fields must migrate to explicit reviewed dimensions or to
Umami's pseudonymous distinct identity and normalized route context.

Remaining legacy producer debt is limited to event families that have not been
changed since this contract was introduced. Dynamic event names and legacy
aliases replaced by the 2026-08-30 remediation are no longer produced or read;
historical rows remain only inside Umami and are not part of the current
contract. Any remaining debt is tracked in `docs/QUALITY_SCORE.md` and is not
an approved example.

These behaviors are not approved examples. New code must not copy them. When a
legacy event or the shared transport is changed, apply this contract and follow
the product-approved replacement policy; do not preserve an incorrect event
solely because historical Umami rows or queries exist.

## Draft classroom rewind

- Business question: Can teachers revise draft answers or regenerate teaching successfully?
- Metric: Weekly started attempts and terminal success / failure / cancellation shares, grouped by operation. Results and starts are aggregate event counts, not one-to-one joins; navigation loss and best-effort delivery can leave gaps.
- Events: `teacher_preview_rewind_start` at an initiated classroom reload request; `teacher_preview_rewind_result` at its first terminal success, business/transport/timeout failure, or cancellation by stop, replacement, reset, navigation or unmount.
- Population: Authorized full-course draft preview requests with a reload anchor. Confirmed edits include changes to the final answer and resubmission after an edit without a confirmed outcome. Ordinary answers and continuations, repeats of a settled answer, published learning, editor Debug, blocked clicks and cancelled confirmation dialogs are excluded.
- Count and deduplication: One start and at most one result per initiated rewind, guarded by a closure shared across internal automatic continuation runs. Continuations neither start another attempt nor cancel the original; their final terminal outcome completes it. Intermediate text ends are not terminal success. No persistent identity or attempt token is added.
- Payload: `shifu_bid` and `outline_bid` are stable pseudonymous machine IDs for course/lesson grouping; `operation` is `answer_edit|regenerate`; `learning_mode` is `read|listen`; only result events add `result=success|failed|cancelled`. No anchor, input, variable names, output, URL or errors are collected.
- Consumers: Teacher draft-quality weekly Umami reports. Event names, fields and queries are unchanged. The corrected flow counts final answer edits as rewind attempts. No historical events are backfilled.
- Verification: Hook tests cover exact anchors, initiation/confirmation timing, terminal outcomes, internal continuation chains and lifecycle cancellation. Helper tests cover payload allowlisting, exclusions, deduplication and synchronous/asynchronous tracking failures.

## Editor Debug step regeneration

This event family is retired from the current frontend. The editor Debug panel
no longer offers content regeneration or its Retry action, and the Debug hook
sends reload anchors only when editing an interaction answer.
`teacher_debug_regenerate_start` and
`teacher_debug_regenerate_result` have no new frontend producer or replacement
family. Historical event names, payloads and meanings remain unchanged for
downstream reports; the following contract describes those historical events.
The backend retains shared turn rewind and answer submission without a separate
content-only rejection policy. Dedicated content-regeneration retry mappings
are removed. Exact interaction answer edits retain their separate active family
below. New runs and existing TTS behavior retain their own paths.

Historically, accepted retries after a failed or stopped regeneration used the
same attempt and terminal-result family. Retry was available only for the
current Debug session's retained logical target and was hidden during a running
request; repeated or blocked callbacks did not create additional attempts.
Retrying was a distinct accepted request with one new start and at most one
result. The retry target, checkpoint, discarded content and errors were never
included in analytics.

- Business question: Can teachers rerun a selected Debug step and its following
  steps successfully while keeping earlier output?
- Metric: Weekly initiated regeneration attempts and their terminal success,
  failure and cancellation shares, grouped by course and lesson. Starts and
  results are aggregate counts, with no per-attempt join; navigation loss and
  best-effort delivery can leave gaps. This does not measure all Debug usage
  or an exposure-to-use conversion rate.
- Events: `teacher_debug_regenerate_start` when a locally validated,
  anchored regeneration request is initiated;
  `teacher_debug_regenerate_result` at its first completed generation request,
  business or transport failure, or cancellation by stop, replacement, reset,
  navigation or unmount. Success includes both a completed lesson and a
  successful pause at the next interaction: terminal `DONE`, `TEXT_END`, or a
  clean stream close after nonterminal `DONE` confirms that request's success.
  Opening or cancelling a confirmation dialog is not an attempt. Individual
  text chunks and intermediate element events do not imply success.
- Population and surface: Authorized teachers using step regeneration in the
  course editor's Debug panel. Initial runs, full restarts, answers, ordinary
  continuations, blocked or stale targets, full-course draft classroom preview,
  published learning and guests are excluded. The shared account-level
  analytics exclusion policy applies.
- Count and deduplication: One start and at most one terminal result per
  admitted regeneration. The producer retains the completion closure across
  automatic continuation requests, so they neither start a second attempt nor
  cancel the first one. Re-entry guards reject duplicate clicks; a later
  deliberate regeneration is a new attempt. No persistent deduplication or
  correlation token is added.
- Consumers and compatibility: Teacher authoring-quality weekly Umami reports
  can still compare historical attempts and outcomes by course and lesson.
  The separate `teacher_preview_rewind_*` classroom family continues to exclude
  editor Debug; historical queries stay unchanged. Missing events after
  retirement do not represent failed regeneration requests.
- Complete delivered application-event payload: `shifu_bid` and `outline_bid`
  are stable pseudonymous course/lesson machine IDs required for grouping.
  Result events add only the low-cardinality, non-personal
  `result=success|failed|cancelled` enum. There is no step anchor, debug session
  ID, input, variable name/value, prompt, output, title, URL or error. Shared
  transport establishes pseudonymous identity and normalized routing context
  separately, without enriching event data.
- Historical delivery: The retired producer used `useTracking`; synchronous
  throws, rejected promises, missing configuration and blocked scripts could
  not affect regeneration. Its helper and hook regressions covered the
  allowlisted payload, eligibility, terminal outcomes, deduplication,
  continuation chains and best-effort delivery. Those producer-specific tests
  retire with the feature. Removal regressions must verify that Debug no longer
  exposes content regeneration or emits this family; local tests do not
  establish deployed Umami coverage.

## Editor Debug answer editing

- Business question and metric: Can teachers revise an earlier Debug answer
  successfully while preserving preceding teaching? Weekly starts and terminal
  success, failure and cancellation shares are grouped by course and lesson;
  aggregate counts are not per-attempt joins.
- Events: `teacher_debug_answer_edit_start` when a confirmed, locally validated
  anchored answer-edit request is initiated; `teacher_debug_answer_edit_result`
  at its first successful pause/completion, business/transport failure or
  cancellation by stop, replacement, reset, navigation or unmount. Opening or
  cancelling confirmation, blocked clicks and intermediate chunks emit nothing.
- Population: Authorized teachers and collaborators admitted to editor Debug
  answer editing, including accepted retries. Guests, ordinary answers,
  content regeneration, full restarts, learner and full-course preview are
  excluded; shared account-level analytics exclusions still apply.
- Deduplication: One start and at most one result per accepted request. Re-entry
  with the same answer while awaiting the first output is blocked. A different
  answer can replace that run after confirmation. Each accepted retry or later
  deliberate edit is a new attempt. Automatic continuation does not double count.
- Payload: Only stable pseudonymous `shifu_bid` and `outline_bid`; result adds
  `result=success|failed|cancelled`. No interaction anchor, Debug session ID,
  input, variable, prompt, output, title, URL or raw error is collected.
- Consumers and compatibility: Teacher authoring-quality weekly Umami reports
  consume this additive family. Historical `teacher_debug_regenerate_*`
  reporting and active `teacher_preview_rewind_*` names, meanings and payloads
  remain unchanged.
- Verification: Helper tests assert exact allowlisted payloads, eligibility,
  per-attempt deduplication, every terminal result and sync/async delivery
  failures. Hook tests assert confirmation timing, prefix preservation, retry
  and late-stream rejection. Tracking is best-effort and cannot affect teaching.

## Editor Debug course memory

- Business question: In which courses and lessons do teachers exercise saved
  cross-lesson memory while debugging? Use weekly counts to prioritize where
  to check that later lessons can reuse the values.
- Metric: Count one `teacher_debug_course_memory_committed` event per eligible
  Debug run, grouped by course and lesson. There is no denominator. Preview
  clicks and these events cannot be joined as individual attempts. The event
  measures a received server commit and does not verify browser storage
  availability or reuse by a later lesson.
- Trigger: After processing the first `debug_variables_committed` event from
  the current stream with a nonempty `course_updates` map. A qualifying map
  contains at least one server-saved answer or user-scoped memory write.
  MarkdownFlow 2.0 records answers under the complete question even without
  a declared binding. Navigation and confirmation do not qualify. Automatic
  continuation and an accepted answer edit can qualify
  within the same run.
- Population: Authorized teachers and collaborators using the course editor's
  Debug panel. Exclude optimistic answers, manual panel edits, rewind
  checkpoints, empty patches, obsolete streams, guests, published learning,
  and full-course preview. Delivery follows the shared analytics configuration
  and account exclusions. Debug introduces no separate analytics opt-in.
- Deduplication: Once per browser Debug run ID, in memory. Later turns,
  duplicate frames, and retries in that run do not count again. An explicit
  restart or opening Debug for another lesson starts a new run. Deduplication
  state stays in the browser. The Debug run ID is never sent to analytics.
- Consumers and compatibility: Teacher authoring-quality weekly Umami reports
  use this event. The event name and payload are unchanged. Earlier releases
  only recorded interaction answers that had a named binding, so segment
  comparisons at the rollout when measuring changes in Debug activity.
- Delivery and verification: Emit through `useTracking` without awaiting
  delivery. Tests cover exact payload, sensitive-field absence, trigger
  timing, exclusions, per-run deduplication and continued panel and cache
  updates when tracking throws or rejects.

| Field         | Type   | Allowed values           | Cardinality | Privacy class | Why required                                    |
| ------------- | ------ | ------------------------ | ----------- | ------------- | ----------------------------------------------- |
| `shifu_bid`   | string | Stable course identifier | high        | pseudonymous  | Group eligible runs by course                   |
| `outline_bid` | string | Stable lesson identifier | high        | pseudonymous  | Identify the lessons where memory was committed |

These two fields are the complete application-event data. Do not include
variable names or values, course or lesson titles, session or interaction IDs,
inputs, prompts, output, URLs, or errors. Identity and privacy-normalized route
context are handled separately by the shared transport.

## About dialog exposure

- Business question and metric: How often do users open About to inspect the
  running frontend version, grouped by teacher/admin versus learner surface?
  Count About exposures; this is not proof that a person read the version text.
- Event: `user_app_about_viewed`, emitted from a post-commit effect after the
  shared user menu's About dialog renders its version information. Opening the
  menu alone, closed dialogs and dialogs without a version are excluded. There
  is no attempt/result workflow.
- Population: Teacher/admin users and learners, including guests. Learner
  course preview is excluded from analytics, while retaining the version UI.
- Deduplication: Once per open lifecycle of About. Re-renders, fullscreen
  portal remounts and changes to translation, user state or tracking callbacks
  do not count again. Closing
  and opening About starts a new exposure. No persistent deduplication.
- Complete feature payload: `{ surface: 'admin' | 'learner' }`. The enum is
  low cardinality and non-personal. No version, SHA, user/account/course ID,
  authored text, URL or error is added. Shared transport continues to own
  pseudonymous identity and normalized routing context.
- Consumer: Aggregate About exposure counts by surface in Umami. This new
  event replaces the retired `user_app_version_viewed` producer, whose history
  counted passive menu-footer exposures. Keep these series separate; do not
  dual-write or combine them into one trend. No repository-owned query or
  dashboard consumes the retired event. The new event does not measure
  deployment readiness or establish the running backend version.
- Delivery: Use `useTracking`; synchronous throws, rejected promises, absent
  analytics configuration or blocked scripts do not affect version display.
- Verification: Exact event name and payload, guest/member eligibility,
  preview exclusion, post-render timing, closed/reopened/re-rendered dialogs,
  sensitive-field absence, and synchronous/asynchronous tracking failures.
  Existing shared-transport regressions cover the delivered payload contract.

## About open-source navigation

- Business question and metric: How often do users follow the open-source
  repository link from About, grouped by teacher/admin versus learner surface?
  Count deliberate link activations; this does not prove arrival at GitHub.
- Event: `user_app_open_source_clicked`, emitted by the About link's click
  handler. Merely opening About does not emit it. Native middle-click and
  context-menu navigation are outside this event's eligible population.
- Population: Teacher/admin users and learners, including guests. Learner
  course preview keeps the link but is excluded from analytics.
- Deduplication: Once per click-handler invocation. Separate deliberate
  activations count separately; there is no persistent deduplication or
  asynchronous attempt/result workflow.
- Complete feature payload: `{ surface: 'admin' | 'learner' }`. Do not add the
  destination URL, logo URL, version, SHA, user/account/course identifiers,
  authored content or errors. Shared transport owns identity and routing.
- Consumer and compatibility: Aggregate About-to-repository navigation counts
  by surface in Umami. This additive event has no predecessor or
  repository-owned query/dashboard to migrate. About exposure remains a
  separate, unchanged event contract.
- Delivery: Use `useTracking` without awaiting or preventing native link
  navigation. Missing analytics, synchronous throws and rejected promises
  must leave the link usable with its normal new-tab behavior.
- Verification: Exact event name and allowlisted payload, activation timing,
  repeated clicks, guest/member eligibility, learner-preview exclusion,
  sensitive-field absence, and synchronous/asynchronous analytics failures.

## About dismissal

- Business question and metric: Which dismissal methods do users choose for
  About on teacher/admin and learner screens? Compare accepted dismissals by
  method and surface, using About exposures as the eligible-view denominator.
- Event: `user_app_about_closed`, emitted only when an open About dialog
  transitions to closed after the close button, Escape or an accepted outside
  pointer interaction. Internal clicks, prevented outside interactions,
  fullscreen portal migration, component unmount and navigation do not count.
  Touch dismissal follows Radix's accepted click after the outside touch.
- Population: Teacher/admin users and learners, including guests, with a
  configured frontend version. Learner course preview keeps dismissal behavior
  but is excluded from analytics, matching About exposure eligibility.
- Deduplication: Once per actual open-to-closed transition. Re-renders and
  repeated callbacks cannot count a closed dialog again; reopening permits
  another dismissal. There is no persistent deduplication or attempt/result
  workflow.
- Complete feature payload: `{ surface: 'admin' | 'learner', method: 'close_button' | 'escape' | 'outside' }`.
  These are low-cardinality enums.
  Do not add version, SHA, user/account/course IDs, text, URLs, pointer details
  or errors. Shared transport owns identity and normalized routing context.
- Consumer and compatibility: Aggregate dismissals by method and surface in
  Umami. This additive event has no predecessor or repository-owned consumer
  to migrate; About exposure and source-link contracts remain unchanged.
- Delivery: Use `useTracking` after accepting the state change, without
  awaiting analytics. Missing configuration, blocked scripts, synchronous
  throws and rejected promises must not affect closing or focus restoration.
- Verification: Exact name and allowlisted payload, transition timing,
  repeated dismissal/reopening, guest/member and preview eligibility, missing
  version exclusion, internal and prevented outside interactions, touch timing,
  fullscreen migration, and synchronous/asynchronous tracking failures.

## Classroom outline recovery

- Business question and metric: how often does a user recover when the
  classroom cannot load an outline? Compare successful explicit retries
  divided by attempts in published learning and ordinary draft preview.
- Trigger: `learner_lesson_catalog_retry_attempt` fires when the classroom
  accepts a retry click after a failed request left it without a usable
  outline. A failed refresh preserves an already loaded outline. The current
  request's terminal result emits `learner_lesson_catalog_retry_result`. Successful
  outline loads count even for courses with no lessons. Rejected requests and
  empty responses count as failures. An abandoned or superseded request emits
  no result.
- Population: users opening a classroom, including guest learners and users
  opening ordinary draft preview links. Server admission still applies.
  Exclude initial loads, automatic navigation or reloads, Editor Debug, and
  clicks while a retry is pending. Delivery follows shared account analytics
  eligibility.
- Deduplication: one attempt per accepted click and at most one terminal result
  per attempt. A second deliberate retry after a failure starts a new attempt.
- Payload: only `surface=published_learning|teacher_preview`. The result also
  includes `outcome=success|failed`. No course or lesson identifier, URL,
  account data, prompt, generated text, or raw error is sent.
- Consumer and compatibility: use this additive family in weekly product and
  operations recovery reporting, grouped by surface. The events measure
  outline recovery, without inferring that teaching started. No backfill or
  dual writing. Analytics is best-effort and never affects the retry.

## Lesson PDF print

- Business question and metric: how often do learners accept printing a
  prepared lesson? Count accepted PDF actions per UTC day. This is an accepted
  use count, not a print-dialog success rate and not an exposure funnel.
- Event: `learner_lesson_pdf_download`, emitted when the enabled lesson PDF
  action accepts a click, before printing starts. The same action is the
  compact classroom header control and the desktop lesson header control.
- Population: learners and teacher preview when the lesson PDF action is
  enabled. Guests are included when the action is shown. Generating lessons,
  Ask streaming, an in-progress preparation, a stale lesson action, and
  phone layouts that do not show the control are excluded.
- Deduplication: one event per accepted click. A second accepted click counts
  again. Disabled clicks emit nothing. There is no persisted deduplication.
- Payload: `{}`. Do not send course, lesson, or chapter identifiers or titles,
  URLs, account data, lesson text, or errors. Shared transport owns identity.
- Consumer and compatibility: additive event for weekly lesson-PDF adoption.
  No predecessor, backfill, or dual write.
- Delivery: `useTracking` without awaiting it. A synchronous throw or rejected
  promise must not prevent `printLessonPdf`.
- Verification: accepted clicks and repeat clicks, disabled and stale actions,
  empty payload, prohibited fields absent, and printing when tracking throws
  or rejects.

## Course editor lesson draft save results

- Business question: How often does an editor lesson draft write fail or
  encounter a revision conflict? Use the outcome split to prioritize recovery
  for conflicts or other save failures.
- Metric: Weekly counts of completed write requests by `outcome`, and the
  share of each outcome among all delivered results in the same week. One
  result represents one save call. These are request-level shares, and
  best-effort delivery can leave gaps.
- Event and trigger: `creator_lesson_draft_save_result` when an
  `api.saveMdflow` or `api.recoverMdflow` call resolves or rejects, as its contribution to the
  editor's pending-save status ends. Emit before the follow-up draft metadata
  read. The event measures the write outcome even when another write keeps
  the indicator visible.
- Population: Signed-in teachers and collaborators with lesson edit access.
  Include debounced autosaves, outgoing lesson flushes, and writes made by
  the editor to prepare Debug, Preview, or Publish, and recovery retries that
  reach the write endpoint. Exclude writes from
  outside the editor, published learning and preview sessions, unchanged
  snapshots, and actions blocked locally. History restore uses its own
  endpoint and emits no result here. Use the shared tracking identity
  generation from when the save was scheduled. Omit the result if the identity
  or analytics eligibility changes before delivery.
- Deduplication and correlation: At most one result within a save call's
  lifecycle, even across lesson switches and metadata refreshes. A subsequent
  request, including a retry, contributes its own result. No per-attempt
  identifier or cross-event join is needed.
- Complete payload: `outcome` is a low-cardinality, non-personal string enum
  with `success` for an accepted write, `conflict` for revision conflict,
  or `failed` for any other rejection. This field provides the report split.
  No lesson content, identifiers, revision values, URLs, or error details
  enter the payload.
- Consumer and compatibility: Course authoring quality review via a weekly
  Umami event breakdown by `outcome`. This is additive, with no predecessor,
  dual write, or backfill.
- Verification: Store tests cover exact names and payloads, terminal
  outcomes, no-op writes, concurrent saves and slow metadata reads,
  identity replacement during auth recovery, and save behavior when tracking
  fails.

## Course editor lesson draft recovery

- Decision and metric: Count accepted recovery decisions to see whether
  teachers retry retained edits, copy them for manual reconciliation, discard
  them, or proceed with the saved course draft. Break down course decisions
  by Preview and Publish to see where unresolved edits interrupt work.
- Trigger and deduplication: Emit `creator_lesson_draft_recovery_action`
  once per accepted retry or copy click, confirmed discard, or resolved
  course confirmation. Closing a course confirmation counts as returning to
  editing. Discard cancellation, stale clicks, and repeat clicks during a
  pending recovery operation are excluded. A new deliberate action counts again.
  A teacher correcting a validation-rejected draft enters the same recovery
  funnel when they choose Retry save. Typing a correction emits no recovery
  event. Its retry write still reports a request outcome.
  Preview and Publish wait for writes started during draft preparation before
  showing the lessons that still have unsaved edits.
- Population: Signed-in teachers and collaborators editing a course in the
  web editor with retained lesson edits. Exclude read-only viewers and
  actions that encounter no retained edits.
- Lesson History remains unavailable while the course has retained edits.
  Record the existing `creator_lesson_history_click` only when the teacher
  activates an available History link. The recovery notice sends no history
  event.
- Complete payload: `action` is `retry`, `copy`, `discard`,
  `use_saved_draft`, or `return_to_editing`. `surface` is `editor`,
  `preview`, or `publish`. Send no content, titles, identifiers, revisions,
  URLs, or errors. Actual retry writes continue to report their result through
  `creator_lesson_draft_save_result`.
- Consumer and compatibility: The course authoring quality review uses an
  Umami breakdown by action and surface. This event is additive with no
  backfill or dual write. Publish cancellation adds a terminal outcome under
  the [publish contract](../product-specs/web-umami-contract-remediation.md#creator-publishing).
- Delivery and verification: Track best-effort via `useTracking`. Cover
  accepted and cancelled decisions, exact payloads, and action completion when
  tracking is unavailable.

## Course editor remote change sync

- Business question and metric: how often do changes made outside an open
  course editor (the course-creator skill, another tab, or another
  collaborator) reach that editor, and which areas do they touch? Count applied
  remote changes per week, and distinct courses (`shifu_bid`) receiving them,
  split by `course_settings_changed` and `outline_changed`. This informs
  whether to invest further in skill-and-editor co-editing. The event does not
  identify which tool or person made the change.
- Event: `creator_course_remote_change_applied`, emitted by the course editor
  store after a newer course-level draft revision was applied and at least one
  on-screen area actually changed. Lesson content updates stay with the
  existing lesson draft sync and are not counted here.
- Population: signed-in users with the course editor open, including
  view-only collaborators. The history page is excluded. Revisions that change
  nothing on screen, including the editor's own writes, emit nothing. A refresh
  skipped for local editing, loading or saving, or a failed refresh, emits
  nothing until it is applied.
- Deduplication: at most once per applied course revision per editor mount.
  The first reconciliation after opening a course counts only when it changed
  what was on screen. No persistent deduplication.
- Complete feature payload:

| Field                     | Type    | Allowed values           | Cardinality | Privacy class | Why required                                             |
| ------------------------- | ------- | ------------------------ | ----------- | ------------- | -------------------------------------------------------- |
| `shifu_bid`               | string  | Stable course identifier | high        | pseudonymous  | Count distinct courses receiving remote changes          |
| `course_settings_changed` | boolean | `true`, `false`          | low         | non-personal  | Split settings and prompt changes from outline changes   |
| `outline_changed`         | boolean | `true`, `false`          | low         | non-personal  | Count outline structure, name and permission changes     |
| `selection_cleared`       | boolean | `true`, `false`          | low         | non-personal  | Measure how often the open outline was deleted elsewhere |

Do not add course, chapter or lesson titles, prompts, settings values,
revision numbers, updater identity, URLs or errors.

- Consumer and compatibility: additive event with no predecessor; weekly
  aggregation in Umami. No backfill or dual write.
- Delivery: `useTracking` from the shared course store after state is applied,
  without awaiting it. A tracking failure never blocks or reverts the refresh.
- Verification: exact name and allowlisted payload, prohibited-text absence,
  no event for the baseline or no-op revisions, once per revision after a
  skipped attempt, deleted-selection flag, and refresh still applied when
  tracking throws.

## MCP authorization

Measure the share of consent prompts that reach an approved or denied result. Only signed-in users who see the verified requester and scopes are eligible. `mcp_consent` accepts one low-cardinality string field, `phase`, with values `shown`, `approved` and `denied`. Count one exposure per ticket per mount and one terminal decision after the server accepts it. Dismissals and network failures have no terminal outcome. The metric is an aggregate ratio per period.

The producer omits the ticket, redirect URL, requester, account, scopes and grant material. It emits through the shared tracker without waiting for delivery. The new event has no historical equivalent. The page tests cover signed-out and expired requests, repeated clicks, exact payloads and analytics delivery failures.

## Learner follow-up dictation

Use weekly Umami counts of attempts and terminal results to see whether
dictation returns usable text and whether learners prefer editing or sending
it. Review the funnel separately for text and Live-enabled Ask composers.

- Emit `learner_follow_up_dictation_attempt` once for an accepted microphone
  activation, before requesting browser permission. Eligible learners and
  guests use a course and active lesson anchor that allow dictation. Exclude
  teacher previews, inaccessible or disabled composers, print, repeated
  activations during the same attempt, and voice chat.
- Emit `learner_follow_up_dictation_result` once when the activation settles.
  A usable transcript is `success` independently of the text submission
  outcome. A capture, upload or transcription failure is `failed`, including
  a newly disabled course or an unavailable transcription model.
  Silence, short recordings, explicit cancellation and stale results are
  `cancelled`. Learner replacement cancels the activation while the original
  tracking identity still owns its terminal event.
- The complete attempt payload is `mode` with `text` or `live_voice`.
  The result adds `action` with `stop`, `send` or `none`, and `outcome`
  with `success`, `failed` or `cancelled`. Automatic stop is `stop`.
  Cancellation after Stop or Send retains that action. These fields are
  low-cardinality enums. There are no identifiers, recordings, draft text,
  transcripts, errors or navigation data.
- Use the shared tracker on the user action and terminal transition.
  Tracking failures leave the draft and submission flow unaffected. These
  names match the unreleased prototype, with no backfill or dual write.

## Learner answer dictation

Review weekly Umami counts by reading and listening mode to measure how often
dictating an answer yields usable text and whether learners ask to edit or
send it. Count eligible learners and guests on active editable lesson answers.
Exclude teacher previews, disabled or hidden inputs, print surfaces and voice
chat. Follow-up permission has no bearing on eligibility.

- `learner_answer_dictation_attempt` fires once per accepted microphone
  activation before requesting permission. Repeated activations while that
  operation is pending do not count.
- `learner_answer_dictation_result` fires once when the operation settles.
  A usable transcript is `success` independently of text submission. Capture,
  upload and transcription errors are `failed`, including configuration
  rejections. Silence, short recordings, cancellations and stale results
  are `cancelled`. Learner replacement
  cancels the activation while the original tracking identity still owns
  its terminal event.
- The attempt payload contains only `mode` with `read` or `listen`. Results
  add `action` with `stop`, `send` or `none`, and `outcome` with `success`,
  `failed` or `cancelled`. Automatic stop is `stop`. Cancellation after Stop
  or Send retains that action. The producer excludes all other fields.
- Use the shared tracker without waiting for delivery. A tracking failure
  leaves draft editing and submission available. The event names match the
  unreleased prototype and require no backfill or dual emission.

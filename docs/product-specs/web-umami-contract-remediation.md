---
title: Web Frontend Umami Contract Remediation
status: implemented
owner_surface: frontend
last_reviewed: 2026-11-03
canonical: true
---

# Web Frontend Umami Contract Remediation

## Goal and boundary

This specification owns the Web frontend event families migrated during the 2026-08-30
analytics remediation. It complements, and does not replace,
`docs/references/frontend-product-analytics.md`.

Umami remains best-effort product analytics. None of these events is a billing,
authentication, authorization, audit, or operational source of truth. Producers
do not send user-authored text, prompts, model output, names, descriptions,
contact details, coupon codes, credentials, complete URLs, raw errors, or
provider responses.

## Direct replacement policy

This remediation does not dual-write or retain incorrectly defined events. The
following producer and consumer names are deleted together:

- generic `visit`
- `creator_publish_click` and `creator_publish_confirm`
- `learner_login_success`
- `learner_pay_cancel`
- `creator_billing_checkout_click`
- `creator_shifu_create_click` and `creator_shifu_create_success`

The generic `visit` event has no replacement. The remaining predecessor
families are replaced by:

- `creator_publish_attempt` and `creator_publish_result`
- `learner_login_attempt` and `learner_login_result`
- `learner_pay_modal_view`, `learner_pay_modal_dismiss`,
  `learner_payment_attempt`, `learner_payment_result`, and
  `learner_payment_status`
- `creator_billing_checkout_attempt`, `creator_billing_checkout_result`, and
  `creator_billing_checkout_status`
- `creator_course_create_attempt`, `creator_course_create_result`, and
  `creator_course_create_cancel`

Producers, dashboards, alerts, exports, and ad-hoc queries must switch to those
canonical families in the same release; they must not merge with or fall back
to the old names.

Historical Umami rows under deleted names are not read or backfilled. Canonical
series start when the replacement producers are deployed, and their first
rolling windows may therefore be partial.

## Shared delivered schema

`useTracking` delivers only the producer's reviewed flat scalar event data. It
does not append `user_id`, `user_type`, `device`, or a localized timestamp. The
transport establishes one pseudonymous distinct ID separately and adds a
normalized route without credentials, query, fragment, or dynamic path values.
Umami retains its standard tracker envelope (`website`, `hostname`, browser
`language`, and `screen`); those platform fields are not duplicated into event
data. Arrays, objects, dates, `null`, and non-finite numbers are dropped.

`UmamiLoader` is the only pageview producer. One normalized pageview is emitted
on the first eligible render and after each SPA pathname transition. Query-only
changes are deduplicated; business events never synthesize pageviews.
Calls queued for a pending identity are discarded if the account changes, and
the queue is not drained until the tracker can complete `identify`; this avoids
cross-account attribution at the cost of dropping best-effort telemetry during
an identity race.

Consumer migration impact: dashboards that used the removed implicit fields,
localized `timeStamp`, full URLs/titles/referrers, dynamic route values, object
serialization, or business-event pageview backfill must migrate. These fields
are not backfilled under another name.

## Creator authoring interactions

### Multiline simulation memory edits

- Business question: do teachers use multiple lines when editing simulation
  memory, and is that use concentrated in personal information or course memory?
- Metric definition: accepted multiline edits per UTC day, grouped by
  `field_type`. This is an action count, without an exposure denominator or an
  exact user funnel.
- Event: `creator_debug_memory_multiline_edit`.
- Actor and surface: authenticated teachers in the lesson editor's Learning
  Simulation memory panel, including editable simulation values on read-only
  course previews. Learner, guest and full-course classroom previews are excluded.
- Trigger: a focused value loses focus after its value changed and its final
  value contains a newline. The existing change callback must be present.
  Unchanged values, single-line values, render and restored values emit nothing.
- Count unit and deduplication: one accepted edit per focus-to-blur cycle;
  repeated blur and re-render emit nothing. A subsequent changed edit counts
  separately. Focus snapshots are held in component memory, without persistence.
- Correlation: no resource IDs or variable keys are needed for this aggregate.
- Consumer: daily multiline-edit adoption queries owned by product analytics.
- Compatibility: additive event; existing preview events remain unchanged.
  Historical edits are not backfilled and no checked-in consumer needs migration.
- Verification: component tests cover timing, both field types, exclusions,
  deduplication, exact payload, privacy and failure isolation. Tracking failures
  never change the edited value or its existing storage and simulation path.

| Field        | Type   | Allowed values                   | Cardinality | Privacy class | Why required                                       |
| ------------ | ------ | -------------------------------- | ----------- | ------------- | -------------------------------------------------- |
| `field_type` | string | `personal_info`, `course_memory` | low         | non-personal  | Compare adoption between the two memory categories |

The complete application payload contains only `field_type`. Names, variable
keys, labels, personal information, answers and memory contents are excluded.

### Existing authoring events

- Business question: which successful authoring operations and accepted editor
  actions are used, and which Ask interaction mode is saved, without
  collecting course content or provider configuration?
- Metric definition: raw successful saves/creates and accepted actions per day,
  grouped only by the documented enums or stable business IDs. The Ask
  adoption view groups successful `creator_shifu_setting_save` rows by
  `follow_up_mode`, `price_tier`, `main_model_index`, `follow_up_model_index`,
  `main_model_fallback` and `follow_up_model_fallback`. These are usage counts, not exact user
  funnels.
- Actor and surface: authenticated teachers in the Web frontend authoring surfaces.
- Population: normal and read-only-aware producer eligibility as implemented by
  each control; failed validation, rejected API calls, and disabled controls are
  excluded unless the event explicitly represents the accepted click.
- Deduplication: no persisted dedupe. A successful API operation or accepted
  handler invocation is one count; render and React re-renders emit nothing.
- Consumer: authoring adoption queries owned by product analytics.
- Consumer change: the listed event names are retained with payloads narrowed
  in place. Queries using removed free-form fields must migrate. The
  2026-09-02 contract revision adds `follow_up_mode` to
  `creator_shifu_setting_save`; historical rows are not backfilled and a
  missing value must be treated as `legacy_unknown`, never inferred as `text`.
- The numbered-model revision replaces historical fixed-level model
  selections with `main_model_index` and `follow_up_model_index`.
  Indexes are canonical strings `1` through `9`; Live Ask uses
  `not_applicable`. Add `main_model_fallback` and `follow_up_model_fallback`
  booleans (the latter is false for Live). These fields describe the effective
  selections confirmed by the successful save, including unchanged legacy
  values resolved to model 1. No raw saved selection, configured display name,
  physical model ID, provider identity or configuration is collected.
- The decision supported is whether teachers adopt configured model choices and
  how often saved course settings still depend on compatibility fallback. The
  daily consumer groups successful saves by effective index and fallback flag;
  it must keep historical `fast|balanced|ultimate|legacy` fixed-level rows separate,
  never reinterpret them as numbered choices or backfill missing flags as false.
  No checked-in dashboard or query consumes the retired selection fields.
- The dictation settings revision adds `dictation_enabled`,
  `dictation_model_index` and `dictation_model_fallback`. Group daily
  successful course settings saves by activation first to measure opt-in,
  then by the server-confirmed effective slot (string `1` through `9`) and
  its fallback flag to measure reliance on the default binding. Both flags
  are booleans. Effective selection describes the catalog resolution even
  when activation is off or provider readiness prevents dictation.
  Historical saves lacking these fields are `legacy_unknown` for dictation.
  Existing event names, timing, eligibility and deduplication apply.
  Never send the raw slot, labels, provider/model IDs, recordings or transcripts.
- Eligible population is authenticated teachers editing writable courses,
  including drafts; learners, guest learners and learner preview are excluded.
  Failed validation, rejected API calls and read-only courses emit nothing.
  Each successful API save emits once with its submission snapshot; renders,
  option loading and Live-to-text availability checks emit nothing. There is
  no persisted deduplication. Tracking failures never change save behavior.
- The complete delivered application payload is the table below; transport adds
  no implicit business fields. Field types are string for course ID (stable,
  pseudonymous, high cardinality), enums for save/mode/price/index (bounded,
  non-personal), and booleans for toggles/fallbacks. Fallback booleans support
  adoption analysis only, never billing or audit decisions. Regression coverage
  verifies timing, privacy, exclusions, failure isolation and edits during saves.
- The 2026-10-23 editor Debug revision adds the boolean
  `has_text_variable_keys` to `creator_lesson_preview_click` for teacher-editor
  adoption analysis. It classifies the accepted click's source snapshot as true
  when `extractVariableNames` finds a name outside the historical Unicode
  letter/number/underscore identifier shape (`^[\p{L}\p{N}_]+$`); that shape is
  an analytics classification only, never a name-validation rule. The decision
  is whether teachers preview text-key prompts and need continued editor support.
  Per UTC day, the numerator is recorded accepted preview clicks with true and
  the denominator is recorded accepted preview clicks with either boolean value.
  This measures preview intent, not successful preview execution, an answer, or
  a memory write. Historical rows missing the field remain `legacy_unknown` and
  are excluded from this denominator, never inferred as false; no backfill is
  performed and existing preview-count consumers may continue counting all rows.
- Editor Debug requires a loaded lesson body in addition to course and lesson
  IDs and preview eligibility, including for read-only course previews.
  Chapters, unloaded bodies and missing eligibility or IDs emit nothing. The
  event fires once per accepted handler invocation, before saving or parsing;
  render, re-render and disabled/rejected clicks emit nothing. Repeated accepted
  clicks count separately, with no persisted deduplication. That revision's
  payload was the stable course and lesson IDs plus this low-cardinality
  boolean; no variable key, question, source, prompt, answer or other authored
  text is sent. Product analytics owns the daily adoption consumer. Tracking is
  best-effort, is not awaited, and unavailable analytics never blocks save,
  parse or preview.
- The 2026-12-01 revision adds `activation` to `creator_lesson_preview_click`
  so a keyboard return to Learning Simulation is counted separately from a
  Debug start. `start` is the existing accepted Debug action, including when
  that button is activated from the keyboard. `keyboard_reopen` is Enter or
  Space on the Learning Simulation toggle while the pane is closed, which
  opens it. The same preview eligibility applies: a loaded lesson body, course
  ID, lesson ID, and an enabled Debug action. Chapters, unloaded bodies,
  missing IDs, mouse toggles, and keyboard collapses emit nothing. Each
  accepted keyboard open counts once, with no persisted deduplication.
  `has_text_variable_keys` still classifies that action's current lesson
  snapshot. Per UTC day, keyboard-reopen adoption is the count of
  `activation=keyboard_reopen` divided by recorded clicks that include
  `activation`. Rows missing `activation` stay `legacy_unknown`, are excluded
  from that split, and are not backfilled. Those historical rows were recorded
  when the event only meant a Debug start, so a continuous start series is
  `activation=start` plus the historical rows. Consumers that count every row
  now include keyboard reopens and filter `activation` when they want starts
  only. No authored text is added. Tracking stays best-effort and never blocks
  the toggle or Debug.

Product analytics uses `creator_editor_panel_open` to compare daily accepted
opens of Catalog and Learning Simulation in the compact editor. The report
groups raw opens by `panel` (`catalog` or `simulation`) and `entry`
(`panel_control` or `debug`). These two bounded enums are the complete payload.
Each explicit panel opening counts once, including repeated opens and read-only
course access. Since the panel buttons became available inside an open workspace,
this also includes directly switching to the other panel. Historical counts
reflect the entry paths then available. Initial render,
closes, resizing, desktop controls, missing course IDs and disabled actions
are excluded. There is no exposure denominator, persistent deduplication,
course identifier, or authored content. This additive event has no backfill.
The existing keyboard-control and Debug events keep their original meanings.

The same daily report counts `creator_editor_panel_fold` to measure use of
the navigation buttons to dismiss panels. Count one accepted activation of
the already-open panel's navigation button in a compact editor with a loaded
course ID, including read-only access. Its only field is `panel` (`catalog` or
`simulation`). Pointer and keyboard activations qualify. X, Escape, opening,
switching, resizing and rerendering are excluded. Count subsequent folds
independently. This additive count starts at release with no backfill.

### Course editor panel controls above 900 px

The daily editor report uses `creator_editor_panel_toggle` to decide whether
teachers still need the catalog while working alongside Learning Simulation.
Count accepted toolbar activations per UTC day by the three fields below.
Compare catalog opens over the editor with docked opens. This is a count of
actions with no exposure denominator, joins or cross-action deduplication.

| Field | Type | Allowed values | Purpose |
| --- | --- | --- | --- |
| `panel` | enum | `catalog`, `simulation` | Identify the selected panel |
| `expanded` | boolean | true, false | Separate opens from folds |
| `presentation` | enum | `docked`, `overlay` | Identify the placement at activation |

Emit once in the toolbar handler for each pointer or keyboard activation in
a loaded course above 900 px, including read-only access. Exclude missing
course IDs, disabled controls, Debug starts, dialog dismissals, initial layout,
resizes, automatic folds and restores, and rerenders. These bounded UI values
are the entire payload. No identifiers, lesson names or authored text are sent.
This additive series starts at release without backfill. At 900 px and below
the existing compact open and fold events remain the only panel counts.
Keep the independent keyboard and Debug measurements above. Component tests
check the exact payload, gating, repeated use, and failed tracking.

The same report counts `creator_editor_catalog_backdrop_close` separately
to assess use of the shortcut for returning to the prompt. Record one event
with an empty payload per accepted click outside the floating catalog, in
both compact and split layouts with a loaded course (including read-only).
Exclude other dismissals, missing course IDs, resizes and rerenders. This is
an additive daily count with no joins, exposure denominator or backfill.
Test dismissal and focus return with tracking unavailable.

### Keyboard and assistive controls

The editor accessibility report counts daily non-pointer activations of the
outline and settings controls to decide which keyboard workflows to exercise
in usability testing. `creator_editor_control_activate` counts one accepted
native zero-detail click (keyboard or assistive activation) per control use in
a loaded authoring course, including read-only courses. Its only field is
`control`, one of `outline_expand`, `outline_collapse`, `settings_open`,
`lesson_select`, `chapter_expand`, or `chapter_collapse`.
`lesson_select` is Enter or Space on a focused catalog lesson
that is not the current lesson, counted when the editor accepts that selection
and starts loading its body. That value excludes pointer clicks, the already
selected lesson, chapters, placeholders, and a missing course ID. The lesson
still opens when tracking is unavailable, and the payload has no lesson name,
body, or identifier. Pointer clicks, onboarding signals, initial layout and
rerenders are excluded for every control. The report groups event counts by
control over each UTC day, with no exposure denominator or cross-activation
deduplication. This is an additive event and has no historical backfill.
`chapter_expand` and `chapter_collapse` count an accepted non-pointer click
that toggles the children of a catalog chapter, including Enter or Space on the
focused row. Count one event per accepted toggle, including repeated use of a
selected chapter. Empty chapters, placeholders, and courses without IDs
are excluded. The chapter values are distinct from the sidebar controls
`outline_expand` and `outline_collapse`. Tests cover visible chapter changes,
pointer and key-repeat exclusions, and continued toggling when tracking fails.
New control values start at release with no backfill.

| Event                          | Exact trigger                                                                | Complete payload                                                                                                                                                                                                               |
| ------------------------------ | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `creator_shifu_setting_save`   | After the course-settings API succeeds                                       | `shifu_bid`, `save_type`, `tts_enabled`, `default_listen_mode_enabled`, `use_learner_language`, `follow_up_mode`, `price_tier`, `main_model_index`, `follow_up_model_index`, `main_model_fallback`, `follow_up_model_fallback`, `dictation_enabled`, `dictation_model_index`, `dictation_model_fallback` |
| `creator_outline_setting_save` | After lesson settings save succeeds                                          | `shifu_bid`, `outline_bid`, `save_type`, `variant`, `learning_permission`, `hide_chapter`                                                                                                                                      |
| `creator_chapter_setting_save` | After chapter settings save succeeds                                         | `shifu_bid`, `outline_bid`, `save_type`                                                                                                                                                                                        |
| `creator_outline_create`       | After an outline unit is created                                             | `shifu_bid`, `outline_bid`, `parent_bid`                                                                                                                                                                                       |
| `creator_shifu_preview_click`  | Immediately after the enabled preview handler accepts the click, before save | `shifu_bid`                                                                                                                                                                                                                    |
| `creator_lesson_preview_click` | Eligible Debug start, or keyboard toggle that opens the lesson pane          | `shifu_bid`, `outline_bid`, `has_text_variable_keys`, `activation`                                                                                                                                                             |

Allowed enums are `save_type=auto|manual`, `follow_up_mode=text|live_voice`,
`price_tier=free|micro_paid|standard_paid`,
`variant=chapter|lesson`, and `learning_permission=normal|trial|guest`, as
defined by `LEARNING_PERMISSION` in `src/web/src/api/learning.ts`.
`activation` on `creator_lesson_preview_click` is `start|keyboard_reopen`.
Course/chapter/lesson names, descriptions, system prompts, model names, voice
IDs, provider configuration, URLs, and route text are excluded from these
contracts.

Chapter and lesson prompts are retired. Settings panels never display
their editors, read legacy prompt values, or submit prompt fields. Teaching and
Ask instruction resolution use the course prompt exclusively;
see [Course Prompts](course-prompts.md). Existing chapter and
lesson settings retain their title, permission, and visibility behavior.

### Catalog reorder saves

- Business question and metric: how often do teachers persist a changed catalog
  order? The product analytics editor adoption report counts raw
  `creator_catalog_reorder_save` events per UTC day. It has no exposure
  denominator and does not measure attempts or the save success rate.
- Trigger and population: emit after the reorder API succeeds for a pointer
  drop from the drag handle that changes sibling order or parentage in an
  editable, loaded course.
  The catalog on compact and desktop layouts uses the same event. Read-only
  viewers, missing course IDs, learner and preview surfaces, cancelled drags,
  no-op drops, expand and collapse, and failed saves are excluded. The shared
  analytics user exclusions still apply.
- Count and deduplication: one event per eligible successful drop callback.
  Renders emit nothing, and later eligible drops count independently. There
  is no persisted deduplication or cross-event join.
- Payload and compatibility: an empty object. The event is additive with no
  backfill and sends no course or outline identifiers, names, or tree data.
- Verification: cover the exact event after persistence, an unchanged drop,
  the absence of tracking for ineligible courses, and continued reordering
  when the tracking transport throws.

### Lesson body retry outcomes

- Business question: how often does selecting the same lesson again recover
  the editor after the initial lesson body could not be loaded?
- Metric: per UTC day, count recorded retry results by `outcome` and divide
  `applied` results by all recorded results to measure recovery per retry.
- Trigger and population: emit `creator_lesson_load_retry_result` when a retry
  from the selected lesson row settles in the course editor, including read-only
  access. The selected lesson must have a course ID and lesson ID, an unloaded
  body, and no load in progress. Ordinary navigation, initial loads, chapters,
  placeholders, loaded lessons, and learner surfaces are excluded.
- Count and deduplication: one result per accepted retry. The draft store
  guards the selected lesson until its load settles. Later accepted retries count
  separately. There is no persisted deduplication or cross-event join.
- Payload: only the low-cardinality, non-personal string `outcome`.
  `applied` means the body load succeeded for the selection.
  `not_applied` includes a failed request or a response superseded by navigation.
- Consumer and compatibility: product analytics can use the additive outcome
  series for editor recovery reporting. Existing preview events remain separate
  and there is no backfill.
- Verification: cover accepted retries, their outcomes, ignored clicks during
  load and after recovery, exact payload, and recovery with unavailable tracking.

### Chapter and lesson settings save outcomes (2026-11-04)

- Business question: how often do teachers successfully update chapter and
  lesson settings, through manual and automatic saves?
- Metric: daily successful settings saves grouped by event and `save_type`,
  optionally by the existing course/outline IDs. These are outcome counts,
  not prompt-edit counts, an exposure funnel, or an attempt-to-success rate.
- Population: authenticated teachers editing existing chapters or lessons.
  Read-only viewers, new unsaved outlines, invalid titles, unchanged forms,
  failed saves, and abandoned edits are excluded.
- Trigger: after a changed, valid `modifyOutline` request succeeds. Chapters
  emit `creator_chapter_setting_save`; lessons emit
  `creator_outline_setting_save`. Complete scalar payloads are listed above.
  Course and outline IDs are high-cardinality pseudonymous join keys;
  `save_type` and `variant` are low-cardinality enums, `learning_permission`
  uses the existing permission enum, and `hide_chapter` is a boolean.
  No prompt content or prompt-derived metadata is collected.
- Count unit and deduplication: one event per successful API save. Re-renders,
  closing again without changes, and loading legacy prompts emit nothing.
  Automatic and manual saves use the same contract. Tracking is best-effort;
  a synchronous throw or rejected promise must not affect saving or closing.
- Consumers and compatibility: product analytics authoring-adoption reports
  must use the new chapter settings series after deployment. Retire
  `creator_outline_prompt_save` without dual-writing or reinterpreting its
  history. Lesson settings keep their existing event name and aggregate-save
  meaning but drop `prompt_change`. Prompt-edit reports stop at deployment;
  do not backfill missing values or infer them as `unchanged`. No checked-in
  query or dashboard consumes the retired name or dimension.
- Verification: exact event names and allowlisted payloads, manual/automatic
  title and settings edits, legacy prompt exclusion, successful-save timing,
  unchanged/read-only/failed-save exclusions, duplicate-close prevention, and
  tracking-failure isolation.

## Learner navigation and shared interactions

- Business question: which live learner navigation/reset controls are used, and
  which configured support surface is opened?
- Population: guest and logged-in learners on a successfully loaded live course
  may emit navigation and reset events. Teacher preview, blocked
  access, invalid/unloaded courses, same-lesson clicks, and render-only updates
  are excluded. The support rail separately includes anyone shown the configured
  admin or invite surface.
- Deduplication: navigation and support clicks count per accepted click; reset
  confirm counts once after a successful reset.
- Consumer change: existing navigation/reset/support queries retain their event
  names; removed text/URL fields must not be queried. Generic `visit` is deleted
  without a replacement event.

The navigation usage report compares daily counts of explicit outline opens
and closes. Narrow desktop Classroom uses the existing `nav_top_expand` and
`nav_top_collapse` events when a user activates the header catalog button.
Both events retain their empty payload. Count each accepted activation once
after user initialization, including guests and teacher preview, while the
outline request is still pending and after it loads. Exclude an outline
request that failed. This matches the desktop sidebar for a loaded course.
Initial render, resizing and automatic dismissal on lesson selection are
excluded. Phone behavior is unchanged. Counts from earlier releases cover the
desktop sidebar available then. No backfill is needed.

| Event                   | Exact trigger                                                             | Complete payload                              |
| ----------------------- | ------------------------------------------------------------------------- | --------------------------------------------- |
| `nav_section_switch`    | An accepted live learner catalog navigation changes to a different lesson | `shifu_bid`, `from_lesson_id`, `to_lesson_id` |
| `reset_chapter`         | A live learner reset control accepts a click                              | `shifu_bid`, `chapter_id`                     |
| `reset_chapter_confirm` | The accepted live learner reset operation succeeds                        | `shifu_bid`, `chapter_id`, `lesson_id`        |
| `contact_us_click`      | Immediately before the configured support target opens                    | `surface`                                     |

The only contact enum is `surface=admin|invite|other`.

## Creator publishing

- Business question: how often do accepted publish attempts finish, and at
  which bounded stage do failures occur?
- Metric definition: daily `creator_publish_result` outcomes divided by
  `creator_publish_attempt` events, grouped by learning mode. There is no
  attempt ID, so the ratio is aggregate and must not be presented as a row-level
  join.
- Trigger: attempt after enabled/re-entry guards and before saving; result once
  after publication succeeds, saving or publishing fails, or the teacher
  returns to editing from the retained-edits confirmation. Existing success
  and failure values retain their meaning. Include the new cancellation
  outcome in attempt totals and report it separately from failures.
- Population: eligible authenticated teachers; invalid or disabled controls are
  excluded.
- Count unit and dedupe: one accepted handler invocation; the existing publish
  in-flight guard prevents concurrent re-entry.
- Consumer: creator publish reliability and adoption dashboard.
- Replacement: delete `creator_publish_click` and `creator_publish_confirm`
  producers and consumers. All publish queries use the attempt/result pair.

| Event                     | Fields and allowed values                                                                               |
| ------------------------- | ------------------------------------------------------------------------------------------------------- |
| `creator_publish_attempt` | `shifu_bid`; `learning_mode` is `read`, `listen`, `classroom`, or `default`                             |
| `creator_publish_result`  | attempt fields; `outcome` is `success`, `failed`, or `cancelled`; failed only: `failure_stage` is `save` or `publish` |

## Learner authentication

- Business question: what is the accepted login volume and terminal success
  rate by method?
- Metric definition: daily results divided by attempts for each `login_method`.
  Repeated deliberate attempts count again; without an attempt ID, only
  aggregate conversion is valid.
- Trigger: after local validation and terms acceptance, immediately before the
  email/password/SMS/OAuth-start request; result after local login state is committed
  or a bounded terminal failure is known. OAuth callback results correlate to
  the earlier start only at aggregate level.
- Population: guests using email, password, SMS, or Google login. Validation-only and
  terms-dialog opens are excluded.
- Verification-code submission: the SMS/email login button is visible from the
  initial render and remains disabled until the form has entered the code stage,
  the phone number or normalized email is valid, and the four-digit code is
  complete. Clicking the button and pressing Enter share the same submission
  guard. If terms acceptance is needed, confirming the dialog resumes that
  pending submission through the same guard. Dismissing the dialog, confirming
  it before sending a code, incomplete forms, and requests already in progress
  emit no login events.
- Deduplication: UI submission guards own concurrent suppression; otherwise none.
- Consumer: login conversion and reliability analysis.
- Compatibility: verification login, including a submission resumed after terms
  acceptance, uses the existing attempt/result producers and payloads. Consumers
  keep the same event names and aggregate metric; disabled-button exposure does
  not count as an attempt.
- Replacement: delete the `learner_login_success` producer and consumers. Login
  queries use `learner_login_attempt` and `learner_login_result`.

| Event                   | Fields and allowed values                                                                                                                                                                                 |
| ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `learner_login_attempt` | `login_method` is `email`, `password`, `sms`, or `google`                                                                                                                                                 |
| `learner_login_result`  | `login_method`; `outcome` is `success` or `failed`; failed only: `failure_category` is `credentials_rejected`, `rate_limited`, `request_failed`, `start_failed`, `callback_invalid`, or `callback_failed` |

Credentials, mobile/email identifiers, OAuth code/state, token, user ID, and raw
backend messages are excluded.

### Verification code resends resumed after consent

Login reliability reporting counts daily uses of the consent dialog to resume a
pending resend, grouped by login method. Guests on the SMS or email sign-in
form are eligible after the first code send has entered the code-entry stage.
Emit `learner_login_code_resend_resumed` once when Agree resumes the pending
resend, before CAPTCHA verification or code delivery. A deliberate later
resend counts again. The only field is `login_method` (`sms` or `email`).

The metric counts accepted actions. First sends, ordinary resends with consent
already checked, dialog opens or dismissals, and login submissions are excluded.
Delivery and verification outcomes belong to separate metrics. This additive
event uses the shared best-effort transport and needs no historical backfill.

### SMS sign-in CAPTCHA recovery

Login reliability reporting uses `learner_sms_captcha_retry_result` to measure
how often a completed retry gets a CAPTCHA ticket. For each day, divide
successful results by all observed results for this event. The population is
guests using the SMS sign-in form who retry the retained image and answer
after a network failure.

Emit once when each eligible verification request settles, before attempting
SMS delivery. The only field is `outcome`, either `success` (ticket obtained)
or `failed` (no ticket). Another network failure makes the next retry eligible.
Editing the answer or refreshing the image ends eligibility. Unmounting the
form, switching login methods, or opening Feedback ends the current SMS form
visit. An in-flight retry that settles after that visit is excluded, even if
the learner returns to the preserved form.
Initial requests, local validation, consent prompts, and password recovery are
excluded. Analytics delivery is best-effort. This additive event has no effect
on the existing login conversion metric.

## Device authorization

- Business question: which device-authorization prompts are resolved by the
  user, and how does that vary by a bounded operating-system category, Skill
  host platform, Skill identity, and semantic-version major bucket?
- Metric definition: approved and denied outcomes divided by prompt exposures,
  grouped only by the shared `device_os`, `from_link`, `host_platform`,
  `skill_id`, and `skill_version_major` fields. There is no request identifier,
  so this is an aggregate ratio rather than a row-level join.
- Trigger: prompt shown once after a pairing request resolves; approved or
  denied once after the corresponding API call succeeds.
- Population: authenticated users viewing a valid pending device request.
  Invalid, expired, unauthenticated, and failed-decision requests are excluded
  from terminal outcomes.
- Deduplication: exposure once per pairing code in the mounted page; the
  submitting guard prevents concurrent decisions, and only successful API
  decisions emit a terminal event.
- Consumer: device-authorization adoption and completion analysis.

| Event                      | Complete reviewed field set                                                  |
| -------------------------- | ---------------------------------------------------------------------------- |
| `device_auth_prompt_shown` | `device_os`, `from_link`, `host_platform`, `skill_id`, `skill_version_major` |
| `device_auth_approved`     | `device_os`, `from_link`, `host_platform`, `skill_id`, `skill_version_major` |
| `device_auth_denied`       | `device_os`, `from_link`, `host_platform`, `skill_id`, `skill_version_major` |

`device_os` is exactly one of `android|chromeos|ios|linux|macos|other|unknown|windows`.
`host_platform` (`workbuddy`, `doubao`, `qclaw`, `lobster`, `codex`, or
`direct`) and `skill_id` use the backend allowlists or `unattributed`.
`skill_version_major` is exactly `v0` through `v9`, `unknown`, or
`unattributed`; the caller-owned raw version is never sent. The pairing code,
handoff ID, device name, client version, IP address, raw operating-system
string, user identity, URLs, and raw errors are excluded.

## Learner payment

- Business question: which eligible payment surfaces and channels lead from a
  shown modal to an accepted attempt and a confirmed terminal outcome?
- Metric definition: over a named window, distinct `order_id` terminal outcomes
  by channel compared with distinct attempted orders; modal views provide the
  eligible-view denominator. Pending status is not a terminal result.
- Trigger: modal view once after the modal is ready; attempt when Stripe submit
  or redirect, WeChat JSAPI, or a mobile native/QR action is accepted, and when
  a desktop QR credential becomes usable; result once when paid,
  provider-failed, or a provider returns an explicit cancellation marker for a
  product-confirmed order. Closing the learner modal is abandonment only and
  never a terminal payment result. Status fires when the provider accepted work
  but the existing product flow reports a processing state, a direct status
  synchronization rejects, or the existing polling state reaches its timeout
  without confirmed payment. Analytics only observes those states; it does not
  add a query, deadline, retry, or payment-state transition.
- Population: eligible logged-in learners on desktop/mobile payment surfaces.
  Logged-out price previews can emit modal view but cannot emit payment attempt.
- Deduplication: modal view once per open lifecycle. A provider-confirmed
  terminal result closes only its matching unresolved channel; a generic
  order-level terminal result closes the remaining unresolved channel set and
  is emitted once. A deliberate retry reopens its channel.
- Correlation: `order_id` joins attempts/results to product-owned order data;
  `shifu_bid` groups by course. Both are pseudonymous machine IDs. A Stripe
  return-page order ID is eligible only after the product API has confirmed it;
  an unverified query parameter is never analytics data. When a generic
  order-level observation has no provider-confirmed channel, one distinct
  unresolved attempted channel keeps that channel and multiple distinct
  unresolved attempted channels use `channel=other`; the latest selected
  channel is never treated as proof. Direct Stripe PaymentElement and WeChat
  JSAPI confirmation evidence is retained only for the same product-owned
  order and current accepted attempt. Cross-order, cross-lifecycle, superseded,
  and already-closed provider callbacks are ignored for provider-specific
  analytics attribution while their original payment synchronization still
  runs. A generic product-owned paid observation does not carry analytics
  context through the payment hook; it resolves only from the current
  unresolved channel set and uses `channel=other` when that set is ambiguous.
- Consumer: learner checkout conversion and provider reliability dashboard.
- Replacement: delete the `learner_pay_cancel` producer and consumers. Modal
  abandonment uses only `learner_pay_modal_dismiss`; a provider-confirmed
  cancellation of an accepted payment attempt uses `learner_payment_result`
  with `outcome=cancelled`.

| Event                       | Fields and allowed values                                                                                                                                           |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `learner_pay_modal_view`    | `shifu_bid`, finite `price_amount`, `currency` as `CNY`, `USD`, or `other`                                                                                          |
| `learner_pay_modal_dismiss` | `shifu_bid`, optional `order_id`, `dismiss_surface` is `modal` or `payment_page`, `had_payment_attempt`                                                             |
| `learner_payment_attempt`   | `shifu_bid`, optional `order_id`, `channel` is `wechat_jsapi`, `wechat_qr`, `alipay_qr`, `stripe`, or `other`; `surface` is `desktop`, `mobile`, or `stripe_return` |
| `learner_payment_result`    | attempt fields; `outcome` is `success`, `failed`, or `cancelled`; failed only: `failure_category` is `provider_failed`, `missing_order`, or `status_lookup_failed`  |
| `learner_payment_status`    | attempt fields; `status=pending`                                                                                                                                    |
| `learner_coupon_apply`      | `shifu_bid`, `outcome=success`                                                                                                                                      |

The coupon value, checkout URL, client secret, provider payload, payment method,
receipt, and raw failure are excluded. A Stripe SDK or network rejection after
an accepted PaymentElement attempt records `status=pending` because the payment
outcome is unconfirmed; it does not invoke product error handling or expose the
raw rejection.

## Creator billing checkout

- Business question: which billing products and providers reach checkout and a
  terminal payment state in domestic and global markets?
- Metric definition: distinct billing-order outcomes over attempts by market,
  product type, provider, and source surface. Pending and recoverable
  confirmation states are reported separately and are never counted as terminal
  failures.
- Trigger: attempt immediately before an accepted checkout request; result once
  when the producer observes paid, an explicit checkout cancellation, or a state
  the billing state machine cannot later correct; status before a redirect/QR
  handoff, while a Stripe return remains pending, or when its confirmation is
  still recoverable.
- Population: authenticated teachers eligible for billing. Disabled,
  validation-only, and coming-soon controls are excluded.
  An orderless scheduled plan change does not block a Stripe upgrade.
  Eligible upgrades use the existing checkout attempt and outcome events.
  A Stripe upgrade blocked by a waiting order emits no attempt. Queue state
  and scheduled plan identifiers are not added to the payload.
- Deduplication: existing checkout in-flight guards prevent concurrent duplicate
  requests. Return-page status is deduped per billing order and rendered state;
  each mounted return flow invokes at most one terminal result for an order.
- Correlation: `bill_order_bid` is the pseudonymous product-owned order key. A
  Stripe return-page value is eligible only after the billing API has confirmed
  it. A cancellation additionally requires the session-local analytics marker
  written after checkout confirms a Stripe redirect; missing or unavailable
  storage suppresses the cancellation event without changing synchronization,
  UI, or retry behavior. Cancellation and confirmation-failure events omit an
  unverified query parameter.
- QR replacement compatibility: when a refresh or channel switch returns a new
  `bill_order_bid`, both subsequent synchronization and attempt/result/status
  correlation use that confirmed replacement key. The closed order retains its
  financial history; the replacement is a distinct order for outcome grouping.
  Event names, triggers, population, payload allowlist and terminal deduplication
  stay unchanged; no QR URL or provider credential is tracked.
- Consumer: billing checkout adoption and provider reliability analysis; the
  billing ledger remains the financial source of truth.
- Replacement: delete the `creator_billing_checkout_click` producer and
  consumers. Billing queries use attempt/result/status.

| Event                              | Complete reviewed field set                                                                                                                                                                                                                                                     |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `creator_billing_checkout_attempt` | applicable subset of `billing_market`, `product_type`, `product_bid`, `product_code`, `billing_interval`, finite `price_amount`, `currency`, finite `credit_amount`, `payment_provider`, `payment_channel`, `checkout_action`, `source_surface`, `source_tab`, `bill_order_bid` |
| `creator_billing_checkout_result`  | attempt fields plus `outcome` as `success`, `failed`, or `cancelled`; failed only: bounded `failure_category`                                                                                                                                                                   |
| `creator_billing_checkout_status`  | attempt fields plus `status` as `pending` or `confirmation_failed`                                                                                                                                                                                                              |

Allowed markets are `domestic|global`; product types `plan|topup`; source
surfaces `global_pricing|billing_overview|stripe_return`; providers
`stripe|alipay|wechatpay|manual|other` (`pingxx` appears only in events
recorded before its 2026-11-25 retirement; the client now reports it as
`other`); payment channels
`wx_pub_qr|alipay_qr|not_applicable`; intervals
`day|month|year|one_time|unknown`. Failure categories are
`checkout_request_failed`, `missing_order`, `missing_redirect`,
`payment_failed`, `redirect_failed`, `unexpected_status`, or `unsupported`.
Localized plan names, checkout URLs, and raw provider errors are excluded.

`confirmation_failed` is non-terminal: it means the existing product flow did
not confirm a terminal paid state. Analytics does not add retries, cache
refreshes, status branches, or user-visible messages. A later product-driven
retry may therefore emit the one terminal success for that order; it must not
emit an early failed result and a later successful result for the same
checkout.
`refunded` cannot transition back to `paid`, so the return page reports it as a
terminal failed result even when a stale return URL still contains `canceled=1`.
Confirmed paid and refunded terminal states consume the session-local Stripe
analytics marker. An explicit `canceled=1` return is recorded as a user
cancellation only after the original product synchronization runs and observes
a non-paid, non-refunded state; the event omits the unverified query order from
analytics.

## Admin navigation disclosure

The admin sidebar starts folded below 640 CSS pixels and expanded at wider
widths. Product analytics uses a weekly count of explicit opens and closes
grouped by layout to decide whether to change those defaults.

- `admin_navigation_toggle` records one accepted toggle-button activation or
  Escape dismissal by a signed-in admin workspace user with a resolved user ID.
  Keyboard and pointer activation use the same handler. Escape while the
  account menu is open closes that menu without folding navigation or recording
  a toggle. A later Escape folds compact navigation and records that dismissal.
  Automatic changes on navigation, initial render, resizing, repeated renders
  and guest redirects are excluded. Each subsequent deliberate toggle counts
  separately.
- The entire payload is `layout` (`compact` or `wide`) and `expanded` (the
  resulting boolean). The event name identifies the surface. No identifiers,
  link destinations, account details or course content are sent.
- This additive event has no predecessor, backfill or join. The weekly Umami
  query groups raw event counts by these two fields. Delivery is best effort.
  Admin layout tests cover eligibility, payload, timing and tracking failure.

## Course creation

- Business question: do accepted manual course-creation operations complete,
  and do teachers explicitly abandon an engaged manual form?
- Metric definition: raw manual API success/failure counts per accepted attempt
  within a named reporting window. Cancellation counts are separate abandoned
  form sessions, not terminal results for API attempts. No attempt identifier
  exists, so result-to-attempt ratios are aggregate reliability indicators.
- Actor and surface: authenticated teachers with resolved admin access on the
  admin course list. Guests, unresolved or denied access, and learner surfaces
  are excluded.
- Trigger: attempt immediately before the create API after local validation;
  one result after its terminal response. The unified creation dialog emits a
  manual cancellation only on explicit dismissal after a manual field edit or
  invalid manual submit attempt during that opening. Untouched and AI-only
  dismissals, programmatic closes, and successful creation do not emit cancel.
  Dismissal and duplicate submission are blocked synchronously when manual
  submission begins, throughout validation and any accepted create request.
  Invalid input releases the guard without an API attempt or result.
- Count unit and deduplication: one accepted manual submit and one terminal
  result per API operation; the form prevents duplicate pending submissions.
  Cancellation is emitted at most once per dialog opening using dialog-local
  engagement and close guards. Opening again resets engagement. Every accepted
  retry is a separate attempt; analytics never suppresses a create request.
- Correlation: shared identified-user/session context; successful results may
  join the stable `shifu_bid` to the created course. No course text is collected.
- Consumers: course-creation adoption and manual reliability reports. Repository
  consumers are the adjacent analytics helper, admin page producer, and focused
  tests; no checked-in dashboard or query consumes these events.
- Compatibility: keep the existing manual event names and payloads. Before the
  unified-dialog release, cancel meant dismissal of the separately selected
  manual modal, including an untouched form. After this release, engagement is
  established by a field edit or invalid submit attempt instead. Reports must
  separate these cancellation populations by deployment/release cohort and
  must not compare raw cancellation counts or rates across the boundary. During
  a mixed-version rollout, aggregate cancel data cannot identify a clean cohort.
  Existing attempt/result reliability remains comparable. Retired
  `creator_shifu_create_click` and `creator_shifu_create_success` stay retired.
- AI compatibility: the AI guide and installation-instruction-copy path uses its
  own event family and never emits a manual create attempt, result, or cancel.
  Its current contract is documented in the
  [AI course-entry plan](../exec-plans/completed/lobster-course-entry-analytics.md);
  historical
  `creation_path=ai_assistant` results describe only the former handoff and must
  not be combined with confirmed manual course creation.
- Verification: direct inline submission, validation and pending-submit guards,
  terminal success/failure and retry, cancellation eligibility and per-open
  deduplication, exact allowlisted payloads, exclusion of free-form fields and
  raw errors, and continued creation when tracking throws or is unavailable.

| Event                           | Fields                                                                                                                                |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `creator_course_create_attempt` | `creation_path=manual`; historical `ai_assistant` is retained for old data only                                                       |
| `creator_course_create_result`  | `creation_path=manual`; `outcome` is `success` or `failed`; success only: `shifu_bid`; failed only: `failure_category=request_failed` |
| `creator_course_create_cancel`  | `creation_path=manual`                                                                                                                |

## Learner profile assistant

- Business question: do eligible learners choose the AI-assistant collection
  route, and do accepted assistant transformations complete?
- Metric definition: raw route choices and assistant terminal results per
  attempt, grouped by source and presentation. No attempt ID exists, so only
  aggregate ratios are valid.
- Trigger: route event on an explicit assistant/back choice; attempt only when
  an assistant SSE run actually starts; result once on valid assistant output or
  a bounded terminal stream/runtime/session/missing-result failure.
- Population: learners for whom the profile collection conversation and
  assistant route are rendered; hidden/unavailable assistant controls are
  excluded.
- Deduplication: one event per accepted route action and one terminal result per
  real run attempt; queued work does not emit an early attempt.
- Consumer: profile collection route adoption and assistant reliability.
- Contract relationship: this is an additive event family with no predecessor
  alias.

| Event                                     | Fields and allowed values                                                                                                                                                  |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `learner_profile_collection_route_chosen` | `source` is `guided` or `settings`; `presentation` is `blocking` or `hidden`; `route` is `guided_questions` or `ai_assistant`                                              |
| `learner_profile_assistant_attempt`       | `source`, `presentation`                                                                                                                                                   |
| `learner_profile_assistant_result`        | `source`, `presentation`, `outcome` is `success` or `failed`; failed only: `failure_category` is `stream_failed`, `runtime_failed`, `session_expired`, or `missing_result` |

Prompts, answers, learner profile content, nickname, generated drafts, session
IDs, and raw errors are excluded.

## Learner Profile answer edits

- Business question: how often do learners submit edits to previous Profile
  answers, and how often does the replacement succeed?
- Trigger: emit `learner_profile_answer_edit` with `outcome=attempt` when a
  confirmed edit or its explicit retry starts. Emit one terminal result per
  started attempt. A committed replacement is `success`, a rejected answer
  or failed stream is `failed`, and leaving during a run is `cancelled`.
  Dismissing the confirmation before a request starts does not count.
- Population: learner Profile collection in onboarding and settings. The
  operator preview is excluded.
- Count unit: one client request attempt, with one terminal outcome guarded by
  that attempt's stream lifecycle. Retrying starts a distinct attempt.
- Consumer: Profile collection adoption and answer-edit reliability. Ratios
  are aggregate counts grouped by source and presentation.
- Payload: `source` is `guided` or `settings`; `presentation` is `blocking` or
  `hidden`; `outcome` is `attempt`, `success`, `failed` or `cancelled`.
  The event excludes question IDs, session IDs, answers, content and errors.
- Compatibility: new additive event. Existing collection and assistant
  events retain their contracts.

Validation failures during an active edit also emit the additive
`learner_profile_answer_edit_restarted` event when a fresh collection session
is initiated. Its exact two-field payload, deduplication, eligible population,
consumer and aggregate metric are defined in the canonical
[Profile restart contract](profile-onboarding-startup.md#answer-edit-restart-analytics).
The original edit still reports one `failed` outcome. Operator preview is
excluded, and notification/tracking failure never blocks the restart.

## Learning-mode selection

- Business question: which real learner mode transitions are accepted and from
  which switch surface?
- Metric definition: raw accepted transitions grouped by from/to/source over a
  named period.
- Trigger: immediately after the control accepts a different-mode selection and
  before URL/store mutation.
- Population: learners shown an enabled read/listen/classroom option; preview,
  unavailable modes, and initial local-storage restoration are excluded.
- Deduplication: selecting the already-active mode emits nothing; each real
  later transition counts once.
- Consumer: learning-mode adoption analysis.
- Contract relationship: `learner_learning_mode_select` and
  `learner_last_learning_mode` are independent semantic contracts, not aliases
  or migration writes.

`learner_learning_mode_select` fields are
`from_learning_mode=read|listen|classroom`,
`to_learning_mode=read|listen|classroom`, and
`source=mobile_switch|desktop_switch`.

`learner_last_learning_mode` measures initialization: it is emitted once when a
live learner route restores a stored course-scoped mode, with `shifu_bid`,
optional `outline_bid`, and `learning_mode=read|listen|classroom`. Preview and
missing stored preference are excluded. Capability resolution must confirm that
the stored mode remains available; a fallback to `read` after TTS or classroom
access checks emits no restoration event. An explicit selection made while a
capability check is pending also excludes the initial stored preference from
restoration reporting. It remains because that question is different from an
explicit mode-selection transition.

## Learner run start

`learner_run_start` is emitted immediately before a live learner SSE run starts
and carries only `shifu_bid`, `outline_bid`, and
`learning_mode=read|listen`. Each accepted run invocation counts once; React
renders emit nothing.

`learner_lesson_start` is a separate semantic contract, not a predecessor or
alias for `learner_run_start`. It records initialization of a live lesson with
no existing content and carries only `shifu_bid` and `outline_bid`.
`learner_run_start` measures every accepted SSE invocation, including later
continuations. Teacher preview is excluded from both contracts.

## Removed Umami diagnostics

`learner_course_info_fetch_error`, `learner_course_404_redirect`, and
`learner_course_info_non_404_error` were removed. Request failures, redirects,
and raw diagnostics belong in application logs/metrics, not product analytics.
Their old pathname, user-agent, and arbitrary error dimensions must not be
recreated in another Umami event.

## Verification and production activation

Focused tests cover exact names and payloads, forbidden-field absence, trigger
timing, success/failure/cancel/pending outcomes, deduplication, SPA route
sanitation, identity replacement, bounded queueing, and fail-open behavior.

Before using these contracts in production reporting:

1. deploy producers and transport together, keeping
   `data-auto-track="false"` so only the reviewed manual identify, pageview,
   and event producers can send analytics;
2. remove every deleted producer and every dashboard, alert, export, or ad-hoc
   consumer of its old name in the same release;
3. do not query or backfill historical rows under deleted names; start each
   canonical series at deployment; and
4. verify representative canonical events and their production consumers in
   each production Umami site without copying sensitive payloads into tickets
   or logs.

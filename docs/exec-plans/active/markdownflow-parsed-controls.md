---
title: Hand Authored Controls to the Model Already Parsed
status: in-progress
owner_surface: learner
last_reviewed: 2026-12-30
canonical: false
---

# Hand Authored Controls to the Model Already Parsed

## Purpose / Big Picture

Learners often saw an interaction control with no question before it, or with
the wrong options or input hint. The lesson model had to read the author's
`?[...]` notation and transcribe it into `interact` arguments while also
teaching, and a flash-tier model got that transcription wrong often enough to
notice. The host now parses each authored control and gives the model the
finished `interact` arguments, so the model copies them and spends its effort
on asking the question in prose.

## Progress

- [x] 2026-12-04 10:20 UTC: Measured the old behaviour on eleven models. Five
  prompt-only rewrites did not improve on the existing prompts.
- [x] 2026-12-04 11:20 UTC: Prototyped host-side parsing behind an environment
  switch and measured it on DeepSeek V4.1 Flash.
- [x] 2026-12-04 19:30 UTC: Fixed the two regressions the prototype introduced
  (a copied tag in prose, and a silent repeat of an answered question) and
  measured again with 180 conversations per arm.
- [x] 2026-12-11 22:40 UTC: Rebased on `main`, removed the switch, replaced the
  notation prompt, added engine regressions and updated the pinned prompt hash.
- [x] 2026-12-11 23:20 UTC: Compared the rebased branch with current `main`.
  One lesson opened on its control with nothing said in 6 of 10 runs; added a
  guard for that and measured the branch again.
- [x] 2026-12-12 02:10 UTC: Opened the pull request.
- [x] 2026-12-12 04:30 UTC: CI and review showed the change reached the
  Profile runtime and disagreed with the syntax parser on some controls. Made
  it a per-session request from the host and render only what both readers
  agree on.
- [x] 2026-12-14 07:40 UTC: Rebased on `main` again as one commit and repeated
  the live comparison on the per-session version.
- [x] 2026-12-19 22:27 UTC: Reproduced the review cases with offline models.
  Fixed silent feedback retries, opening choices, continuation after a hint,
  literal examples and text inputs without hints.
- [x] 2026-12-19 22:36 UTC: Allowed the missing feedback to accompany a
  terminal repair after a successful memory write. Verified a retry cannot
  overwrite that note by replaying the completed call.
- [x] 2026-12-19 22:39 UTC: Verified that the final permitted streamed
  repair can show the restored input even if the model stays silent.
- [x] 2026-12-20 00:58 UTC: Compared all 23 live fixtures across eight models
  at `b937f6770` and `0db656c57`, with ten conversations per fixture and model.
- [x] 2026-12-20 03:00 UTC: Aligned the parsed script, the tool field guidance
  and the retry for missing options. Verified both choice-only and
  mixed-input retries against the old and revised engine.
- [x] 2026-12-20 03:40 UTC: Reproduced a silent answer input after a
  navigation click and session reload. Verified the repair against a
  submitted answer and the original notation in the same test.
- [x] 2026-12-20 04:15 UTC: Compared all 23 scenarios on eight models.
  OpenRouter credit limits left 268 of 1,840 planned repetitions unavailable.
- [x] 2026-12-20 04:16 UTC: Replayed the failing GLM correction with the
  new retry prompt. A fresh GLM response retained the original question key.
- [ ] 2026-12-20 04:16 UTC: Complete the remaining repetitions when the
  provider accepts the full lesson inputs again.
- [x] 2026-12-21 05:10 UTC: Traced incomplete questions to missing prompts,
  truncated checking directions and paraphrases in tool calls. Reproduced
  the prompt conflicts and the mismatch repair in the offline engine.
- [x] 2026-12-21 05:14 UTC: Rechecked the correction on Sol and three Flash
  model IDs. Inspected the visible question and input even when the judge
  passed an incomplete question.
- [x] 2026-12-21 11:55 UTC: Shortened the answer review and separated the
  forms of feedback. Tested the follow-up with and without translation
  and checked both answers after a session reload.
- [x] 2026-12-21 11:59 UTC: Compared the two dated Flash models on Ark
  against `9c99c86f8` and tested shorter author instructions separately.

## Surprises & Discoveries

In three baseline runs on Ark Flash 1214, moving the deliverable ahead of
the file and time range moved the partial question to the deliverable.
Removing just the one-direction instruction while keeping the request to
ask once gave all three details in ten of ten revised runs. In all ten,
the follow-up reused the original answer key. A question can pass the
prose check while replacing the original answer.

Of the 14 additional misses on 1,688 comparable steps, eight came at
the opening, two followed a navigation click and four came in corrections.
Corrections still accounted for 50 of the 61 misses. The answer review
treated a compound sentence as independent checks even when the author
had already specified a single judgment involving several details.
The model could also ask the full question and lose the input by repeatedly
paraphrasing the question in its tool call. Scoring only visible inputs
would miss that failure.

Some models called the tool with just its type. On a mixed input, the
first diagnostic then asked for the missing question without mentioning
the missing choices. Another model included the closing JSON quote in the
input hint. In two corrections, the model marked an ordinary second attempt
as a new question, so the right answer left the original mistake in memory.

The first full run of the revised prompt exposed a different boundary.
Five Flash 1214 turns after a navigation click delivered a bare answer
control. The engine sent the full answer review instructions after a
click and exempted that turn from its check for missing opening prose.

The course streams ordinary answer feedback. When a silent duplicate call
triggered a retry asking for feedback, the repair hook instructed the model
to send only a tool call and suppressed the new prose. A passing answer
could finish without confirmation. An incorrect answer could exhaust the
repair budget before showing a hint.

Missing questions track model capability far more than prompt wording. With
the unchanged prompts, three larger OpenAI models asked every question while
six flash-tier models missed between 3% and 62% of them.

The prototype moved the old mistake rather than removing it. Models that used
to copy `?[...]` into prose copied the new tag instead, in 5 of 90
conversations, and one invented the learner's answer and carried on. The
engine already had a recovery path for a tool call written as text, so the tag
joined it.

Putting ready arguments in the script also made one model repeat an answered
question in an otherwise empty response, attaching its feedback to the call.
The same repeat appeared without the change in 2 of 10 runs of that lesson, so
the guard applies to every lesson.

After the rebase, one lesson's opening turn was the `interact` call alone in 6
of 10 runs: the model skipped the teaching before the control. Earlier runs of
the same lesson had not done this, so a small prompt difference is enough to
tip a lesson into it. Nothing has been streamed at that point, which removes
the reason question-visibility retries were dropped on 2026-11-11: there is no
prose on screen to repeat.

Backend CI failed in the Profile runtime, which this plan had not exercised:
it asks a question with the call alone by design, and its option values may
name a `{{variable}}` that only the model can fill in. The browser harness's
model stub also recognised the lesson by its `?[...]` text. Review found that
the engine's control scanner, written to repair model output, reads mixed
`||` and `|`, a second `...` and a second `//` differently from the syntax
parser.

## Decision Log

- 2026-12-04: Keep the `interact` tool schema and the stored call history
  unchanged. A control-id-only call would have been stricter, but eight
  modules read raw `interact` arguments from history.
- 2026-12-04: Render controls as `<control>{json}</control>` in the first
  message only. The session keeps the author's script, so parsing, section
  lookup and quote validation still read the original notation.
- 2026-12-04: A copied tag at a line start is refused the same way as a
  written `<interact>` tag. The rest of that response is withheld as well,
  because it was written past a control the learner never saw.
- 2026-12-04: Leave a tag in the middle of a line alone. No run produced one,
  and withholding it would require holding every line that contains `<`.
- 2026-12-11: Leave the other prompts' "binding" wording in place. The
  notation prompt states that a control's `question` is that binding, and this
  is the combination the live runs measured.
- 2026-12-11: The silent-repeat guard is not limited to authored controls or
  to a switch. A direction correction and a pause without a question are
  exempt, because both legitimately arrive without prose.

- 2026-12-11: Refuse an answer control called with nothing written, but only
  in a turn that opens the lesson or answers a learner's message, and never on
  the last retry. A carried-on turn may open with the control of a question
  the previous turn wrote, and a turn answering a submission may carry its
  feedback in the call under the feedback contract. This checks that prose
  exists, not whether it contains a question.
- 2026-12-12: The host asks for parsed controls per session, through
  `ScriptBundle.parsed_controls`, and only the course runtime does. This
  supersedes "removed the switch": the default engine, the Profile runtime and
  every session already started keep the notation, its prompt and the earlier
  behaviour. The flag is saved with the session, so one lesson never changes
  form midway. The parsed-controls prompt is `syntax_controls.md`; `syntax.md`
  is unchanged.
- 2026-12-12: Render only when the host can stand behind every control in the
  script; otherwise the whole lesson keeps its notation. That covers a control
  the engine scanner and the syntax parser read differently, one whose options
  or placeholder name a `{{variable}}`, and one inside a `===` span or `!===`
  block. Aligning the scanner with the parser would change how existing
  lessons bind answers, which is a separate problem.
- 2026-12-12: A `display//value` choice splits at its first `//`, as the
  syntax parser does, so a URL value is kept whole. This also corrects the
  existing authored-value match.
- 2026-12-12: The opening guard applies only to parsed-controls lessons and
  counts only prose the stream filter let through, so a withheld `<control>`
  tag is not taken for teaching.

- 2026-12-14: A parsed-controls lesson does not read the model's options as
  notation again. They were handed over already read, and a second reading
  merged an option written `a\\.` with a sibling written `a\.`.
- 2026-12-14: Text withheld after a copied `<control>` tag stays in the stored
  response, as the body of a written `<interact>` tag already does. Trimming
  stored model responses would change the history several modules read; the
  retry message tells the model what the learner was not shown, and the usual
  withheld text is the tag itself.
- 2026-12-19: Compare the restored control only on the turn that returns its
  answer. Check the prose before the call with the stream markup filter.
  A silent repeat permits new model prose on the next feedback repair.
  A printed copy beside that same real call can be dismissed when it
  matches the answered control. Other printed questions still block
  completion across retries.
- 2026-12-19: The streamed feedback budget can run out before the tool
  retry budget. Use whichever ends first to decide when to show a valid
  repeated input. Keep validation of structured corrections unchanged.
- 2026-12-19: Follow the syntax parser for text bindings without hints and
  longer preservation fences. Mask variable markers at their original
  offsets so delimiters inside a name cannot end an example early.

- 2026-12-20: Present the complete choice list first and the widget type
  last in the parsed JSON. Separate the question the learner sees from
  the values to send in one tool call. On a type-only call, ask for the
  missing options and the rest of the control in the same retry. Never
  infer a question or its choices from a widget type.
- 2026-12-20: Distinguish an ordinary retry of the same authored answer,
  a structured checking direction with its own question, and a genuinely
  additional input. A shared placeholder cannot identify the answer.
  Assigning work alone does not request another submission.
- 2026-12-20: Translate the display label and input hint when the course
  requests another language. Send the original submission value, using
  the original display label when the author omitted an explicit value.
- 2026-12-20: A standalone click on an unbound single button in a parsed
  lesson starts the next step. Give the model navigation instructions
  and reuse the bounded check for an answer input without visible prose.
  Keep actual submissions, grouped replies and automatic continuations on
  their existing paths. The engine still cannot write the question itself.
- 2026-12-20: When a structured direction reuses the original question,
  ask the model to check the feedback branch before changing the question.
  An ordinary request to try again uses authored help and the original key.
  Keep the distinct-question requirement for a real structured direction.
- 2026-12-21: Use the full prompt for this step when a control identifier
  accompanies it. Ask the original question again for an ordinary retry.
  For a checking direction, count independent judgments. Keep all details
  the author explicitly requests in the current judgment together. Separate
  unrelated gaps and conditional examples. Keep this rule in the shared
  answer review and tool guidance for both script formats.
- 2026-12-21: After a streamed correction fails the wording check, show the
  model up to 512 characters from the end of its own delivered prose as a
  copy source. This covers a 255-character question with room for formatting.
  Buffered retries still write the whole response. The host supplies no
  learner-facing words and the existing validation and retry budget remain.
- 2026-12-21: Separate a prescribed check from a choice of hints. Reusing
  the input hint for a new counted check leaves the original answer in
  place. An explicit retry of the original question keeps its key. Translate
  required details together when teaching in another language. Keep model
  selection, tool validation, repair limits and the evaluation catalog fixed.
- 2026-12-30: Keep deriving a session's form from its script on every turn
  instead of saving the outcome. Editor debug can replace the script of a
  session in progress and rewrites the first message from it, so the prompt
  and that message change together only while both come from the same
  reading. The cost is bounded: a later release that changes which scripts
  can be rendered moves a lesson in progress to the notation prompt while its
  first message keeps the tags, until that lesson is restarted.

## Outcomes & Retrospective

On December 21, ten runs of each of the 23 original live cases on Ark
went from 215 to 222 passes on Flash 1214 and from 212 to 224 on 1017.
Model validation retries rose from 51 to 70 and from 42 to 56 respectively.
Two 1214 corrections did not deliver an input after exhausting repairs.
The increased pass count includes improved exact quotation on the density
exercise and does not establish a reliable fix for partial questions.

Including twenty extra runs per version of the unchanged sales task,
1214 asked about all three details with an input in 13 then 15 of 30
conversations. It kept both answers in 6 then 22. On 1017 the corresponding
counts were 28 then 26 for coverage and 1 then 30 for separate answers.
Check pacing independently, since a second question can precede the check.

As a separate authoring experiment, prescribe one checking direction and
give the exact acknowledgement and question together, then wait. For
example, "A is correct. If you received only 'Analyze the sales data',
could you determine the file, time range and deliverable?" Both versions
of both models included all three details in a single question ten times
out of ten with the original-language equivalent. The revised feedback
instructions also kept both answers in ten runs on 1214 and eight on
1017, up from two and three respectively. Keep this experiment separate
from the unchanged catalog.

On December 21 the revised prompt passed ten of ten Sol runs of the
instruction comparison. The previous day's revised prompt passed none.
The first Sol repetition also passed all 23 live scenarios. In fresh
comparison runs against `5832cf70b`, Flash 1017 delivered the entire check
and its input in four of four conversations, up from zero. It needed
repairs to copy the visible wording. Flash 1214 still delivered both in
only one of four in each version. The Flash alias went from one of two
to two of two but still asked an extra question. These small samples
measure this lesson only. The same-model judge accepted one file-only
question on Flash 1214, so manually check every requested detail and
the presence of the input separately from the overall verdict.

On December 20, matched 1,572 live conversations per version by model,
fixture and repetition. All eight models covered every fixture. The two
dated Flash models, the OpenRouter Flash alias and Sol completed ten runs
per fixture. GLM, Qwen, Hydrogen and Helium have fewer runs. The earlier
two versions retain their original same-day outputs. The revised column
uses `3ae6bd00e` for 20 fixtures and `e7e657969` for all three navigation
and pause fixtures. No other observed fixture resumed an unbound single
button. Of the included conversations, 45 used a 2,048-token teaching
output cap on retry after HTTP 402. None reached it.

| Measure | main b937f6770 | PR 0db656c57 | Revised |
| --- | ---: | ---: | ---: |
| Conversations passed | 1,325 | 1,423 | 1,436 |
| Wrong control arguments | 84 | 13 | 1 |
| Extra or missing controls | 45 | 51 | 40 |
| Incorrect memory | 0 | 2 | 1 |
| Markup exposed | 15 | 0 | 0 |
| Missing or incomplete questions on the same 1,688 graded steps | 85 | 47 | 61 |
| Blank prose on graded steps with an input | 24 | 1 | 0 |
| Tool retries | 297 | 318 | 270 |

The three newest legacy fixtures gained 18 passing conversations over
the previous PR. The other 20 lost five. Flash 1017 passed nine of ten
mixed lessons, up from one. Flash 1214 passed all ten board game
conversations, up from three.
The more frequent incomplete questions include partially asked correction
prompts and explanations with no explicit question. In the separate
181 matched navigation reruns, five blank questions fell to zero.

The single remaining argument and memory error came from the same GLM
conversation. Its original key was correct but its feedback type was
wrong. A retry told it to change the key. The table retains that failure.
After clarifying the retry, replaying the two recorded responses and
requesting only the repair from live GLM preserved the binding. A separate
offline regression checks the repair contract. The full matrix has not
been repeated for that final wording change.

The December 19 offline tests exercise both feedback outcomes and reload
the saved session to verify that the model's feedback appears once. A hint
followed by a separate continuation now takes three model requests across
the lesson, down from six. The same 257 tests in four files had 30 failures
at `7b28d0e8d`, eight at `592679adb` and none after the final repair.
The last eight cases involved a memory write alongside a repeated control.
The repair now permits exactly one terminal tool while preserving successful
sibling calls. All 33 offline replays matched their expected outcomes,
including two deliberate failure cases. The older single-model comparisons
below predate the December 19 fixes.

Before the rebase, on DeepSeek V4.1 Flash at temperature 0.3 with 180
conversations per arm: missing questions fell from 14 of 199 to 2 of 199,
conversations with wrong control arguments from 5 to 0, behaviour failures
from 26 to 3, and tool retries rose from 32 to 43. Both remaining missing
questions were in a lesson with no authored control.

After the rebase, against current `main`, same model and settings, 180
conversations per arm:

| Measure | `main` | This branch |
| --- | --- | --- |
| Control shown without its question | 12 of 200 | 9 of 200 |
| The same, in lessons with authored controls and no feedback retry | 8 | 1 |
| Conversations with wrong control arguments | 7 | 0 |
| Conversations with notation or a tag in prose | 2 | 0 |
| Steps with an extra or missing control | 3 | 0 |
| Conversations with a behaviour failure | 22 | 9 |
| Tool retries | 32 | 40 |
| Model requests | 536 | 540 |

Eight of the branch's nine missing questions are outside what this change
addresses: five in a lesson with no authored control, and three where the
model rewords the question after a wrong answer. `main` had already improved
on the 2026-12-04 baseline through its own binding repairs, so the gain here
is smaller than the earlier comparison suggested. The evidence is one model,
with that same model as judge.

On 2026-12-14, after the per-session rework and a second rebase, this branch
at f9ad22067 against `main` at 4862b2783, same model and settings, 180
conversations per arm:

| Measure | `main` | This branch |
| --- | --- | --- |
| Control shown without its question | 11 of 200 | 2 of 200 |
| Conversations with wrong control arguments | 7 | 0 |
| Conversations with notation or a tag in prose | 1 | 0 |
| Conversations with an extra or missing control | 8 | 3 |
| Conversations with a behaviour failure | 36 | 15 |
| Tool retries | 36 | 51 |
| Model requests | 528 | 544 |

One case, `lf-feedback-checking-placeholder`, fails on both arms, 9 and 10 of
10 runs, on a check this change does not affect: it wants the learner's
sentence quoted with its capital letter and the model quotes it in lower case.
Without that case the behaviour failures are 27 and 5. Both remaining missing
questions are in one lesson where the model rewords the question after a wrong
answer. The three remaining extra or missing controls are one conversation
each in three lessons. Retries rise because the guards send a silent control
back to the model. This is one run per arm. Five of the nine missing questions
in the previous table were in a lesson with no authored control, which missed
none this time; one run does not show that as an improvement.

## Context and Orientation

- `src/api/markdownflow/engine/tools.py`: `control_arguments` and
  `render_controls_as_arguments` turn a parsed control into arguments;
  `asks_the_answered_question_in_silence` is the repeat guard in `interact`.
- `src/api/markdownflow/engine/script.py`: `render_script_documents` renders
  the script section of the first message.
- `src/api/markdownflow/engine/interaction_markup.py`: the stream filter and
  the retry text for a tag written as content.
- `src/api/markdownflow/engine/feedback_repair.py`: permissions for model
  prose on the next streamed answer repair.
- `src/api/markdownflow/engine/prompts/syntax_controls.md`: what the model is
  told in a parsed-controls lesson, in place of `syntax.md`.
- `src/api/flaskr/service/learn/agent/run_agent.py`: the course runtime asks
  for parsed controls when it starts a session.
- `src/api/scripts/evaluate_mdf_interactions.py`: the replay and live
  evaluator; it now reports a tag that reaches the learner.

## Plan of Work

Parse in the host, hand over arguments, keep the tool contract, and recover
from the two failure shapes the new format invites. Measure each step on the
live evaluator against the same model and temperature as production.

## Concrete Steps

1. Render each live control as its `interact` arguments in the first message.
2. Replace the notation prompt's reading rules with copying rules.
3. Refuse a copied tag and withhold what follows it in that response.
4. Refuse a silent repeat of the question just answered.
5. Refuse an answer control that opens a lesson or a reply with nothing said.
6. Add engine regressions and update the pinned prompt hash.

## Validation and Acceptance

A lesson with authored controls reaches the model with no `?[` outside
literal Markdown. A model that copies the tag into prose shows the learner the
question only, and the interaction is raised through the tool. A model that
answers a submission with nothing but the same question is asked again and
goes on with feedback. A model that opens a lesson with the call alone is
asked to deliver the teaching and the question first; if it never does, the
control is still shown on the last attempt. A choice without a binding
needs opening prose, while one navigation button can stand alone. A
question binding without a hint must save its own answer even when the
next input has a hint.

    cd src/api && python -m pytest tests/markdownflow/ -q
    cd src/api && python scripts/evaluate_mdf_interactions.py --suite all

For a live comparison, run the evaluator with `--live`, the production model,
`--temperature 0.3` and `--repeat 10` on this branch and on `main`, and compare
`prose_question`, `question.*` and `narrated_controls`.

## Idempotence and Recovery

A saved script bundle gains an optional `parsed_controls` key, written only
when set. Sessions saved before this change have no key and resume on the
notation exactly as before. Reverting the change makes later code ignore the
key; a session started with it then reads its already-sent first message
under the notation prompt until the lesson is restarted.

## Interfaces and Dependencies

The `interact` tool schema and interaction events are unchanged.
`ScriptBundle` gains `parsed_controls`, default off. With it, the first user
message's `<script>` section contains `<control>` tags in place of live
`?[...]` controls; constraints and extra documents are unchanged. The browser
harness's model stub recognises both forms. Hosts that filter narrated `?[...]` keep doing so,
and the engine withholds a copied `<control>` tag before a host sees it.

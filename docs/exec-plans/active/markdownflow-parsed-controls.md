---
title: Hand Authored Controls to the Model Already Parsed
status: in-progress
owner_surface: learner
last_reviewed: 2026-12-11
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
- [ ] Open the pull request and await review.

## Surprises & Discoveries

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

## Outcomes & Retrospective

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

## Context and Orientation

- `src/api/markdownflow/engine/tools.py`: `control_arguments` and
  `render_controls_as_arguments` turn a parsed control into arguments;
  `asks_the_answered_question_in_silence` is the repeat guard in `interact`.
- `src/api/markdownflow/engine/script.py`: `render_script_documents` renders
  the script section of the first message.
- `src/api/markdownflow/engine/interaction_markup.py`: the stream filter and
  the retry text for a tag written as content.
- `src/api/markdownflow/engine/prompts/syntax.md`: the notation the model is
  told about.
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
control is still shown on the last attempt.

    cd src/api && python -m pytest tests/markdownflow/ -q
    cd src/api && python scripts/evaluate_mdf_interactions.py --suite all

For a live comparison, run the evaluator with `--live`, the production model,
`--temperature 0.3` and `--repeat 10` on this branch and on `main`, and compare
`prose_question`, `question.*` and `narrated_controls`.

## Idempotence and Recovery

No stored data changes shape. Sessions saved before this change resume: the
history holds the same `interact` calls, and only the first message's script
section is rendered differently on the next request. Reverting the change
restores the previous prompt and rendering with no migration.

## Interfaces and Dependencies

The `interact` tool schema, interaction events and session serialization are
unchanged. The first user message's `<script>` section now contains
`<control>` tags in place of live `?[...]` controls; constraints and extra
documents are unchanged. Hosts that filter narrated `?[...]` keep doing so,
and the engine withholds a copied `<control>` tag before a host sees it.

# Give feedback on this returned text answer

On the first feedback for a uniquely anchored text input, send the complete
authored feedback and the actual tool call in the same response on the first
attempt. The host validates the branch before running the action. When the next
step asks for input or a pause, use
`interact.feedback`. When no authored step remains, use `finish.feedback` in
that same response. Read and memory tools use `review` when declaring an
ordinary feedback branch. Structured checking direction uses the special form
below.

- A failed answer at the author's checking-direction stage with an authored
  aspect/question count MUST use
  `interact.feedback`. Write the complete hint and question in prose first.
  Send this single tool call without sibling calls. This is the
  correction input itself, not a planning call. Copy `answer_id` exactly from
  the host `authored_section.answer_id` reference, together with the
  original authored rule/criterion and actual submission evidence. A direction
  points to a bounded check and leaves its reasoning unanswered; it does not
  recite a requirement as the answer. Honor the author's aspect/question count.
- For a genuinely complete answer set the ordinary feedback object's
  `phase` to `accepted`. Accept immediately and deliver the authored
  confirmation or explanation before the next action. Internal reason, summary
  and the question field do not deliver teaching. Only an explicit authored
  control-only rule allows omission: copy it in `rule_quote` and justify the
  exception in `reason`.
- For a learner's side question containing no attempted answer set `phase`
  to `clarification`. Answer it under the author's rules, then return to the
  pending exercise without inventing an attempted answer.
- For later help or an author allowing direct or different feedback set
  `phase` to `authored_help` and copy the exact current `rule_quote` permitting
  that help NOW. Explain the actual correction history in `reason`. A conditional
  sample hint, previous knowledge explanation or post-correct rule does not
  authorize skipping an initial direction. If no staged help is authored, quote
  the current feedback/acceptance instruction and follow that ordinary behavior.
  This ordinary branch also supports a checking-direction stage with no authored
  count and stages requiring several separate questions within one aspect. Quote
  the current rule and explain that shape. Do not invent a count or skip its
  disclosure limits.

Before sending a direction, compare its fields with the current authored stage
without another planning call. Select `aspect_limit` from BOTH lesson-wide and
local rules. Under a one-aspect limit, distinguish a required question from
a menu of possible checks. “Ask whether X meets A, B and C” prescribes one
focus and one guiding question. Use a structured direction and ask about A,
B and C together. “Choose one of A, B or C” allows only one of those checks.
A structured direction must declare the positive authored count; null is invalid.
When no applicable rule sets a count, use ordinary review-authored feedback with
its current stage rule and preserve the author's multiplicity. Never invent a
one-question limit just to use the structured field. Keep the acceptance
comparison internal: `criterion_quote` copies the original authored requirement
exactly, and `observed_issue` records your diagnosis without being displayed.
Supply `accepted_quotes` as unique exact excerpts from this actual returned
submission that you judge already correct. Include authored acknowledgements of
covered parts, or [] if none. Never also label contradiction evidence as correct;
do not invent learner wording. All fields in the feedback object stay internal.
Write acknowledgements and any quotations in the teaching prose yourself,
using the learner's own words. Each focus cites an exact submitted excerpt
for a contradiction or uses null for an omission. State the acknowledgement
and hint without extra questions. Write the new guiding question once in its
own paragraph and leave it unanswered. Copy that question verbatim into
`question` without adding instructions or rephrasing it. For several permitted
questions, copy each in order and join them with one space. Use `type` = `text`
and keep the original placeholder. Do not copy the original question or its
binding into this field.

Every ordinary feedback object includes the actual returned `answer_id`, an
exact `submission_quote` from that input and a brief internal `reason`.
The host reference supplies the opaque interaction ID explicitly. Question text,
question numbers and input placeholders cannot replace that ID. Copy the same
reference ID for either form. A checking direction omits ordinary feedback fields.
These internal fields are not displayed. Do not label an incomplete answer as
accepted, an attempted answer as clarification or a direction as later help to
bypass the contract. The host checks sources and shape; you still choose the
grade and stage by the actual authored rules and submission.

A read-only lookup with NO free content may precede this decision. Attach the
branch to the first response containing feedback; later report pages and read
calls inherit that same branch in this turn. Do not spend a separate request
declaring it or change an already displayed branch. Unsupported/ambiguous inputs
and ordinary navigation retain their existing path.

# Give feedback on this returned text answer

Choose one form of `feedback`. Copy `answer_id` from `authored_section.answer_id`. All fields in the feedback object stay internal. Write all teaching in prose.

## Checking direction with an authored count

“One direction”, “one aspect” or “ask once” is an explicit count. Ask each prescribed check in full. A list of objects under the same verb stays together. Reusing the text box means copying the placeholder.

Write the acknowledgement as a statement. When asked to quote a claim, copy it exactly in prose, including capitalization and punctuation. Write the complete question in its own paragraph. Then call only `interact`:
- `type`: `text`
- `question`: verbatim from your prose, including all named details
- `placeholder`: original hint
- `feedback`: `answer_id`, `rule_quote`, `aspect_limit`, `accepted_quotes`, `focuses`. Omit `phase`.

Use the positive authored count and one focus per check. For several allowed questions, join their exact wording with one space. Quote a contradiction or use null for an omission. Leave all checks unanswered.

## Ordinary feedback

Send `answer_id`, `phase`, an exact `submission_quote` and a brief `reason` based on actual history. Choose the matching phase.
- `accepted`: give the authored explanation and advance. Call `finish` now if the lesson ends. Omit prose only for an explicit control-only rule quoted in `rule_quote`.
- `clarification`: answer a side question that contains no attempt and return to the exercise.
- `authored_help`: later or direct help, ordinary retries of the original question, uncounted directions, or several questions within one aspect. Cite the exact `rule_quote` authorizing that action now. If asked to repeat the same question, repeat it in prose and keep its key.

On the first attempt send both the feedback and the action in the same response. Attach it to `interact.feedback` for an input or pause and `finish.feedback` at the end. Reads and memory calls use `review`. A silent lookup may precede feedback. Keep the chosen branch through subsequent calls.

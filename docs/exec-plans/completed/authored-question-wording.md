---
title: Ask the question inside a MarkdownFlow control
status: completed
owner_surface: learner
last_reviewed: 2026-12-19
---

# Ask the question inside a MarkdownFlow control

## Purpose / Big Picture

Learners should hear or read the author's question before the answer control,
even when the author wrote a short label. Authors define a question only at the
start of an interaction. Later instructions describe the learner's answer and
how to use it in plain language.

## Progress

- [x] 2026-12-19 06:54 UTC: Located conflicting system, syntax and retry guidance.
- [x] 2026-12-19 07:01 UTC: Aligned prompts, examples and validation wording.
- [x] 2026-12-19 07:03 UTC: Verified model instructions and offline behavior.
- [x] 2026-12-19 07:18 UTC: Updated both demo courses and checked the parsed controls.
- [x] 2026-12-19 08:08 UTC: Reproduced the extra memory reads, priority and closing-line expansion.
- [x] 2026-12-19 08:10 UTC: Removed prose lookups from teaching and Ask prompts.
- [x] 2026-12-19 08:12 UTC: Replaced demo prose and the authoring exercise with natural instructions.

## Surprises & Discoveries

The syntax prompt explicitly told the model to hide some questions. A test
required that exception, although the product contract treats short labels
as questions.

Review found that 20 Chinese demo questions and all five English demo
questions used internal identifiers. Four more Chinese questions were short
labels. Asking them verbatim would expose implementation details to learners.

Native lessons already sent the original script to the model. The syntax
instructions still directed the model to resolve prose markers. Those markers
also influenced which answers the model received and how it checked a
repeated closing line. Ask had a separate formatting path for text.

## Decision Log

Keep the authoring inventory, automatic definition creation, answer storage,
session snapshots, translations and structured correction unchanged. Use
full questions in both built-in demos. Replace all prose markers with explicit
instructions, including in the Chinese course prompt and copyable examples.

A prose marker cannot request additional memory rows, promote a value in the
memory budget or interpolate an answer. Preserve authorized memory, bounded
recall and host-owned single-brace fields. Keep legacy template helpers and
Profile option values compatible.
The Profile host localizes the built-in nickname question separately. A
course question gets no exception based on how its text looks.

## Outcomes & Retrospective

The old instructions failed the short-label and question-only regressions.
Tests cover the authored question, natural-language use of an earlier answer,
literal examples, Ask prompts and separate memory.
All 28 Chinese and nine English demo controls retained their types, options,
submitted values and input hints. Of the 29 questions, the exercise about
answer syntax now asks how to adapt practice to a learner's experience.
All 86 occurrences of double braces in demo prose were removed.

When the built-in demos are next imported and published, answers saved under
the former question text stay under that text. The new questions do not
automatically reuse those answers. This change does not migrate any data.

## Context and Orientation

The [memory contract](../../product-specs/learner-memory-admission.md) defines
how authored questions identify answers. The system prompt, optional syntax
prompt and tool descriptions all reach the model.

## Plan of Work

Check the old instructions against the contract. Update the prompt resources,
tool guidance, author-facing examples and errors. Update reviewed prompt hashes.

## Concrete Steps

From `src/api`, run `python -m pytest tests/markdownflow/ -q` and the affected
Profile and demo tests. Run translation and repository harness checks.

## Validation and Acceptance

Check the instructions supplied to the model, visible question order, answer
identity after reload, translated display and behavior after navigation.
Offline scripted output verifies the contract. Live model behavior can vary.

## Idempotence and Recovery

Revert the prompt changes, reading behavior and matching tests together.
No data operation is required.

## Interfaces and Dependencies

Keep the current MarkdownFlow SDK, interaction schema and storage interfaces.

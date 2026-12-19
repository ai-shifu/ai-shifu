---
title: Ask the question inside a MarkdownFlow control
status: completed
owner_surface: learner
last_reviewed: 2026-12-19
---

# Ask the question inside a MarkdownFlow control

## Purpose / Big Picture

Learners should hear or read the author's question before the answer control,
even when the author wrote a short label. A later reference reads the answer.

## Progress

- [x] 2026-12-19 06:54 UTC: Located conflicting system, syntax and retry guidance.
- [x] 2026-12-19 07:01 UTC: Aligned prompts, examples and validation wording.
- [x] 2026-12-19 07:03 UTC: Verified model instructions and offline behavior.

## Surprises & Discoveries

The syntax prompt explicitly told the model to hide some questions. A test
required that exception, although the product contract treats short labels
as questions.

## Decision Log

Keep this change to prompts, copy and tests as requested. Preserve parsing,
definition creation, saved answers, legacy wire fields, translation and
structured correction. Keep existing demo answer identities.
The Profile host localizes the built-in nickname question separately. A
course question gets no exception based on how its text looks.

## Outcomes & Retrospective

The old instructions failed the short-label regression. The updated engine
suite passed 3,548 tests with one inapplicable rendering case skipped. All
2,313 course, Profile and authoring tests in the selected host suite passed.
The 28 live controls in the Chinese demo kept their original wording and
answer keys. Existing short labels can be read aloud as authored.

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

Revert the wording and matching tests together. No data operation is required.

## Interfaces and Dependencies

Keep the current MarkdownFlow SDK, interaction schema and storage interfaces.

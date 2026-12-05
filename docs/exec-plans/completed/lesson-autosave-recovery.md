# Lesson Autosave Recovery

## Purpose / Big Picture

A teacher can recover a failed lesson edit after switching lessons. Course
Preview and Publish must disclose the lessons whose unsaved changes would
be omitted and obtain confirmation for the attempted action.

## Progress

- [x] 2026-12-05 17:04 CST: Read issue #3382, its originating review, and the
  current editor and API behavior on main.
- [x] 2026-12-05 17:17 CST: Implemented and verified recovery, course action
  confirmation, and analytics.

## Surprises & Discoveries

The existing draft write accepts newer same-account revisions. Recovery
needs the strict revision check already used by course-authoring tools.

## Decision Log

- Scope retained drafts to the mounted editor. Retain the latest local lesson
  snapshot and its original saved body after a failed write.
- A retry of a transport failure compares the saved body with the original
  base, then writes against the checked revision. A conflict leaves edits
  available to copy and requires a confirmed choice to load the saved draft.
- Consent applies only to the unresolved lessons shown for one course action.
  A newly unresolved lesson requires a new choice.

## Outcomes & Retrospective

The editor preserves the newest local text across lesson switches and blocks
older queued snapshots after recovery. The confirmation applies to one course
action. Focused Web and backend suites verified rejected writes, retries,
revision conflicts including same-account changes, explicit discard, and
both course action entry points. Type checking, lint, and the repository
pre-commit checks passed.

## Context and Orientation

The Shifu provider owns serialized lesson writes. ShifuEdit owns the local
editor and remote synchronization. Header and Preview use course-wide saved
drafts. The existing lesson MarkdownFlow save route owns revision enforcement.

## Plan of Work

Preserve failed snapshots in the provider, expose recovery in the editor,
share the confirmation flow for the two course actions, and extend the
analytics contract in the frontend product analytics reference.

## Concrete Steps

Run focused Jest suites for the provider, editor, header, and preview. Run
the authoring route tests and the existing same-account revision integration
test. Run Web type checks, lint, and the repository harness.

## Validation and Acceptance

A failed outgoing write stays visible through reselection. A retry cannot
overwrite newer saved content, including changes in another tab of the same
account. Neither course action proceeds while unresolved edits would be
omitted unless its confirmation is accepted.

## Idempotence and Recovery

A retry can recognize content saved before a network response was lost.
Rejecting a course action keeps the same drafts available for later recovery.
Failed reads during recovery retain the local draft.

## Interfaces and Dependencies

Use the existing draft metadata endpoint and the shared lesson save handler.
Send recovery writes to a dedicated route that requires a strict revision
check. An older backend cannot silently accept a recovery write without that
check. Reuse shared dialogs and Umami tracking. There is no storage migration.

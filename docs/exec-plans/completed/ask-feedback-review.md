---
title: Resolve Ask feedback review findings
status: completed
owner_surface: shared
last_reviewed: 2026-12-23
canonical: false
---

# Resolve Ask feedback review findings

## Purpose / Big Picture

Preserve learner drafts on Ask failure and reject oversized product feedback
before it reaches storage. Keep the feedback composer usable during submission.

## Progress

- [x] 2026-12-23 03:10 UTC: Verified the open review findings against PR #3563.
- [x] 2026-12-23 03:21 UTC: Implemented and verified the composer and service fixes.

## Surprises & Discoveries

The command matches the raw draft. Ask transport may trim its payload, so the
transport string cannot stand in for the learner's editable draft.

## Decision Log

Keep each failed question and its attachments together. A retry can use the
ordinary Ask transport while leaving a newer composer draft intact.

## Outcomes & Retrospective

The service rejects oversized feedback before persistence and the composer
validates before sending. Failed questions retain their text and attachments
and can be retried alongside a newer draft. The pending control keeps the
textarea editable, and the existing mirror follows the native caret scroll.
All 4,311 frontend tests and four feedback-service tests passed. Chromium
verified the pending and scroll states at desktop and mobile widths.

## Context and Orientation

`AskBlock.tsx` owns the composer and Ask stream. The feedback service under
`src/api/flaskr/service/feedback/` owns product-feedback persistence.

## Plan of Work

Capture the exact question draft when sending. Preserve it for explicit retry
if the learner edited the composer in the meantime. Share the storage limit
across the web feedback inputs and enforce it in the persistence service.

## Concrete Steps

Update composer and service tests to cover rollback, duplicate sends, and the
storage boundary. Run the targeted suites before the frontend CI suite.

## Validation and Acceptance

Verify that a leading-space Ask retries through Ask, concurrent text and images
remain paired with their original drafts, and 301-character feedback is
rejected before transport or persistence. Check the pending and scroll states
in the native textarea.

## Idempotence and Recovery

The existing stream and feedback guards prevent duplicate requests. Keep
failed questions available until a successful retry. The storage schema stays
unchanged.

## Interfaces and Dependencies

Use the existing Ask and product-feedback endpoints and the shared analytics
transport. See the [frontend analytics contract](../../references/frontend-product-analytics.md).

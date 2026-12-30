# Answer simultaneous lesson questions in any order

## Purpose / Big Picture

A learner can answer any open question in the current turn without losing
drafts in its siblings. Reloading preserves the original association, even
when two questions have identical wording.

## Progress

- [x] 2026-12-30 07:08 UTC. Reproduced wrong answer ownership in the lesson API.
- [x] 2026-12-30 07:10 UTC. Reproduced the rewind dialog on first submission in a browser.
- [x] 2026-12-30 07:17 UTC. Verified out-of-order submission, partial reload and completion on desktop and phone layouts.
- [x] 2026-12-30 07:22 UTC. Verified failure recovery, re-answering, stale targets and reused IDs in consecutive turns.

## Surprises & Discoveries

The engine already identifies pending interactions individually. The host
can lose that distinction when matching by display text or list position.
The browser also treats an earlier question in the same turn as a rewind.

## Decision Log

- Keep normal submission and intentional rewind separate. Include an
  optional answer element ID only when answering a pending sibling.
- Preserve existing submission and rewind analytics. The first answer to
  a pending sibling is an ordinary lesson run.

## Outcomes & Retrospective

The Flask tests now associate each accepted value with its original control
after a reload. The browser tests cover simultaneous drafts, first answers
and intentional rewinds independently of speech input. Model call IDs can
repeat in later turns, so validation also checks the session and turn.

## Context and Orientation

The Web lesson conversation owns submission, the learn host maps stored
elements to engine interactions, and the history reader restores bindings.
The generated block groups siblings. An element identifies one question.

## Plan of Work

Pass the target through the existing run request, validate the pending
interaction in the active lesson, and retain sibling identities across
history reads. Keep each unresolved editor mounted across submissions.
If an intentional edit reissues controls, reconcile those controls with one
history read. A failed read keeps the original group and reports the error.

## Concrete Steps

- In `src/api`, run `python -m pytest tests/service/learn/test_sibling_answers.py tests/service/learn/test_repeated_classroom_questions.py -q`.
- In `src/web`, run `npm test -- --runInBand 'chat-interaction-rewind|use-lesson-conversation|ListenModeSlideRenderer'`.
- With `AI_SHIFU_BASE_URL` pointing at the local Web app, run `npm run test:e2e -- e2e/lesson-sibling-answers.spec.ts`.

## Validation and Acceptance

Submit identical questions out of order, verify the saved target after a
reload, and reject an unknown or stale target. Check first submissions on
desktop and mobile, sibling drafts and explicit re-answer confirmation.

## Idempotence and Recovery

A failed submission must permit retry. Never silently redirect an invalid
target. Deploy the API before the Web client. Older clients can omit the
optional field.

## Interfaces and Dependencies

The lesson run request accepts an optional `answer_element_bid`. Existing
reload fields continue to identify intentional rewinds. No engine release,
speech service or database migration is required.

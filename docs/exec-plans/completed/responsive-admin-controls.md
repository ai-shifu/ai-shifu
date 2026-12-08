# Keep billing and operations controls readable

## Purpose / Big Picture

Resolve GitHub issue #3467 by keeping existing labels, actions, and the Course
Settings drawer readable within the reported phone, tablet, and laptop layouts.

## Progress

- [x] 2026-12-02 21:03 HKT. Created an isolated branch from fetched origin/main.
- [x] 2026-12-02 21:11 HKT. Reproduced clipped tabs, actions, and filters in Chromium with sample operator responses.
- [x] 2026-12-02 21:14 HKT. Adjusted control spacing and contained the course toolbar overflow.
- [x] 2026-12-02 21:15 HKT. Passed 21 targeted Chrome checks and captured the full viewports.

## Surprises & Discoveries

The baseline drawer image may show an in-flight transition. The regression test
must wait for the normal opening animation before measuring it. The settled
drawer already fit, while the editor toolbar behind it made the 390 px document
513 px wide. The toolbar now scrolls within its own width.

## Decision Log

Use rendered controls as the test interface. Replace network responses at the
browser boundary so layout checks use real routing, locale strings, and CSS.

## Outcomes & Retrospective

The targeted Chrome suite passed at all four requested viewport widths.
Keyboard focus reveals the entire focused tab. The drawer, close control, and
form contents stay inside the phone viewport after the opening animation,
and the plan comparison still scrolls within its own container.

The focused admin, billing, course settings, and editor Jest suites passed
588 tests. TypeScript and the architecture boundary check passed.

## Context and Orientation

The affected routes are in src/web/src/app/admin. Course Settings lives in
src/web/src/components/shifu-setting. The baseline is documented in issue #3462.
Issue #3467 lists the exact controls and widths.

## Plan of Work

Work through tabs and actions, filter fields, then the Course Settings drawer.
Run each browser assertion before implementing its fix. Reuse shared layouts
where they already own the relevant widths and spacing.

## Concrete Steps

Run the Playwright responsive admin spec against an isolated local Next.js
server. Run adjacent Jest suites for affected routes and save full-viewport
Chromium screenshots.

## Validation and Acceptance

Use English and Simplified Chinese at the widths in #3467. Check keyboard
access to the last tabs, visible focus, full placeholder widths and closed
select values, and no horizontal document overflow when the drawer is settled.
Check that the billing plan comparison still has its own horizontal scroll area.

## Idempotence and Recovery

The browser tests use isolated contexts and fixture responses. Re-run the
failing route independently after each layout change.

## Interfaces and Dependencies

Render the existing Next.js pages, shared Tabs and AdminFilter components, and
the Sheet. The HTTP response contracts, translations, and existing actions
continue through their current interfaces.

# Consistent course editor panels

## Purpose / Big Picture

Keep the catalog and simulation controls in one place. As space runs out,
put away the catalog before hiding a running simulation. Keep editing and
simulating possible at every width.

## Progress

- [x] 2026-12-12 22:30 UTC: Inspected layout, session, focus and reporting contracts.
- [x] 2026-12-12 22:33 UTC: Shared the toolbar and separated requested and visible panels.
- [x] 2026-12-12 22:40 UTC: Verified resizing, focus, media, drafts and telemetry.

## Surprises & Discoveries

The simulation used a fixed viewport offset. A hidden simulation needs to
retain its width so embedded slides keep their scroll position on reopen.

## Decision Log

Reserve 900 px to share between prompt and simulation before docking the
default 256 px catalog alongside them. Without simulation the catalog can
stay docked above 900 px. Separate user choices from available space.

## Outcomes & Retrospective

All 212 focused editor and simulation tests and three compact panel browser
checks passed. Chromium with local fixtures showed the same controls across
both boundaries and restored a dragged 340 px catalog. At 1024 px the
simulation retained its 512 px width through a close and reopen. Checked
reduced motion and toolbar overflow in eight locales down to 320 px.
The existing eight type-check diagnostics also reproduced on the parent
revision. No physical tablet was available for these browser checks.

## Context and Orientation

The ShifuEdit component owns the prompt and Debug session. Its side
panels host OutlineTree and DebugPanel. The panel reporting contract is in
[Web Umami contracts](../../product-specs/web-umami-contract-remediation.md).

## Plan of Work

Share the panel toolbar across viewport sizes, preserve the mounted content,
and animate the panel edges and available editing space together.

## Concrete Steps

Update the components under `src/web/src/components/shifu-edit`, size the
simulation to its container and run the focused editor and lesson-debug tests
from `src/web`. Check a simulated course in a local browser.

## Validation and Acceptance

Cross both breakpoints in either direction while editing and simulating.
Check manual folds, saved widths, focus, reduced motion, and the absence of
duplicate tracking or extra Debug runs. Verify phone overlays at 320 px.

## Idempotence and Recovery

Resize and reopen repeatedly. No stored widths or lesson data are migrated.
Revert the component and contract changes together if rollback is needed.

## Interfaces and Dependencies

Use the existing React, react-rnd, translation and tracking interfaces.
No backend changes or new dependencies.

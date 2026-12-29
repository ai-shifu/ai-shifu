---
title: Load Lucide icons on demand in lesson diagrams
status: active
owner_surface: learner
last_reviewed: 2026-12-29
---

# Load Lucide icons on demand in lesson diagrams

## Purpose / Big Picture

Let the model pick a suitable icon for any lesson without making every
learner download the entire Lucide library on the first HTML screen.

## Progress

- [x] 2026-12-29 10:59 UTC: Verified the 40-icon limit in markdown-flow-ui 0.3.16 and updated the local sandbox prompt and tests.
- [x] 2026-12-29 11:04 UTC: Verified the component build in Chromium and opened [renderer PR #335](https://github.com/ai-shifu/markdown-flow-ui/pull/335).
- [x] 2026-12-29 11:16 UTC: Verified the lazy import in a local Next.js production build. The catalog was absent from initial page manifests.
- [x] 2026-12-29 13:26 UTC: Verified the [development build](https://github.com/ai-shifu/markdown-flow-ui/actions/runs/52508333505) on npm and npmmirror. Both tarballs matched the published checksum.
- [x] 2026-12-29 13:28 UTC: [Pinned 0.3.17-dev.2](https://github.com/ai-shifu/ai-shifu/actions/runs/52530447598) and verified the installed package with all 12 renderer tests and Chromium.
- [ ] 2026-12-29 13:28 UTC: Replace the development pin with the published stable release and repeat acceptance before merging #3574.

## Surprises & Discoveries

The installed 0.3.16 renderer left the rain icon empty in the regression test.
Lesson scripts can read icons at startup, so they need a bounded wait for
both icons and effects. Lessons that create annotations from inline
handlers also need the existing cleanup on each HTML replacement.

## Decision Log

Keep Lucide in a separate local module. Load it on the first empty
`i[data-lucide]` and share the import across screens. Keep author-supplied
SVG, symbols and emoji available. Only the sandbox prompt advertises Lucide.

## Outcomes & Retrospective

The new prompt assertion failed against the previous guidance. The revised
engine passed 3,554 tests with one skip. The browser requested the icon
catalog once for two screens and never for text or inline SVG alone.
The local Next.js production build emitted a separate catalog chunk
of about 124 KiB compressed with gzip.

## Context and Orientation

The [component change](https://github.com/ai-shifu/markdown-flow-ui/pull/335)
owns the sandbox renderer. [AI-Shifu PR #3574](https://github.com/ai-shifu/ai-shifu/pull/3574)
owns `src/api/markdownflow/engine/prompts/html_display.md` and the web dependency.

## Plan of Work

Test the component build, then use its exact npm version in AI-Shifu.
Follow the [component release rules](../../../AGENTS.md#markdownflow-component-library).
The `0.3.17-dev.2` build is for branch testing only. The release-pin
check must stay in place until a stable version is available.

## Concrete Steps

1. Run the library unit and package tests. Use its Publish workflow on the
   feature branch and verify the development version on npm.
2. Run Bump markdown-flow-ui on the branch for #3574. In `src/web`, run
   `npm ci` and `npm test -- --runInBand src/__tests__/markdown-flow-renderer.test.tsx`.
3. In `src/api`, run `python -m pytest tests/markdownflow/ -q`. Repeat the
   web checks after pinning the stable release.

## Validation and Acceptance

Check reading and presentation views. A screen with only text or inline SVG
makes no Lucide request. Two screens using `<i data-lucide="cloud-rain"></i> Rain`
share one download and each show an icon next to the label. Existing icons,
including `brain`, still work. Unknown names or a failed import leave labels
readable and lesson controls usable.

## Idempotence and Recovery

Repeated updates must not duplicate icons or change a replaced screen.
Roll back the prompt and package pin together if needed. Preserve saved HTML.

## Interfaces and Dependencies

The renderer fills empty tags with decorative SVG and preserves nonempty
elements and authored graphics. No lesson session or event schema changes.

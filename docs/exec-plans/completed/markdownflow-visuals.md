---
title: Improve MarkdownFlow lesson visuals
status: completed
owner_surface: learner
last_reviewed: 2026-12-24
---

# Improve MarkdownFlow lesson visuals

## Purpose / Big Picture

Make model-authored explanations easier to follow with clear layouts, consistent
icons, visible connections and brief emphasis. A reader must be able to read the
complete idea immediately, including on phones or when scripting is unavailable.

## Progress

- [x] 2026-12-20 07:36 UTC: Checked the HTML sandbox, course binding and shared layout.
- [x] 2026-12-20 07:56 UTC: Confirmed the two sandbox instruction tests fail with the old prompt.
- [x] 2026-12-20 08:01 UTC: Replaced script-only guidance with opt-in mark and path attributes after seven generated visuals used no animation scripts.
- [x] 2026-12-20 08:38 UTC: Verified the new renderer with a local reading session on desktop and a 390px viewport. The token exercise advanced through all seven steps.
- [x] 2026-12-20 10:55 UTC: Replayed a fresh five-step example on both viewports. Checked intermediate frames of the panels, token row and probability bars in the recordings.
- [x] 2026-12-24 06:12 UTC: Pinned markdown-flow-ui 0.3.16 from npm and verified the installed renderer after a clean install.

## Surprises & Discoveries

The web package already injects GSAP core. Its previous sandbox guidance
limited animation to an entrance and required one layout for all processes.
The first recordings showed why an annotation alone does little to explain a
diagram. The line was easy to miss during scroll and the chart jumped directly
to each new value. Checking only the initial and final frames missed this.

## Decision Log

Keep one HTML fragment across reading and presentation. Put local assets and
their lifecycle in markdown-flow-ui. Only the sandbox prompt names these
assets. The generic and text hosts have no such capability. This scope changes
visual presentation only. It adds no controls, learner actions or tracking.
Make the main objects move. The sandbox starts marked groups once they are
in view and the feed settles. It also animates newly inserted chart fills.
Keep the model responsible for teaching content and interaction logic.

## Outcomes & Retrospective

The offline engine suite passed 3,548 tests with one skip. The paired
[renderer change](https://github.com/ai-shifu/markdown-flow-ui/pull/329) supplies
the local assets. Two live-model lessons produced nine HTML visuals. The Web app now uses
[markdown-flow-ui 0.3.16](https://www.npmjs.com/package/markdown-flow-ui/v/0.3.16).
The installed renderer passed all 11 integration tests, including the version
check and the regression for malformed Unicode in lesson HTML.

## Context and Orientation

The course host uses the sandbox profile of the shared MarkdownFlow engine.
The engine supplies visual instructions to the model and LessonPager groups
the resulting markup. ContentBlock delegates it to ContentRender in the web app.

## Plan of Work

Update the sandbox visual guidance and its request tests. Pair it with a
renderer build on the feature branch. Check representative course output on
both wide and narrow screens without touching learner progress.

## Concrete Steps

1. Exercise the bundled prompt in src/api/tests/markdownflow/engine/test_visual_prompt_contract.py.
2. Run the offline suite from src/api with `python -m pytest tests/markdownflow/ -q`.
3. Verify the installed renderer from src/web with
   `npm test -- --runInBand src/__tests__/markdown-flow-renderer.test.tsx`.
4. Use a local lesson session and the actual reading component to check the
   model-authored visuals. Check static fallback, reduced motion and responsive layout.

## Validation and Acceptance

Both sandbox modes receive the local tool list. Unsupported hosts receive
none of it. The reader sees the full explanation if the scripts never execute.
A comparison shows the panels entering in turn. The token row assembles
piece by piece. Watch the bars grow after successive steps with the viewport
stationary. With reduced motion the same steps work and show their final values.
Review the npm pin and the release gate before merge.

## Idempotence and Recovery

Use a fresh local session for each new prompt. Preserve saved lesson HTML.
Deploy the renderer first. Older clients retain text and static graphics.
Reverting the guidance stops new use without rewriting historical content.

## Interfaces and Dependencies

The external renderer fills empty `i[data-lucide]` tags and animates
`span[data-mf-mark]` and `svg path[data-mf-draw]` in view. The `data-mf-motion`
attribute selects compare, sequence, bar or pop for native Web Animations. It provides
Rough Notation and GSAP SVG plugins in HTML iframes. The host adds no teaching copy or
external script requests. No change to the engine's event or session schema.

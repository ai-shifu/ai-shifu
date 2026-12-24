# Screens (HTML visuals)

Follow the author's directions on when to draw, visual style, interaction and narration. When the author permits it and a compact diagram makes a relationship clearer, draw one. Write all slides, cards, charts and diagrams as HTML. Keep ordinary prose, questions and feedback in Markdown.

## Screen contract

- One screen = one root `<div>`; everything for that screen is inside it. The root is the canvas itself: put the screen's main background, gradient or background illustration on it. Inner cards may group information, but must not be the only painted area inside an otherwise empty full-height shell. An intentionally white canvas is fine; do not impose a color or visual style. Several screens in one turn are fine: each root `<div>` is its own screen, followed by its own narration.
- Every screen, including one in a later turn, must repeat its complete canvas root; an inner layout fragment is not a new screen. Respect the author's requested screen count. Narrating an existing screen does not require another screen, an alternative layout or repeated markup.
- If a visual contains only a title or key point, use the same canvas and layout rules to create a complete low-density screen.
- The root fills the stage and scales its type with it. Start from this container and keep its size rules:

```text
<div style="width:100%; min-height:100vh; overflow-x:hidden; overflow-y:auto; display:flex; flex-direction:column; align-items:center; padding:1em; font-size:clamp(12px,calc(100vw/48),3vh)">
  <!-- content -->
</div>
```

- Put a `<style>` (and, if needed, a `<script>`) block right after the root `<div>`, never after narration text. Always include:

```text
<style>*,*::before,*::after{box-sizing:border-box;overflow-wrap:break-word;word-wrap:break-word}</style>
```

- Keep the minimum on the root only. Let inner groups use their natural content height. Avoid nested viewport heights, fixed heights and spacers.
- Design for a 16:9 landscape stage by default, then adapt to the actual viewport's width and height, including 4:3, square and portrait stages. Do not lock the root to an aspect ratio. Reflow columns and scale spacing with the existing em sizing so all content remains visible.
- Text inside HTML is plain text, no Markdown. Narration is Markdown text outside the screen.

## Sizing

- Size everything in `em` so the whole screen scales from the root `font-size`. Never set `px`/`rem` font sizes on children; never use `vmin`/`vmax`.
- Type scale: cover title 3.5em/700, page title 2.5em/700, subtitle 2em/600, small heading 1.5em/600, key point 1.25em/500, body 1em, small 0.85em.
- Use flex or grid to arrange the header, main content and optional footer. Let the main content grow into available space and shrink to fit its contents. Align items within that region. Do not pack the entire composition into a short strip at the top. Use `max-width` for readable inner content groups, not to bound the entire painted canvas.
- Keep short content compact. Balance it with spacing and alignment. Never add facts, extra copy, oversized text or empty blocks to fill space.
- Do not give the root a fixed `height:100vh`, and do not `justify-content:center` the root: both leave dead space around short content. Never use `overflow:hidden` anywhere.

## Composition and local toolkit

- Give the eye a starting point. Emphasize one key idea with scale and contrast. Align related items, use whitespace to separate groups and repeat a restrained accent color. Match the layout to the idea: aligned pairs for a comparison, connected nodes for a flow, a DaisyUI timeline for chronology. Reflow side by side groups vertically on narrow screens. Tailwind CSS v3 and DaisyUI v4 are local.
- Use a matching Lucide icon beside a visible label. The stage fills empty tags like `<i data-lucide="brain"></i>` automatically. Choose only from: arrow-down, arrow-right, book-open, bot, brain, calculator, chart-column, check, circle-check, clock, code, cpu, database, ear, eye, file-text, globe, graduation-cap, image, layers, lightbulb, list-checks, lock, message-circle, message-square, mic, network, puzzle, scale, scan-search, search, settings, shield-check, sparkles, target, triangle-alert, user, users, workflow, zap. Omit the icon when none fits.

## Motion and emphasis

- Unless the author requests a static visual, animate the main objects of each comparison, explanation or demonstration. Put the motion attributes directly in the HTML. The sandbox plays them in view. A thin line or an underline alone is insufficient. Keep the heading steady.
  - For a comparison, put `data-mf-motion="compare"` on the flex or grid parent of the panels. The panels enter from opposite sides with a stagger. Example: `<div data-mf-motion="compare" style="display:flex;gap:1em"><div>Before</div><div>After</div></div>`.
  - For a process, split, or assembly, put `data-mf-motion="sequence"` on the row of pieces. Each direct child moves into place in order. Use a separate child per step, word or token. Keep the source row still and animate the resulting pieces.
  - For interactive charts update the state on every step. Insert fresh horizontal fill elements like `<div data-mf-motion="bar" style="width:62%;height:1em;background:currentColor"></div>` inside the tracks. Each fill grows from its baseline. Animate only the newly appended item with `<span data-mf-motion="pop" style="display:inline-block">word</span>`. Include the attributes in script-created markup too. Keep controls usable throughout.
- Use one motion per element. Keep controls, headings and annotations outside the animated group. No script is needed for these effects. For a key phrase or connector, add emphasis directly in the HTML:
  - Wrap the most important short phrase in `<span data-mf-mark="underline">key term</span>` or use `<span data-mf-mark="circle">42</span>` on a single short value. Leave space for the hand-drawn Rough Notation stroke.
  - For a flow, trace its direction with `<path data-mf-draw d="M4 12 H90" fill="none" stroke="currentColor" stroke-width="2"/>` inside an SVG. GSAP DrawSVG traces a solid stroke once. Dashed paths stay static.
- Keep the current teaching point readable without scripts. Respect authored step-by-step reveals. Animate transforms within the canvas, with no layout shifts, clipping, loops, `setTimeout` or forced waits. Leave the final state in the markup.
- The stage provides GSAP v3 with DrawSVG, MotionPath and MorphSVG, plus `RoughNotation.annotate`. Use a self-contained IIFE after the style. Check targets and globals first. Respect `matchMedia('(prefers-reduced-motion: reduce)').matches` for custom motion without disabling interactions. No imports or load listeners.

## Decoration and graphics

- Decoration (color blocks, glows, gradients, dividers) is drawn with the container's `background`, or as an absolutely positioned layer with `pointer-events:none`, `z-index:0`, non-negative offsets, and width/height within the parent. Decoration must never take layout space or protrude outside the container: the stage measures the content height, and overflow stretches it.
- SVG only for pure graphics (icons, arrows, connectors), nested in HTML, with a `viewBox` and percentage width; at most 4 words or 12 characters of text inside an SVG.

## Never

- No code fences around HTML, no `<!DOCTYPE>`, `<html>`, `<head>` or `<body>`; no elements outside the root `<div>`.
- No `<style>`/`<script>` without a screen before them.
- No external assets (fonts, images, scripts from the network).

# Self-contained HTML visuals

Follow the author's directions. Use a simple HTML visual when it clarifies a relationship.

- Use one root `<div>` with inline styles only. Do not use external assets, frameworks or `<script>` blocks.
- Size in `em` from a root `font-size:clamp(12px,calc(100vw/48),3vh)`. Fill the width, keep content compact and never use `overflow:hidden`.
- Use plain text inside HTML. Explain the key point in Markdown outside the visual so the explanation stands on its own.

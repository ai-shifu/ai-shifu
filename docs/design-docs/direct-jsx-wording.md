---
title: Check direct JSX wording in frontend CI
status: implemented
owner_surface: frontend
last_reviewed: 2026-12-08
canonical: true
---

# Run a standalone TypeScript checker for direct JSX wording

AI Shifu owns a standalone TypeScript checker. Developers and frontend CI invoke the same command. ESLint runs separately. The checker owns file selection, source locations, and the exit status so future cross-file checks can report where wording originates as well as where the UI uses it.

Developers run the command on demand locally. Frontend CI is the sole automatic gate for v1. Each run reports every match with its file, line, column, wording location (JSX text or `aria-label`), and the fixed text that triggered it. For a template match, point to the fixed wording so the developer can choose the appropriate translation key.

The first version checks [direct JSX wording](../../GLOSSARY.md) because following helpers, assignments, and spread props made the previous checker difficult to maintain. A direct child or explicit `aria-label` qualifies when its literal value contains a Unicode letter. This includes screen-reader text and a literal `X` used as a close control.

For a template written directly in either position, apply the same letter check to its fixed text. For example, `` `Save ${count}` `` contains the fixed word `Save`, while `` `${ariaLabel} (${count})` `` contributes only a space and parentheses. V1 leaves the expressions inside `${…}` untraced.

Apply the letter check to the value JSX supplies. In JSX text and quoted JSX attributes, `&times;` and `×` both pass. The numeric reference `&#x4FDD;` is flagged just like the literal character U+4FDD because it represents a Unicode letter. Strings inside braces follow JavaScript string semantics.

Skip every native JSX `<code>` element in full, including its own attributes and all descendants. Skip the contents of native `<style>` and `<script>` elements because the browser interprets them as CSS or JavaScript. Their own explicit `aria-label` attributes follow the ordinary attribute rule.

After existing matches have been addressed, each relevant frontend CI run scans all product `.tsx` and `.jsx` files under `src/web/src` and fails on any match. The scan excludes `__tests__` directories and files ending in `.test`, `.spec`, or `.test-support` before the extension. Starting with zero matches keeps the check independent of Git history and removes the need to maintain a baseline of accepted findings.

If an eligible file cannot be read or parsed, report its path and the reason, continue checking the remaining files, and exit with a failure. A successful run means the scan completed and found zero in-scope matches.

V1 has no per-occurrence exceptions, including ignore comments and exception-file entries. Developers fix genuine findings in the UI. When the checker reports a false positive, use that case to correct the rule and cover it with a regression test.

The existing React literal warning can report the same line as the new check. A single source edit resolves both findings, so duplicate reporting is acceptable. The existing warning retains its current severity.

Use the TypeScript parser to find JSX children and explicit `aria-label` attributes. Keep the code that locates these values separate from the code that examines them. V1 examines literal values directly. A later version can extend that step to resolve a call while reusing the JSX traversal, file selection, reporting, CI command, and direct-literal regression cases.

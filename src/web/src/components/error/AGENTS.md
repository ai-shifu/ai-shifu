# Error fallback components

This directory owns `AppErrorFallback.tsx`, shared by App Router route and
root-layout error entries. Inherit all other frontend/component rules.

## Crash screen localization

Keep crash labels in `common.errors.appError` and use
`common.errors.unknownClientError` for errors without a message. Bundle these
entries so route-level and root-layout errors can use the interface language
during startup and translation API failures.

Do not import the store barrel or require runtime providers to show a crash.
Use the [error-boundary skill](../../../skills/app-error-boundary-display/SKILL.md)
for displayed diagnostics and sensitive-data exclusions.

## Tests

Run `cd src/web && npm test -- --runInBand --runTestsByPath src/components/error/AppErrorFallback.test.tsx`.

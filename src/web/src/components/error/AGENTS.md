# Error fallback components

This directory owns `AppErrorFallback.tsx`, shared by App Router route and
root-layout error entries. Inherit all other frontend/component rules.

## Crash screen localization

Keep crash wording in the shared `common.errors.appError` catalog. The crash
screen bundles those catalog entries and uses the same interface language when
remote translation resources are unavailable. Keep the bundle small so the
route-level and root-layout fallbacks remain usable during startup and API
failures.

Do not import the store barrel or require runtime providers to show a crash.
Use the [error-boundary skill](../../../skills/app-error-boundary-display/SKILL.md)
for displayed diagnostics and sensitive-data exclusions.

## Tests

Run `cd src/web && npm test -- --runInBand --runTestsByPath src/components/error/AppErrorFallback.test.tsx`.

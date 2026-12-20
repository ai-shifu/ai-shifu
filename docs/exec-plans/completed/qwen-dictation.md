# Qwen dictation for mainland China

## Purpose / Big Picture

Let an operator enable dictation for both questions and lesson answers through
Alibaba Cloud in Beijing. Preserve the [learner experience](../../design-docs/learner-follow-up-dictation.md).

## Progress

- [x] 2026-12-20 08:19 UTC: Checked the existing upload and provider contracts.
- [x] 2026-12-20 08:23 UTC: Added the adapters and deployment settings.
- [x] 2026-12-20 08:25 UTC: Verified both input paths and runtime configuration.

## Surprises & Discoveries

The text API base uses an OpenAI-compatible path. The native speech endpoint
uses a workspace-specific hostname and accepts a WAV embedded in JSON.

## Decision Log

Share the deployment's provider key. Resolve a single adapter for each upload
so readiness and dispatch agree. Use provider defaults for language detection.

## Outcomes & Retrospective

Tests with synthetic audio verified both input paths, the limits, provider
failures and runtime configuration. The pinned API image passed 309 tests.
The two Nginx checks require Docker and passed separately on the host.
No paid requests were made. Recognition quality and network latency remain
unverified.

## Context and Orientation

The learning route authorizes the active lesson element. The dictation service
owns recording validation, quota and WAV creation. The browser only needs the
capability flag.

## Plan of Work

Isolate provider calls, exercise both through the same route, regenerate the
environment example and update both privacy notices.

## Concrete Steps

Run the focused tests in src/api with
`python -m pytest tests/service/learn/test_follow_up_dictation.py -q`.
Run the repository harness and architecture checks at the root.

## Validation and Acceptance

Use simulated providers and synthetic PCM. Check the full transcript, shared
limits, invalid configuration, sanitized failures and absence of fallback.

## Idempotence and Recovery

Disable dictation or restore the previous model to roll back. Do not replay
failed uploads. No data migration is needed.

## Interfaces and Dependencies

Keep the existing HTTP upload and transcript response. Reuse LiteLLM for
OpenAI and the existing HTTP client dependency for Qwen.

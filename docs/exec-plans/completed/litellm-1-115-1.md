---
title: Upgrade LiteLLM to 1.115.1 and verify minimum reasoning
---

## Purpose / Big Picture

Keep course generation and the model gateway on the same provider policy
while retiring overrides covered by the bundled SDK.

## Progress

- [x] 2026-12-25 17:41 CST: Compared SDK 1.112.0 and 1.115.1 using synthetic responses.
- [x] 2026-12-25 17:43 CST: Verified routed limits, tool calls, reasoning controls and usage.
- [x] 2026-12-25 17:46 CST: Passed the focused release suite and repository checks.
- [x] 2026-12-25 18:00 CST: Fixed Chat Latest and verified the OpenAI and Azure
  reasoning rules with the expanded suite and commit checks.
- [x] 2026-12-25 18:28 CST: Completed five short live streaming checks.

## Surprises & Discoveries

The first upgrade run failed the Gemini contract. The new catalog advertises
minimal effort without declaring support for none on Flash. Choosing minimal
sent a 2.5 Flash budget of 1 instead of 0 and exposed thoughts on 3.6 Flash.
Keep the adapter's none mapping for Gemini and Vertex Gemini chat models
with those partial flags. Hydrogen still sends low with hidden thoughts.

## Decision Log

- Drop GPT-5.2 Pro and GPT-5.4 Pro overrides, including their dated IDs.
  All three lower capability flags are false. The resolver selects medium.
- Prefer explicit effort levels over individual flags on OpenAI and Azure.
  Both SDK catalogs list only medium for Chat Latest. The old adapter omitted
  effort, but 1.115.1 advertised it and rejected the resulting none fallback.
  With medium selected, temperature 0.3 also failed. Both streaming and
  ordinary Responses requests now omit it. GPT-5 Pro declares high and keeps
  its high override as a fallback for incomplete metadata.
- Drop GPT-6.2 Sol's effort override. The first supported effort is low.
  Keep its temperature filter, Responses routing and store=false. Astra and
  6.1 Sol still resolve to none without their low overrides.
- Drop Gemini 2.5 Pro's override. It explicitly excludes none and declares
  minimal, preserving budget 128. Keep 3.7/3.8 Flash low because none hides
  thoughts even though the level stays low.
- Keep DashScope's enable_thinking=false. The SDK passes reasoning_effort
  through. The [provider](https://www.alibabacloud.com/help/en/model-studio/deepseek-api)
  lists low as a thinking level. GLM 5.3 variants and 5.4 still require the
  low exception. Keep SiliconFlow and Qianfan registration, absent from
  the SDK's JSON providers, and SiliconFlow's explicit thinking control.
- Keep Ark's response_format allowlist. Without it the SDK raises
  UnsupportedParamsError. Native disabled thinking still reaches Ark.
- Keep provider-scoped limits. The new DashScope DeepSeek entry matches
  1,000,000 input and 393,216 output, but get_max_tokens on the bare
  upstream ID still misses. Qwen4 Max advertises 991,808 input versus
  983,616 configured. Ark 261017 and DashScope GLM 5.4 lack matching
  entries. Hydrogen advertises 1,048,576 output versus 65,536 configured.
  No deployment settings changed.

## Outcomes & Retrospective

Compared the six removed entries with and without overrides for canonical
and uppercase IDs, four caller option sets and three catalog states
(bundled, registered limits and refresh). All 144 preparations matched.
The 1.112.0 baseline passed 596 tests. Moving the mocked Gemini 2.5 Pro
case into real adapter coverage brought the count to 595. Eight additional
effort-selection cases brought the final suite to 603 passing tests. Five sampled
request bodies matched across versions, including JSON-mode generation
on Ark, GLM, Qwen and DashScope DeepSeek. Each of those four streams
reported 3 input, 1 cached input, 2 output and 5 total tokens.

Separate live checks on Ark DeepSeek, DashScope GLM and Qwen, Gemini Hydrogen
and GPT-6.2 Sol each returned OK and stopped normally. Each call produced
one usage record matching the provider counts. The US DashScope DeepSeek
route has mock coverage only. The checks did not measure maximum generation
length or reconcile invoices.

Outside the six regional defaults, SDK probes
showed a change for Vertex Gemini 2.5 Pro (budget 0 to 128) and Gemini
Robotics preview (low to minimal). Vertex 3.6 Flash and 3.5 Flash Lite
rejected default sampling in both versions. Those paths need separate
validation before enabling them.

## Context and Orientation

Start at src/api/flaskr/api/llm/__init__.py. The gateway validates budgets
before dispatch. Internal generation clamps them. The adapter tests run
the SDK in subprocesses to isolate lightweight unit-test stubs.

## Plan of Work

Check the bundled model map and adapter source, compare requests before
removing overrides, then validate the shared wrapper and gateway together.

## Concrete Steps

From src/api in a clean Python 3.12 environment, install requirements-ci.txt.
Run routing first so the real SDK loads before test_llm installs its stub.

```sh
python -m pytest -q tests/test_llm_routing.py tests/test_llm.py \
  tests/test_llm_provider_boundaries.py tests/test_litellm*.py \
  tests/test_legacy_llm_compat.py tests/route/test_model_gateway*.py \
  tests/service/billing/test_usage_settlement.py tests/markdownflow/engine/test_usage.py
```

## Validation and Acceptance

Require one usage record for 3 input and 2 output tokens even when usage
arrives after stop in a separate SSE frame. Reject 393,217 at the gateway,
preserve smaller budgets and verify missing-metadata fallback. Compare
ordinary and streaming Responses tool calls and Gemini generationConfig.

## Idempotence and Recovery

The automated suite uses synthetic credentials and mocked transports.
Revert the dependency, wrapper and tests together to restore the previous
behavior.

## Interfaces and Dependencies

[LiteLLM 1.115.1](https://github.com/BerriAI/litellm/releases/tag/v1.115.1)
is pinned in src/api/requirements.txt. Public interfaces are unchanged.

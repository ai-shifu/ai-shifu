---
title: Route text models by LiteLLM's rules
status: active
owner_surface: backend
last_reviewed: 2026-11-20
---

# Route text models by LiteLLM's rules

## Purpose / Big Picture

A new operator should only need LiteLLM's documentation: set `LLM_MODEL_1_ID`
to a LiteLLM model ID such as `dashscope/qwen-max`,
`anthropic/claude-sonnet-4-5` or `openrouter/openai/gpt-4o`, and set that
provider's LiteLLM environment variables. Any provider LiteLLM supports then
works without AI-Shifu code changes.

Earlier AI-Shifu variable names and model prefixes keep working for a
compatibility period, isolated in one module that can be deleted without
touching anything else.

## Progress

- [x] 2026-11-20 10:00 UTC: Audit provider configs, env declarations, startup
  validation, model slots, Gemini Live/TTS reads, billing identity and
  LiteLLM 1.109.1 provider names and env lookups.
- [x] 2026-11-20 13:00 UTC: Replace the provider table with LiteLLM routing in
  `flaskr/common/llm_routing.py`; register Qianfan, SiliconFlow and Atlas Cloud
  with LiteLLM; isolate legacy handling in `flaskr/common/legacy_llm_compat.py`.
- [x] 2026-11-20 14:00 UTC: Rename LLM rate providers by migration
  `a3c5e7f9b1d2`; let settlement fall back to the provider the usage model
  resolves to.
- [x] 2026-11-20 15:00 UTC: Migrate tests, add routing, compat, settlement and
  migration coverage, update docs and `docker/.env.example.full`.
- [ ] Verify with real provider credentials in a test environment, including
  one Qianfan and one SiliconFlow model.
- [ ] End the compatibility period: delete `legacy_llm_compat.py`,
  `tests/test_legacy_llm_compat.py`, its uses in `llm_routing.py` and the
  "Upgrading to LiteLLM model configuration" section of `INSTALL_MANUAL.md`.

## Surprises & Discoveries

- LiteLLM 1.109.1 `openai_like` serves embeddings only; `completion()` rejects
  it. It cannot carry an OpenAI-compatible chat provider.
- LiteLLM 1.109.1 has a native `bigmodel` provider (`BIGMODEL_API_KEY`,
  `BIGMODEL_API_BASE`, default `open.bigmodel.cn`), so the legacy `glm/`
  prefix maps there; `zai` is Zhipu's international endpoint.
- Neither Qianfan nor SiliconFlow ships in LiteLLM 1.109.1, 1.110.2 or `main`.
  Upstream requests stalled without review (BerriAI/litellm#8263, #12888,
  #15589, #27299); BerriAI/litellm#29332 (SiliconFlow) and #49777 (Qianfan)
  are open. LiteLLM's JSON provider registry accepts the same entry shape
  those proposals add, so AI-Shifu registers them at import.
- Atlas Cloud (`atlascloud`, `ATLASCLOUD_API_KEY`, `ATLASCLOUD_API_BASE`,
  default `https://api.atlascloud.ai/v1`) is an OpenAI-compatible gateway
  registered the same way.
- `litellm.get_llm_provider` prints a provider-list banner on every miss, and
  cannot infer some bare registry names such as `deepseek-chat`. Routing
  checks the provider list or the registry entry's `litellm_provider` first.
- `litellm.validate_environment` reports nothing for `bigmodel` and `zai`;
  routing checks their key variables directly. For other providers it only
  checks that a variable name exists, so routing removes blank credential
  variables (for example `OPENAI_API_KEY=` from an env file) before asking.
  Routing also expands `${VAR}` in credential variables, as `EnhancedConfig`
  does, because LiteLLM reads them raw, and accepts an endpoint LiteLLM
  resolved by default (Ollama's localhost) in place of a reported
  `*_API_BASE`.
- Live availability accepts `GEMINI_API_KEY` or `GOOGLE_API_KEY`; the Live
  session endpoint uses the same names from `GEMINI_API_KEY_ENVS`.
- Bare `gemini-*` IDs resolve to Vertex AI in LiteLLM. Compat rewrites them to
  `gemini/` so existing slots stay on the Gemini API key.
- LiteLLM's DeepSeek default base is `https://api.deepseek.com/beta`; the old
  AI-Shifu default was `https://api.deepseek.com`. Deployments that need the
  stable base set `DEEPSEEK_API_BASE`.
- Settlement looks up rates by the provider stored on each usage record, so
  records written before the rename would miss renamed rates.

## Decision Log

- LiteLLM's provider name is the routing, billing and usage identity. Rate rows
  are renamed `qwen`->`dashscope`, `glm`->`bigmodel`, `ark`->`volcengine`,
  `ernie_v2`->`qianfan`, `silicon`->`siliconflow` (user decision,
  2026-11-20). Historical usage records keep their stored provider.
- Qianfan and SiliconFlow are registered LiteLLM providers named as upstream
  proposes (`qianfan`, `siliconflow`; `QIANFAN_API_KEY`,
  `SILICONFLOW_API_KEY`). Registration skips any name LiteLLM already ships, so
  a LiteLLM upgrade that adds them takes over automatically (user decision,
  2026-11-20, after `openai_like` proved chat-incapable).
- AI-Shifu never passes API keys or base URLs to LiteLLM except values that
  only legacy variables supply. Compat never writes `os.environ`.
- No per-provider `/models` discovery. Only Gemini discovery remains, because
  Gemini Live and capability filtering need `supportedGenerationMethods`.
- Startup requires `LLM_MODEL_1_ID` to be routable. Missing credentials
  block startup and requests only for `CONFIRMED_CREDENTIAL_PROVIDERS`
  (the documented providers, whose variables were checked against
  LiteLLM's completion path). For any other provider LiteLLM's environment
  check over-reported in review (Azure, Together, Ollama, Replicate, Hugging
  Face), so its result only logs a startup warning (user decision,
  2026-11-22).
- Settlement maps a pre-rename stored provider through
  `RENAMED_LLM_BILLING_PROVIDERS` (billing consts, kept while such usage can
  be settled), or else uses the provider the usage model resolves to, and
  ranks that identity above the stored one, so pre-rename records match the
  LiteLLM-named rate even when the model id is not routable.
- The migration also rewrites legacy full model ids in rate rows
  (`qwen/qwen-max` -> `dashscope/qwen-max`), and rate lookup adds the
  canonical LiteLLM id as a candidate, so legacy and LiteLLM slot ids both
  match migrated rates. Downgrade is best effort and renames every
  LiteLLM-named LLM row back.
- When LiteLLM strips routing from a model id (the region in
  `bedrock_mantle/<region>/<model>`), routing forwards the endpoint it implied
  as `api_base`, because completion only sees the stripped model.
- `AZURE_AD_TOKEN` stands in for a missing `AZURE_API_KEY`, and
  `TOGETHER_API_KEY`, `TOGETHER_AI_API_KEY` or `TOGETHER_AI_TOKEN` for
  `TOGETHERAI_API_KEY`, `REPLICATE_API_TOKEN` for `REPLICATE_API_KEY` and
  `HF_TOKEN` for `HUGGINGFACE_API_KEY`; `AZURE_API_VERSION` is optional
  because LiteLLM defaults it, matching
  the names LiteLLM's completion path reads.
- Legacy `GEMINI_API_URL` is ignored only when its host is the public Gemini
  endpoint; a proxy URL still reaches the Live token path.
- Live readiness checks only the in-memory Gemini discovery result, which is
  empty unless a Gemini key was set at startup.
- Pinned images up to `v3.1.3` read the earlier names; `INSTALL_MANUAL.md`
  tells pinned installs to use them.

## Outcomes & Retrospective

Routing, compat, billing rename and docs are complete and covered offline; the
full backend suite passes. Deployed verification with real credentials and
the end of the compatibility period remain.

## Context and Orientation

- `src/api/flaskr/common/llm_routing.py`: `resolve_route(model)` returns an
  `LLMRoute(provider, model, api_base, missing_credentials, credentials)` or
  `None`; `register_extra_providers()`; `env_value(name)`. Free of Flask and
  database imports because startup validation uses it.
- `src/api/flaskr/common/legacy_llm_compat.py`: legacy model prefixes, bare-name
  rewrites, legacy env names and deprecation warnings. Only `llm_routing.py`
  imports it.
- `src/api/flaskr/api/llm/__init__.py`: `get_litellm_params_and_model`,
  request policies keyed by LiteLLM provider names, Gemini discovery.
- `src/api/flaskr/common/config.py`: LiteLLM-named env declarations and the
  model 1 startup check.
- `src/api/flaskr/service/billing/charges.py`: settlement provider fallback.
- `src/api/migrations/versions/a3c5e7f9b1d2_rename_llm_rate_providers_to_litellm.py`.

## Plan of Work

Implemented as described in Progress. Remaining work is deployment
verification and, later, deleting the compat layer.

## Concrete Steps

```bash
(cd src/api && python -m pytest -q tests/test_llm_routing.py \
  tests/test_legacy_llm_compat.py tests/test_llm.py \
  tests/migrations/test_litellm_rate_provider_migration.py)
(cd src/api && python scripts/generate_env_examples.py)
```

## Validation and Acceptance

- `openrouter/anthropic/claude-sonnet-4.5` with `OPENROUTER_API_KEY` starts
  the service and reaches LiteLLM on `openrouter`; without the key startup
  fails naming `OPENROUTER_API_KEY`.
- `siliconflow/...`, `qianfan/...` and `atlascloud/...` reach `/chat/completions` with their
  LiteLLM-named keys (covered against a local server).
- An existing `.env` with `QWEN_API_KEY` and `LLM_MODEL_1_ID=qwen/qwen-max`
  keeps working and logs deprecation warnings naming `DASHSCOPE_API_KEY` and
  `dashscope/qwen-max`.
- A usage record stored with provider `qwen` settles against a `dashscope`
  rate.

## Idempotence and Recovery

The migration skips rows whose renamed identity already exists and is safe to
rerun; downgrade renames back with the same guard. Reverting the code without
downgrading leaves rates under LiteLLM names, which the old code would not
match, so roll back code and migration together.

## Interfaces and Dependencies

LiteLLM 1.109.1: `provider_list`, `model_cost`, `get_llm_provider`,
`validate_environment`, and the private `JSONProviderRegistry._providers`
(guarded by `tests/test_llm_routing.py`). Removed: `ProviderConfig`,
`ProviderState`, `PROVIDER_STATES`, `MODEL_ALIAS_MAP`,
`LITELLM_PROVIDER_CONFIGS`, `LLM_PROVIDER_API_KEY_ENVS`.

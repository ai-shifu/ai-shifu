# INSTALL FROM SOURCE CODE STEP BY STEP

## Prerequisites

### Architecture Overview

AI-Shifu consists of two main components:

```bash
src/
├── api/          # Backend API service (Flask/Python)
└── web/          # Frontend (Next.js)
```

- **api**: Backend API service built with Flask
- **web**: Frontend for creating, managing, and learning courses, built with Next.js

### Required Tools and Services

- **Python 3.11** for the backend, matching the Docker image
- **Node.js 22.23.4** for the frontend
- **MySQL 8.0** for database storage, matching the Compose stack
- **Redis 7** for caching, Live session coordination, and background jobs
- **FFmpeg** for audio processing when running the backend outside Docker
- **Docker & Docker Compose** (recommended for easy deployment)

### Required LLM Configuration

Text models follow [LiteLLM's provider rules](https://docs.litellm.ai/docs/providers). Set `LLM_MODEL_1_ID` to a LiteLLM model ID, usually `provider/model`, and set that provider's environment variables as LiteLLM documents them. Any provider LiteLLM supports works this way. `LLM_MODEL_1_ID` is required and has no default; startup fails if LiteLLM cannot route it. For the providers in the table below, startup also fails when the provider's API key is missing; for other providers, startup logs a warning naming the variables LiteLLM reports unset, and requests fail until any that are really needed are set. `LLM_MODEL_1_NAME` is optional; an omitted or blank name displays the configured model ID.

| Provider | Example model ID | API key | Optional base URL |
| --- | --- | --- | --- |
| OpenAI | `openai/gpt-4o` or `gpt-4o` | `OPENAI_API_KEY` | `OPENAI_BASE_URL` |
| Alibaba DashScope (Qwen) | `dashscope/qwen-max` | `DASHSCOPE_API_KEY` | `DASHSCOPE_API_BASE` |
| DeepSeek | `deepseek/deepseek-chat` | `DEEPSEEK_API_KEY` | `DEEPSEEK_API_BASE` |
| Google Gemini | `gemini/gemini-2.5-pro` | `GEMINI_API_KEY` | `GEMINI_API_BASE` |
| Zhipu BigModel (GLM) | `bigmodel/glm-4.6` | `BIGMODEL_API_KEY` | `BIGMODEL_API_BASE` |
| ByteDance Volcengine Ark | `volcengine/<endpoint-id>` | `VOLCENGINE_API_KEY` | `VOLCENGINE_API_BASE` |
| Baidu Qianfan (ERNIE) | `qianfan/ernie-4.5-turbo-128k` | `QIANFAN_API_KEY` | `QIANFAN_API_BASE` |
| SiliconFlow | `siliconflow/Qwen/Qwen3-8B` | `SILICONFLOW_API_KEY` | `SILICONFLOW_API_BASE` |
| Anthropic | `anthropic/claude-sonnet-4-5` | `ANTHROPIC_API_KEY` | |
| OpenRouter | `openrouter/anthropic/claude-sonnet-4.5` | `OPENROUTER_API_KEY` | |

The table lists common choices, not a limit. Baidu Qianfan and SiliconFlow are OpenAI-compatible providers the pinned LiteLLM does not ship yet; AI-Shifu registers them with LiteLLM under the names upstream proposals use, so they follow the same rules. Gemini Live for Ask and Gemini TTS read `GEMINI_API_KEY`.

### Optional Services

- **Alibaba Cloud OSS** for file storage
- **Alibaba Cloud SMS** for phone verification
- **Langfuse** for LLM tracking
- **Email SMTP** for email verification

## Installation Steps

### Step 1: Clone the Repository

```bash
git clone https://github.com/ai-shifu/ai-shifu.git
cd ai-shifu
```

### Step 2: Set Up Environment Variables

Create private configuration from the full template (Python 3.10 or newer on
a POSIX host is required; no Python packages need to be installed):

```bash
python3 scripts/prepare_env.py
```

For Docker-based workflows, set `LLM_MODEL_1_ID` to a LiteLLM model ID (for example `openai/gpt-4o` or `dashscope/qwen-max`) and set that provider's LiteLLM API key variable (for example `OPENAI_API_KEY` or `DASHSCOPE_API_KEY`). `LLM_MODEL_1_NAME` is optional; omit it or leave it blank to display the configured model ID. The template intentionally leaves both values empty, but only the ID is required. Database defaults match the bundled services; review security settings before production use.

### Step 3: Configure Environment Variables

Edit `docker/.env` and configure the required settings.

#### Required Variables (MUST be configured)

These variables are essential for the application to run:

1. **Database Connection**
   - `SQLALCHEMY_DATABASE_URI`: MySQL connection string
   - Bundled Compose default: `mysql://root:ai-shifu@ai-shifu-mysql:3306/ai-shifu?charset=utf8mb4`
   - For manual installation, use the local connection settings in Step 5.2.

2. **Security (automatically provisioned)**
   - `SECRET_KEY`: signing and encryption key, generated once by the installer
   - Keep the saved value for the lifetime of the instance, including upgrades
   - Run the installer separately for independent dev/test/prod environments

3. **LLM Provider** (the provider of model 1 is required)
   - Any LiteLLM provider; set its API key variable as LiteLLM names it
   - See [Required LLM Configuration](#required-llm-configuration) for common providers

4. **Numbered Course Models**
   - `LLM_MODEL_1_ID`: required physical text model ID served by the configured provider; no default. Model 1 is always the course default.
   - `LLM_MODEL_<1..9>_NAME`: optional display name, shared across interface languages. Omitted, empty or whitespace-only names display the corresponding configured model ID.
   - Configure optional `LLM_MODEL_2_ID` through `LLM_MODEL_9_ID` to add options. A nonblank ID enables a number even without a name; a name without an ID does not. Gaps are allowed; identifiers never shift when another number is removed.
   - A configured provider failure is an error, not a reason to silently switch models. Live voice remains separate.

#### Configuration Reference

- `docker/.env.example.full`: canonical template that lists every environment variable with defaults, descriptions, and grouping (Database, Redis, Auth, LLM, etc.). The installer creates `docker/.env` from it and fills only its empty `SECRET_KEY` placeholder. Configure other settings in the resulting file.
- **Docker reminder**: configure a provider API key and `LLM_MODEL_1_ID` for latest-image, pinned-release and local-development Compose modes. Update database/Redis URLs if you are not using the bundled services.

#### Important Notes

- All sensitive values (API keys, passwords) should be kept secure
- Never commit `.env` files to version control
- For production deployments, use environment-specific configurations
- Refer to the example files for detailed explanations of each variable

#### Secret key preservation and recovery

- The installer automatically generates and saves an independent `SECRET_KEY`;
  no manual key entry is required.
- Securely back up `.env` and reuse it across restarts, upgrades, and all
  replicas.
- Keep existing keys. If configuration is lost, restore the original file
  instead of generating a new key; changing it invalidates sessions and can
  make encrypted configuration unreadable.

#### Trusted reverse proxies and client IPs

The public hostname selects the site brand and the learner checkout account.
Configure each external reverse proxy or CDN to validate the public host
against the sites it serves and preserve it in `Host` when forwarding to
the bundled nginx gateway. For example, use `proxy_set_header Host $host`
on a public nginx virtual host that accepts only those sites. Restrict access
to the gateway to that proxy when it terminates public traffic.

The bundled gateway replaces `X-Forwarded-Host` with its normalized request
host and removes `Forwarded` on both web and API routes. Sending an internal
`Host` and supplying the public hostname only in `X-Forwarded-Host` will lose
the customer domain unless a trusted proxy listed in `TRUSTED_PROXY_CIDRS`
forwards directly to the API. A custom ingress that replaces the bundled
gateway must apply the same policy.

The backend ignores `X-Forwarded-For` and `X-Forwarded-Host` unless the
immediate connection comes from a network listed in `TRUSTED_PROXY_CIDRS`.
The backend default is empty
because proxy addresses differ between deployments. The bundled Compose files
instead place nginx on a dedicated network with a stable address and trust only
that address. If `AI_SHIFU_NGINX_IP` or `AI_SHIFU_PROXY_SUBNET` is overridden,
set both consistently and update `TRUSTED_PROXY_CIDRS` to the nginx address as
a single-host `/32`. Custom deployments should list only exact nginx and CDN
egress CIDRs, separated by commas; do not trust an entire Docker or private
network merely for convenience.

Nginx must continue appending its TCP peer with
`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for`. A CDN in front
of nginx must overwrite or correctly append its own forwarding chain, and its
egress CIDRs must also be listed. The backend walks the chain from right to
left and selects the first untrusted address. Invalid chains fall back to the
immediate TCP peer.

Keep the API port private. The bundled production Compose files expose only
nginx; the development API port is bound to loopback. If a custom deployment
publishes the API directly, firewall it so clients cannot bypass the trusted
proxy path. Verify the resolved address in request logs before enabling IP
security thresholds.

<a id="optional-gemini-live-voice-follow-up"></a>

#### Optional Gemini Live Voice for Ask

Gemini Live is disabled by default. Leave `GEMINI_LIVE_ENABLED=false` until
the browser-direct flow has been verified in the target environment. To expose
the allowlisted Live model for Ask, configure a valid `GEMINI_API_KEY`, keep
Redis available for authenticated session bindings and capacity leases, and
then set:

```bash
GEMINI_LIVE_ENABLED=true
```

The supported Live model for Ask is `gemini-3.8-live` (Gemini 3.8 Live).
The Gemini model discovery response must advertise `bidiGenerateContent` for
this model. Earlier Live models and the Extended Thinking variant are not
supported; saved courses must select `Gemini Live` in their Ask settings.
Known unsupported Live selections remain disabled and cannot invoke text/SSE
generation or obtain a Live credential.
Live session setup omits `thinkingConfig`, which this model does not support.

Live readiness is separate from ordinary HTTP health. On startup, every
enabled API worker schedules a single background task to resolve the effective
(environment or DB-backed) flag and
initializes the shared Redis recovery guard without minting
a credential. Redis eviction policies are not an admission prerequisite.
`noeviction` is recommended for retaining credential-risk records: with an
evicting policy, records may disappear before Google credentials expire,
undercounting outstanding credentials or interrupting ownership. Capacity
guarantees depend on record retention. A missing accounting marker or a
changed Redis run ID starts the full shared 15-minute safety window; repeated
worker starts and probes do not reset or shorten it. Do not delete accounting
records to bypass this window.
If startup config/Redis lookup fails (including a DB lookup falling back to
disabled), one daemon task per API worker retries every 30 seconds,
at most 20 times. It stops once the marker is initialized, even while warming;
an explicit environment-off switch completes the first attempt without retries.
Longer outages still
require the deployment readiness gate below; retries do not bypass it.
Gunicorn preload skips preparation in the master; the existing `post_fork`
hook initializes it after per-worker connection pools and tracing are reset.
Initialization is idempotent per process, including non-preloaded app factories.
The Celery bootstrap creates its Flask app with `serving_http=False`, recorded
before route registration. That process-local role skips Live preparation in
both the prefork parent and queue/beat workers; it does not change rollout flags
or start an unnecessary readiness thread in Celery children.
Neither the initial lookup nor retries run on the HTTP/startup thread. Config
cache reads use an isolated Redis client with one-second connect/read timeouts;
the existing DB lookup stays within that one background task. A stalled DB
operation is not joined and does not create replacement tasks or block workers.

Before announcing Live availability, query
`GET /api/learn/live-ask/readiness` through the normal authenticated API
transport. Older clients can keep using `/api/learn/live-follow-up/readiness`.
Require `data.status == "ready"`. Other bounded statuses are
`warming`, `unavailable`, and `disabled`; `retry_after_ms` is a suggested probe
interval, not a credential expiry. The probe allocates no user/session capacity
and reads only explicit overrides or bounded cached configuration, with no DB
fallback; a cold/missing config cache is `unavailable` until background lookup
or the existing config service populates it. A cache miss after startup
schedules repopulation in the same single worker-local task slot, never inline.
An active (including stalled) task is not replaced, and new task starts have a
30-second cooldown after completion or start failure. Each task retains the
initial-plus-20 retry budget. Capability validation reuses the
same resolved flag rather than performing another shared-cache lookup.
Confirmed database absence is cached as separate metadata for 24 hours, so
the supported default-off state settles as `disabled`; transient database
failures never create this marker. The normal config service's positive cache
writes take precedence immediately when a flag is created or updated. The probe
returns no credentials or Redis identifiers. Startup probing uses bounded
Redis socket waits; a Live outage must not fail ordinary `/health` or text
questions. The Ask panel also probes before enabling new Live
input and refreshes while unavailable, without automatically connecting,
requesting microphone permission, or exposing an internal countdown. Mint-time
admission still enforces the same guard atomically after readiness succeeds.
The probe also requires the allowlisted model's discovered Bidi capability;
a disabled/missing Gemini provider, absent model, or text-only capability returns
`unavailable` even when Redis is ready. Discovery retains the existing startup
lifecycle: after correcting provider configuration or a startup ListModels
failure, restart API workers and verify readiness. Probes do not call Gemini.

The API mints a one-use, short-lived Gemini credential constrained to the
selected model, voice, and server-built prompt. The browser then opens the
Gemini Live WebSocket directly, so the AI-Shifu ingress does not need a
WebSocket Upgrade route. Production still needs HTTPS for microphone access,
and the browser must be able to reach `generativelanguage.googleapis.com`.
The server must also reach the token-creation API. If `GEMINI_API_BASE` is set,
token creation reuses that HTTPS base URL, including any proxy path prefix,
and appends `/v1beta/auth_tokens`; an existing terminal `/v1beta` is reused
instead of duplicated. If unset, token creation uses Google's official API.
Only configure a trusted proxy because it receives the API key and private
course context. This setting never changes the browser's Gemini WebSocket
destination. Token requests do not follow redirects or fall back to another
host when the configured endpoint fails.
Disable the flag to roll back Live without changing courses that use text
models for Ask.

### Step 4: Build Latest Docker Images & Start the Stack

1. Ensure `docker/.env` contains a provider API key and `LLM_MODEL_1_ID` mapped to a configured text model. `LLM_MODEL_1_NAME` is optional. For an existing database, complete [Upgrading to numbered models](#upgrading-to-numbered-models) before enabling traffic.
2. Build the backend and frontend images tagged as `:latest` from the repo root:

```bash
docker build -t aishifu/ai-shifu-api:latest -f src/api/Dockerfile .
git rev-parse HEAD > src/web/.app-build-sha
docker build -t aishifu/ai-shifu-web:latest -f src/web/Dockerfile .
```

The Git-ignored marker records the source revision before Docker excludes the
Git directory. The user menu can then show the frontend release and commit.

3. Start the containers with the compose bundle that tracks the `:latest` tags:

```bash
cd docker
docker compose -f docker-compose.latest.yml up -d
```

`docker-compose.latest.yml` uses images tagged `:latest`, including local
builds. That tag does not guarantee a cached image is current: run
`docker compose -f docker-compose.latest.yml pull` before `up -d` when you
want to replace local images with the published ones. For a fresh pinned
release installation, use the following instructions instead.

#### Fresh pinned-release installation

Requires Docker Compose 2.24.4+. After creating `docker/.env` in Step 2,
run this command from `docker/` to start the pinned images:

```bash
docker compose -f docker-compose.yml -f docker-compose.secret-key.yml up -d
```

Keep both `-f` options on every Compose command for this new deployment,
including restarts and upgrades.


#### Upgrade an existing Compose installation

1. In local Compose overrides, rename the frontend service key
   `ai-shifu-cook-web` to `ai-shifu-web`, including any local references to
   the old key. For the local development bundle, rename
   `ai-shifu-cook-web-dev` to `ai-shifu-web-dev`. Update any custom Nginx
   upstreams to use the same service name.
2. Keep the same Compose project name and all of its `-f` arguments. Run
   `docker compose config` with those arguments to verify that the desired
   image is assigned to the new frontend service and the old key is absent.
   See the [GHCR override example](docs/references/docker-image-publication.md#compose-consumers).
3. Run `docker compose up -d --remove-orphans` with the same project and
   file arguments. Compose replaces the gateway to load the new upstream.
   Once the stack is ready, verify that `/login` responds through Nginx.

Pinned images up to `v3.1.3` predate LiteLLM model configuration: they read
the earlier variable names and model prefixes listed in
[Upgrading to LiteLLM model configuration](#upgrading-to-litellm-model-configuration),
such as `QWEN_API_KEY` with `qwen/qwen-max` instead of `DASHSCOPE_API_KEY`
with `dashscope/qwen-max`. Use those names with such an image.

Existing pinned deployments must retain their original commands and effective
key until a deliberate migration. Adding the overlay can activate a previously
ignored `.env` value and break existing sessions or encrypted configuration.

### Step 5: Manual Installation (Development)

This section covers manual installation for development purposes or when you need more control over the setup.

#### Step 5.1: Set Up Database Services

Start MySQL and Redis services on your local machine or use Docker:

```bash
# Using Docker for databases only
docker run -d --name mysql -p 127.0.0.1:3306:3306 -e MYSQL_ROOT_PASSWORD=ai-shifu -e MYSQL_DATABASE=ai-shifu mysql:8.0
docker run -d --name redis -p 127.0.0.1:6379:6379 redis:7-alpine
```

#### Step 5.2: Configure Environment for Local Development

For a fresh local setup, provision a separate configuration in the backend
directory. Run this from the repository root; existing configuration is
validated and preserved.

```bash
python3 scripts/prepare_env.py --output src/api/.env
```

The Docker template sets `ENV=production`, leaves `UNIVERSAL_VERIFICATION_CODE`
empty and enables password login. To sign in by phone without an SMS provider
during local development, set `ENV=development` and set
`UNIVERSAL_VERIFICATION_CODE` to four digits of your own, because the sign-in
form accepts no other code; the code is ignored whenever `ENV` is
`production`. The API and frontend commands below bind to loopback so those
settings are not exposed through either development server. Before making the
application remotely accessible, set `ENV=production`, clear the universal code
and configure a real login provider. Keep the generated `SECRET_KEY` unchanged.

Edit `src/api/.env`, retaining the provider key and required `LLM_MODEL_1_ID`
mapping. Replace Docker service hostnames with the addresses of your local
services:

```bash
# Update database URLs for local services
SQLALCHEMY_DATABASE_URI="mysql://root:ai-shifu@127.0.0.1:3306/ai-shifu?charset=utf8mb4"
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
CELERY_BROKER_URL=redis://127.0.0.1:6379/0
CELERY_RESULT_BACKEND=redis://127.0.0.1:6379/1
FLASK_APP=app.py
```

#### Step 5.3: Start Backend API

```bash
# From the repository root
cd src/api

# Install Python dependencies
pip install -r requirements.txt

# Initialize database
flask db upgrade

# Create the admin account and print its password
flask console bootstrap_admin

# Start the API server
gunicorn -w 4 -b 127.0.0.1:5800 'app:app' --timeout 300 --log-level debug
```

The HTTP server does not process queued jobs. For background billing, TTS,
and user tasks, open another terminal with the same Python environment and
`src/api/.env`, then run:

```bash
cd src/api
python -m celery -A celery_app:celery_app worker --loglevel info
```

For scheduled billing jobs, run one beat scheduler in another terminal:

```bash
cd src/api
python -m celery -A celery_app:celery_app beat --loglevel info
```

The bundled Compose stack starts these processes as separate services.

Verify the local worker connection and registered task names from `src/api`:

```bash
python -m celery -A celery_app:celery_app inspect ping
python -m celery -A celery_app:celery_app inspect registered
```

A `pong` proves worker connectivity, not successful business processing. On a
local disposable dataset, trigger the background operation being developed and
check both its worker `received` / `succeeded` messages and the expected saved
result. For scheduled jobs, also verify the single beat process dispatches the
due task. HTTP health and an idle worker alone do not validate that path.
The isolated Celery configuration and entrypoint tests cover wiring without
sending billing tasks to a running environment.

#### Step 5.4: Start Frontend

```bash
# In a second terminal, from the repository root
cd src/web
# Install the versions pinned in package-lock.json
npm ci

# For a fresh setup; preserve an existing local configuration
cp -n .env.example .env.local
```

Set the backend origin in `src/web/.env.local` (without an `/api` suffix):

```bash
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:5800
```

```bash
# Start development server
npm run dev -- --hostname 127.0.0.1
```

The frontend is available at `http://localhost:3000`. See the [frontend README](src/web/README.md) for
authentication configuration and frontend validation commands.

#### Step 5.5: Install the Code-Quality Hooks (Contributors)

If you plan to commit changes, install the lefthook git hooks so the same
pre-commit checks that run in CI also run locally. **Without this step the
checks are silently skipped on commit.**

Install lefthook for your platform.

macOS (Homebrew):

```bash
brew install lefthook
```

Linux or Windows (npm):

```bash
npm install -g @evilmartians/lefthook
```

Then install the remaining development tools from the repository root:

```bash
# From the repository root
python -m pip install ruff==0.17.6 commitizen==4.19.4 pre-commit-hooks==6.0.0 markdown-it-py==4.3.0
(cd src/web && npm ci)   # provides prettier + eslint
lefthook install

# Verify the toolchain (reports anything missing and how to install it)
python scripts/check_dev_tools.py
```

## Course dictation

Dictation defaults to off. In `docker/.env` for Compose or `src/api/.env` for
manual installation, enable it and bind slot 1 to a transcription model.

```dotenv
DICTATION_ENABLED=true
DICTATION_MODEL_1_ID=openai/gpt-4o-transcribe
DICTATION_MODEL_1_NAME=Speech transcription
DICTATION_MODEL_3_ID=openai/gpt-4o-mini-transcribe
DICTATION_MODEL_3_NAME=Mini speech transcription
```

The OpenAI integration shares `OPENAI_API_KEY` and uses `OPENAI_BASE_URL` when
configured. OpenAI dictation requires an HTTPS base URL, including for local
proxies. A compatible endpoint must accept multipart WAV at
`/audio/transcriptions`. An HTTP base URL makes OpenAI dictation slots
unavailable. The API checks readiness locally, so verify that the vendor
actually offers every model configured for your deployment.

To offer Qwen dictation, add a slot for a model that supports DashScope's
completed-recording HTTP API.

```dotenv
DICTATION_MODEL_2_ID=dashscope/qwen-audio-3.1-asr-flash
DICTATION_MODEL_2_NAME=Qwen speech transcription
DASHSCOPE_WORKSPACE_ID=your-beijing-workspace-id
```

Set `DASHSCOPE_API_KEY` to the shared Model Studio key from the Beijing
region and `DASHSCOPE_WORKSPACE_ID` to the workspace ID alone. The speech
endpoint is derived from the workspace ID. `DASHSCOPE_API_BASE` continues to
configure the text API. To use DashScope by default, put the binding in slot
1. Choose a compatible model and update its ID to replace the binding after
the API restarts. See the [Qwen-Audio-ASR HTTP API
reference](https://www.alibabacloud.com/help/en/model-studio/qwen-audio-asr-http-api).

Slots 1–9 are independent of text and Live voice. Shared keys alone never
enroll dictation models. Additional IDs can leave gaps or repeat a binding.
Names are optional and blank names display the configured ID. An absent or
unusable slot 1 disables dictation for the deployment. Removing another ID
makes courses using that slot fall back to slot 1 while keeping their saved
choice. A configured but unusable slot stays unavailable for courses that
select it.

Restart the API after changing the deployment configuration. Recreate Compose
containers to load environment-file changes. Teachers then enable dictation
on each course and may choose an available slot. The default limits are 30
admitted attempts per learner and 600 across the site in a fixed UTC hour.
They can be adjusted with `DICTATION_USER_HOURLY_LIMIT` and
`DICTATION_SITE_HOURLY_LIMIT`, respectively. Dictation requires shared Redis.
An admitted call uses both allowances, including silence, provider failures,
timeouts, or cancellations after dispatch. The API admits one call and
gives the bound adapter up to 30 seconds. Invalid uploads and denied access
leave both allowances intact.

### Course publication

Publishing applies the dictation switch and model slot to all learners,
including those who resume an earlier lesson. Teachers can preview draft
settings with preview permission. Unpublished edits have no effect on the
published course. Teacher changes take effect on publication without a
server restart. Course content, progress, history and follow-up permissions
remain tied to the learner's attempt.

Course and lesson loads determine whether to show the microphone. An open
page may show an outdated control until the next load or rejection. Every
upload checks the current publication or authorized draft, even if the
learner started recording before the change. An admitted request finishes
with its original model.

| API error | Meaning |
| --- | --- |
| `server.learn.dictationDisabled` (4025) | The teacher switched off dictation for the course. |
| `server.learn.dictationUnavailable` (4026) | Dictation is enabled but the deployment cannot resolve a usable model after applying the slot fallback rules. |

Both errors discard the recording, leave the draft editable and hide the
dictation microphone until the course reloads. The server makes no provider
call, reserves no quota and records no usage. The browser shows a localized
explanation and never retries the upload.

### Audio handling

The learner path accepts one recording of mono 16 kHz PCM16 from 250 milliseconds
through 120 seconds. The browser uses the same origin as the lesson. For split
deployments, set `HOST_URL` to the learner site's origin. The API wraps the
samples in WAV and sends them to the provider selected for that request.
nginx and the API can use bounded temporary files while receiving a
multipart upload. They release the files as the request ends.
An invocation already sent to a provider can finish after the learner leaves.
The API returns uncached text and omits request and response bodies from
diagnostics. Recordings and unsubmitted text stay out of durable history,
traces and analytics. The provider's own retention terms apply on its side.

For a custom reverse proxy, configure its address in `TRUSTED_PROXY_CIDRS`.
Send the public hostname in `Host`, the external scheme in `X-Forwarded-Proto`
and any nonstandard public port in `X-Forwarded-Port`. Replace incoming
forwarding headers at the proxy. The production and development Compose files
configure the nginx address.

### Transcription metering

Each provider invocation can create one request-level `bill_usage` row with
`usage_type = 1103` and `billable = 0`, including silence, failure and completion
after the learner leaves. The row identifies the authorized course, learner,
lesson attempt, scene and configured provider and model. Usage is recorded
after the provider returns, including a return after the service deadline.
If the write fails, the learner's result and quota reservation are independent
of the write. The API logs `Transcription usage metering persist failed`.

Read `extra.reported_usage` for the six provider quantities. `null` means the
provider did not report that quantity. `0` is an explicitly reported zero.
Duration is in milliseconds. The numeric columns used for text and speech
synthesis billing keep their defaults for transcription. `extra.outcome`
contains `transcribed`, `no_speech`, or a categorized failure such as `timeout`.
`provider` and `model` contain configured values. When either exceeds the
column width, the column contains its prefix and `extra.configured_provider`
or `extra.configured_model` contains the full configured value.

### Optional live smoke test

Use an isolated test deployment and approved credentials. Publish one test
lesson with dictation and written follow-ups enabled for each configured reference
provider, OpenAI and DashScope. Select the corresponding slot in that course.
With a test learner, start each lesson and obtain an active teaching element ID.
Set `DICTATION_SMOKE_LEARNER_TOKEN` in the environment with that learner's session
token. Install `espeak-ng` and `ffmpeg`, then run once for each test course.

```bash
cd src/api
python scripts/smoke_dictation.py --live --origin https://dictation-test.example.com \
  --course TEST_COURSE_ID --lesson TEST_LESSON_ID --anchor TEST_ELEMENT_ID
```

The script synthesizes the clip locally and checks for usable text without
printing the transcript. After each run, use a read-only database session on
the test deployment to inspect the latest row for the test course and learner.
Confirm the timestamp matches the run, the provider and model match the slot,
and the production scene is `1203` (`1202` with `--preview`). Allow a brief
delay for the independent write. Check `reported_usage` for available values.

```sql
SELECT created_at, provider, model, usage_scene, record_level, billable, extra
FROM bill_usage
WHERE usage_type = 1103 AND deleted = 0
  AND shifu_bid = 'TEST_COURSE_ID' AND user_bid = 'TEST_LEARNER_ID'
ORDER BY id DESC
LIMIT 1;
```

Each run can incur one paid call. The ordinary test suite uses simulated
providers.

### Copying and importing courses

Course copies and JSON packages carry the draft's dictation switch and saved
slot number, including when dictation is off or a slot is missing. The
dictation fields contain only a Boolean switch and a slot string from
`"1"` through `"9"`. Configure speech providers and credentials separately
on the destination deployment.

Imports use the destination's slot bindings. If an imported slot is missing,
the course uses slot 1 while retaining the saved number. Restoring the slot
and restarting the API restores that selection. A configured slot with an
unusable binding stays unavailable. When a package omits a dictation field,
creating a course defaults that field to off or slot 1. Updating a draft keeps
the corresponding current value. An explicit `false` switches dictation off
and preserves the saved slot if the package omits it.

### Upgrade from upstream or a dictation prototype

Run the normal database upgrade before starting the replacement API and Web
services. It joins the upstream and prototype Alembic histories. All existing
draft and published revisions start with dictation off and slot 1.

For a prototype installation, back up the database before upgrading. If you
want to restore trial choices, export the existing `id`, `shifu_bid` and
`dictation_model` columns from `shifu_draft_shifus` and
`shifu_published_shifus` and keep the old deployment configuration securely.
The upgrade removes the physical ID column. A downgrade recreates that column
with empty values. Restore the pre-upgrade backup for a full rollback.

To review SQL for the course settings migration on MySQL, run these commands
from `src/api` in the configured Flask environment. The starting database
schema must match the first revision in the range.

```bash
FLASK_APP=app.py flask db upgrade 85f01d003eae:4d717f6a35dc --sql
FLASK_APP=app.py flask db downgrade 4d717f6a35dc:85f01d003eae --sql
```

Replace `FOLLOW_UP_DICTATION_ENABLED` with the new switch and configure
`DICTATION_MODEL_1_ID` explicitly in place of `FOLLOW_UP_DICTATION_MODEL`.
Administrators can bind a physical model to several slots. Use the exported
trial choices to review which slot each course should use, then enable
dictation, choose the intended slot and publish from Course Settings.

## Upgrading to numbered models

This applies to latest-image, pinned-release, development Compose and manual installations.

1. Configure provider credentials plus `LLM_MODEL_1_ID`. Add optional model IDs
   for numbers 2-9 as needed. Set optional names to customize labels; omitted or
   blank names display their configured model IDs. Remove the obsolete `LLM_ALLOWED_MODELS`,
   `LLM_ALLOWED_MODEL_DISPLAY_NAMES` and the old fixed-level model variables; they are no longer read.
2. This change requires no database migration, course-data cleanup or cleanup report.
3. Deploy matching API/workers and web. Verify a legacy course uses model 1 and
   that changing unrelated course settings preserves its saved model value.
4. Check invocation records for the original selection, effective number,
   physical model and fallback reason. Billing uses the actual invoked model.

Blank selections, old model IDs, old fixed-level aliases and unconfigured numbers use
model 1 without modifying course rows. If a removed number is configured again,
courses still referencing it automatically resume using it. Do not reuse numbers
without considering those references. Existing physical-model callers and Live
voice sessions in Ask retain their separate contracts.

See the [numbered-model deployment runbook](docs/exec-plans/completed/numbered-course-models.md#deployment-runbook).
Do not roll back to a build that treats newly saved numeric choices as physical IDs.

## Upgrading to LiteLLM model configuration

Model IDs and provider variables now follow LiteLLM's rules. Earlier AI-Shifu
names keep working for a limited compatibility period; each one logs a
deprecation warning naming its replacement. A LiteLLM-named variable always
wins over its earlier name. Move to the new names before the compatibility
period ends.

| Earlier setting | LiteLLM setting |
| --- | --- |
| `QWEN_API_KEY`, `QWEN_API_URL` | `DASHSCOPE_API_KEY`, `DASHSCOPE_API_BASE` |
| `ARK_API_KEY` | `VOLCENGINE_API_KEY` |
| `ERNIE_API_KEY` | `QIANFAN_API_KEY` |
| `SILICON_API_KEY`, `SILICON_API_URL` | `SILICONFLOW_API_KEY`, `SILICONFLOW_API_BASE` |
| `DEEPSEEK_API_URL` | `DEEPSEEK_API_BASE` |
| `GEMINI_API_URL` | `GEMINI_API_BASE` |
| Model ID `qwen/<model>` | `dashscope/<model>` |
| Model ID `glm/<model>` | `bigmodel/<model>` |
| Model ID `ark/<endpoint>` | `volcengine/<endpoint>` |
| Model ID `ernie/<model>` | `qianfan/<model>` |
| Model ID `silicon/<model>` | `siliconflow/<model>` |
| Bare `gemini-*`, `deepseek-*` or unlisted `gpt*` model ID | `gemini/...`, `deepseek/...`, `openai/...` |

`BIGMODEL_API_KEY`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `DEEPSEEK_API_KEY` and
`GEMINI_API_KEY` are already LiteLLM names and need no change.

Billing and usage now record LiteLLM's provider name. The database migration
renames LLM credit rate providers (`qwen` to `dashscope`, `glm` to `bigmodel`,
`ark` to `volcengine`, `ernie_v2` to `qianfan`, `silicon` to `siliconflow`).
Usage written before the upgrade still settles against the renamed rates.
Historical usage records keep the provider name they were written with. Create
new LLM rates with LiteLLM provider names.

## Upgrading: universal verification code

The API now accepts `UNIVERSAL_VERIFICATION_CODE` only when `ENV` is a
development or test value such as `development`; the default, `production`,
ignores it. An API image older than this change accepts the code in every
environment. Earlier Docker bundles enabled it with the value `1024`, which
let anyone sign in as any account. If your installation has no SMS provider
and you only ever signed in by phone with that code, set a password once:

1. Add `password` to `LOGIN_METHODS_ENABLED` in `docker/.env` and keep the
   methods that are already listed. For example, change `phone` to
   `phone,password`. If the setting is missing, add
   `LOGIN_METHODS_ENABLED="phone,password"`.
2. Temporarily set `ENV="local"` in `docker/.env`, and set
   `UNIVERSAL_VERIFICATION_CODE` there to a temporary code of your own. Use
   `local` rather than `development`, which also turns on development features
   that these steps do not need. Use exactly four digits for the code, because
   the sign-in form accepts no other code. The bundle no longer supplies
   `1024`, so an empty or missing value leaves the code switched off.
3. Recreate the containers so that they load the changed `.env`: run
   `docker compose up -d --force-recreate` with the same project and `-f`
   arguments as your installation. `docker compose restart` keeps the old
   environment, so it is not enough.
4. Sign in by phone with your temporary code. Use the same phone number as
   before, because a different number opens a different account. Then open the
   account menu and choose **Set Password**, or **Change Password** if the
   account already has a password, and confirm it with the same code.
5. Set `ENV="production"` again, clear `UNIVERSAL_VERIFICATION_CODE`, and
   recreate the containers with the same command. From now on, sign in with
   password login.

> **Warning:** from step 3 until step 5 is done, the temporary code signs in
> to any account, and a four-digit code can be guessed by trying them all.
> Make sure that only you can reach the instance during these steps, for
> example by blocking it at the firewall. Keeping it off the public internet
> is not enough when other people share its network. Do not leave `ENV` set to
> `local`.

These steps cover phone sign-in only. Email sign-in sends a real code before it
accepts one, so it needs a working email provider and the temporary code does
not help there. An account that has only an email address signs in with the
code sent to that address.

The pinned and latest Compose bundles no longer set the code themselves, so a
value left in `docker/.env` is the only remaining source. Remove it on every
installation, whether or not you followed the steps above: an older API image
still accepts the code while `ENV` is `production`. The development bundle,
`docker-compose.dev.yml`, is different: it always runs with `ENV=development`
and a verification code, whatever `docker/.env` says, so step 5 does not switch
the code off there. Use it only on your own machine.

The fixed image captcha code, `CAPTCHA_CODE_OVERRIDE`, now follows the same
rule. If an automated test environment sets it, set `ENV` there to
`development`, `dev`, `testing`, `test` or `local`. With any other value, such
as `staging`, or with an empty one, the API ignores the setting, logs a warning
when it starts, and generates random captcha codes.

## Upgrading existing profile-onboarding prompts for Spanish

When upgrading an installation that already saved the profile-onboarding
assistant prompt, run the Spanish prompt backfill from the upgraded API runtime
before exposing `es-ES` in the learner UI. The runtime needs database and LLM
access. For the Docker Compose installation above, run from the repository root:

```bash
cd docker
docker compose -f docker-compose.latest.yml exec -T ai-shifu-api python scripts/backfill_profile_onboarding_assistant_prompts.py
docker compose -f docker-compose.latest.yml exec -T ai-shifu-api python scripts/backfill_profile_onboarding_assistant_prompts.py --apply
```

For a source-checkout installation, run from the repository root instead:

```bash
cd src/api
python scripts/backfill_profile_onboarding_assistant_prompts.py
python scripts/backfill_profile_onboarding_assistant_prompts.py --apply
```

The first command previews whether a prompt is missing; the second generates
and publishes it, also filling any other missing supported locales in the
saved map. `already_present` is a successful no-op. If generation or a
concurrent operator edit fails, the saved configuration stays unchanged; rerun
after resolving the error. See the
[script notes](src/api/scripts/README.md)
for the other statuses. This is an explicit rollout step; database migrations
do not call the LLM.

## Troubleshooting

### Common Issues

1. **Database Connection Failed**
   - Ensure MySQL is running and accessible
   - Check database credentials in `.env`
   - Run `flask db upgrade` to initialize tables

2. **Redis Connection Failed**
   - Ensure Redis is running and accessible
   - Check Redis configuration in `.env`

3. **LLM API Errors**
   - Verify API keys are correct
   - Check API base URLs
   - Ensure the model name matches your provider
   - If startup reports missing `LLM_MODEL_1_ID`, configure that binding; provider credentials alone are insufficient. Missing `LLM_MODEL_1_NAME` does not block startup; it displays the configured model ID

4. **Frontend Build Failures**
   - Ensure Node.js version is 22.23.4
   - Reinstall the locked dependencies from `src/web`: `npm ci`
   - Check for environment variable issues

5. **Pre-commit Hooks Not Running / "command not found"**
   - Make sure you ran `lefthook install` once in this clone
   - Run `python scripts/check_dev_tools.py` to see which tools are missing and how to install them

### Log Files

- API logs: Check terminal/container output and `LOGGING_PATH`, which defaults
  to `logs/ai-shifu.log` relative to the backend's working directory
  (`src/api/logs/ai-shifu.log` for the manual commands above).
- Frontend logs: Check browser console or terminal output

## Access the Application

### Manual Installation

- Frontend: `http://localhost:3000` (or configured `PORT`)
- Course authoring and administration: `http://localhost:3000/admin`
- API: `http://localhost:5800`

### First Login

Open the administration page and sign in with password login as `admin`:
`http://localhost:8080/admin` for a Docker installation, or
`http://localhost:3000/admin` for a manual installation.

On a Docker installation, the password is printed to the API container log:

```bash
docker logs ai-shifu-api 2>&1 | grep -A3 "AI-Shifu administrator account" | tail -4
```

Until you sign in for the first time, every start of the API container prints a
new password and the earlier ones stop working, so use the one printed last. If
you cannot find it, restart the container and look again.

After signing in, change the password from the account menu. The `admin`
account is an administrator and a teacher, and can open the bundled demo
courses.

If the installation already has an administrator, no `admin` account is
created and no password is printed: sign in with that administrator's account.

- Development stack: from the `docker` directory, read the password with
  `docker compose -f docker-compose.dev.yml logs ai-shifu-api-dev`.
- Manual installation: run `flask console bootstrap_admin` from `src/api` after
  `flask db upgrade`; it prints the password.
- Kubernetes, or any container start command of your own: the bundled Compose
  files run `flask console bootstrap_admin` for you, but the API image alone
  does not. Run it in the API container after `flask db upgrade`, once or on
  every start. With several replicas, set `REDIS_HOST` so that they take turns,
  and use the password printed last. Without Redis, run the command in one
  replica only.
- No account can open the administration page after an upgrade: run the same
  command once. It creates `admin` on an installation that already has users,
  too, and leaves their accounts unchanged. `admin` signs in with a password,
  so `LOGIN_METHODS_ENABLED` in `docker/.env` must include `password`, for
  example `phone,password`; after changing it, run `docker compose up -d` from
  the `docker` directory.
- To choose the password yourself, set `BOOTSTRAP_ADMIN_PASSWORD` before the
  first start, and keep it set until you have signed in; without it, the next
  start replaces your password with a random one. It needs 8 or more characters
  with a letter and a digit, and it is never printed. If the value breaks that
  rule, the application still starts but no `admin` account exists, and the API
  container log shows `bootstrap_admin: failed`. Correct the value in
  `docker/.env` and run `docker compose up -d` again from the `docker`
  directory; `docker restart` does not read the new value.

`UNIVERSAL_VERIFICATION_CODE` is a development-only shortcut. Leave it empty on
any instance that other people can reach, because anyone who knows it can sign
in as any account. The API accepts it only when `ENV` is a development or test
value such as `development`; an older API image accepts it in every
environment, as
[Upgrading: universal verification code](#upgrading-universal-verification-code)
explains.

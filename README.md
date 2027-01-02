<div align="center">
  <img src="assets/logo_en.png" width=256></img>
<p><strong>Write Once, Teach Personally</strong></p>

English | [Simplified Chinese](README_ZH-CN.md)

</div>
AI-Shifu is designed for creators, instructors, and training/education teams, offering a scalable one-on-one teaching agent. Provide your expertise and teaching intent once, AI-Shifu will expand it into complete, personalized learning experiences. It adapts in real time to each learner’s profile with tailored explanations, interactive probing, assessments, and a full feedback loop—amplifying both your efficiency and the learner’s experience.

Developed by the AI-Shifu Team and the Research Center of Intelligent Software Engineering at Harbin Institute of Technology.

# Core Capabilities

- **Personalized explanation engine** — Generates learning paths and tone based on learner background, goals, and level.
- **Interactive Q&A & probing** — Decomposes questions, asks clarifiers, and suggests next actions during sessions.
- **Rapid course assembly** — Author with high-level frameworks and intent; AI-Shifu elaborates into lessons, activities, and assessments.
- **Reduced production & delivery overhead** — Minimizes repetitive prep and support; every learner gets a dedicated “AI tutor.”
- **Multi-channel integration** — Embeddable in websites, course platforms, and enterprise training portals.

# Use Cases

- **Course creators** — Hand a single lesson framework to AI-Shifu; learners receive personalized explanations and real-time interaction.
- **Enterprise training** — Input training content once; employees get role- and background-specific learning paths.
- **Educators** — Provide a syllabus to generate personalized coaching content plus a Q&A assistant.

# Roadmap

- [ ] Writing AI agent for rapid script generation and maintenance
- [ ] Knowledge base
- [ ] Speech input and output

# Using AI-Shifu

## Platform

[AI-Shifu.com](https://ai-shifu.com) is an education platform powered by AI-Shifu. You can try it and learn the AI-guided courses developed by human experts.

## Self-hosting

> For source code installation, please refer to the [Installation Manual](INSTALL_MANUAL.md)

Make sure your machine has installed [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/).
The configuration installer also requires Python 3.10+ on Linux, macOS, or WSL.

### Quick Start (Docker)

```bash
git clone https://github.com/ai-shifu/ai-shifu.git
cd ai-shifu/docker

# Use Docker-ready defaults (matches bundled MySQL service; Redis is optional)
python3 ../scripts/prepare_env.py

# Edit .env: configure an LLM provider API key and set LLM_MODEL_1_ID
# to a text model ID served by that provider (required; no default).
# LLM_MODEL_1_NAME is optional; an empty name displays the model ID.

# Start all services
docker compose -f docker-compose.latest.yml up -d
```

Notes

- `LLM_MODEL_1_ID` is required to serve the API and Celery workers, and has no default. Flask migration commands can run without it. Configure optional model IDs for numbers 2-9; gaps are supported. All `LLM_MODEL_<number>_NAME` values are optional: omitted or blank names display the configured model ID. A name without a model ID does not enable an option. Historical selections automatically use model 1 when they do not reference a configured number; no data cleanup is needed.
- For an existing installation, follow [Upgrading to numbered models](INSTALL_MANUAL.md#upgrading-to-numbered-models) before starting the new images. This applies to latest, pinned-release and development Compose modes.
- On start, an installation without an administrator creates an `admin` account with a random password. The account is Admin and Creator and can open the bundled demo courses. Read the password with `docker logs ai-shifu-api` and change it from the account menu after signing in. Signing in, even as the first account, never grants the administrator role.
- `UNIVERSAL_VERIFICATION_CODE` is a development-only shortcut. It works only when `ENV` is a development or test value such as `development`; any other value, including the default `production`, ignores it. Existing installations that signed in with it must follow [Upgrading: universal verification code](INSTALL_MANUAL.md#upgrading-universal-verification-code).
- `docker-compose.latest.yml` pulls the freshest `:latest` images (or your own locally built `latest` tags). For a fresh pinned-release installation, use both `docker-compose.yml` and `docker-compose.secret-key.yml` as described below.
- The installer creates `.env` with a private random `SECRET_KEY` once. Keep and securely back up this file across restarts and upgrades; all backend containers and workers reuse it. Existing files are validated and never overwritten. See [key preservation and recovery](INSTALL_MANUAL.md#secret-key-preservation-and-recovery) before changing existing configuration.

### Using Docker Hub image (customize)

```bash
git clone https://github.com/ai-shifu/ai-shifu.git
cd ai-shifu/docker

# Create private configuration and generate SECRET_KEY automatically (Python 3 required)
python3 ../scripts/prepare_env.py

# Edit .env: a provider key and the model 1 binding are required:
# - The provider's LiteLLM API key: OPENAI_API_KEY / DASHSCOPE_API_KEY / ...
# - LLM_MODEL_1_NAME: optional display name; blank uses the configured model ID
# - LLM_MODEL_1_ID: a LiteLLM model ID such as openai/gpt-4o (no default)
# - SQLALCHEMY_DATABASE_URI: Defaults to docker MySQL service
# - REDIS_HOST: Optional; set to enable Redis caching/locks (leave empty to disable)
# - SECRET_KEY: Already generated and saved by the installer; preserve this value
# - UNIVERSAL_VERIFICATION_CODE: Development-only test code; ignored when ENV=production
# - Any other optional integrations

docker compose -f docker-compose.latest.yml up -d

# Alternative for a FRESH installation using pinned images (Compose 2.24.4+):
docker compose -f docker-compose.yml -f docker-compose.secret-key.yml up -d
```

### Development mode (dev_in_docker.sh)


```bash
git clone https://github.com/ai-shifu/ai-shifu.git
cd ai-shifu/docker

python3 ../scripts/prepare_env.py
# Edit .env: set your LLM API key(s) and map LLM_MODEL_1_ID
# to a text model ID available through the configured provider.
# Optionally set LLM_MODEL_1_NAME; blank uses the configured model ID.

./dev_in_docker.sh
```

`dev_in_docker.sh` builds the backend and frontend images from your local source tree and then launches `docker-compose.dev.yml` (hot reload + bind mounts). Use it whenever you need to iterate on code without managing Python/Node runtimes locally.

It stops before building when `.env` is absent. For a new installation, run
the configuration installer above; for an existing installation, restore the
original file from backup. Existing configuration continues through the usual
runtime validation. Configure the provider and model before starting services.

The script records the checkout's current commit before building the Web image,
so the user menu can show its source revision. Source archives without Git
metadata show only the package version.

To start the dev stack directly with Compose, run these commands from `docker/`:

```bash
git rev-parse HEAD > ../src/web/.app-build-sha 2>/dev/null || rm -f ../src/web/.app-build-sha
docker compose -f docker-compose.dev.yml up --build -d
```

Prepare the marker and rebuild each time you start from a different commit so
an existing dev image does not keep an older revision.

### Compose files

- `docker-compose.latest.yml`: tracks the `:latest` tags for `aishifu/ai-shifu-api` and `aishifu/ai-shifu-web`. Use this when you want the freshest container build (either from Docker Hub or after running your own `docker build ... -t aishifu/...:latest`).
- `docker-compose.yml`: pins each image to a specific release tag. Fresh installations must add `-f docker-compose.secret-key.yml` on every Compose command to use their generated key. Existing deployments keep their original command and effective key until a deliberate migration; see the installation manual.

GitHub Actions also publishes the API and Web images to
`ghcr.io/ai-shifu/ai-shifu-api` and `ghcr.io/ai-shifu/ai-shifu-web`.
See [image publication and GHCR usage](docs/references/docker-image-publication.md)
for automatic triggers, manual backfills and use with the existing Compose bundles.

### Access

After Docker starts:

1. Open `http://localhost:8080` in your browser to access the Web frontend (learner interface and authoring console)
2. On a fresh installation, sign in with password login as `admin`, using the password printed last by `docker logs ai-shifu-api` (`docker compose -f docker-compose.dev.yml logs ai-shifu-api-dev` for the development stack). Until the first sign-in, every start prints a new password. An installation that already has an administrator gets no `admin` account and no new password: sign in with your existing account instead
3. Change the generated password from the account menu; `admin` is already Admin and Creator

## Internationalization (i18n)

- Shared translations live in `src/i18n/<locale>/**/*.json` and are consumed by both the backend and the Web frontend.
- See the [consolidated i18n guide](docs/references/i18n.md) for the product-locale
  checklist, conventions, scripts, and CI checks.
- Supported frontend languages are declared in `src/i18n/locales.json`.

## Text-to-Speech (TTS)

For the `volcengine` provider, set `VOLCENGINE_TTS_API_KEY` to the API key
from your [Doubao Speech console project](https://docs.volcengine.com/docs/doubao-voice/console-guidance?lang=en).
The provider uses this key for WebSocket synthesis, including
`volcengine/seed-tts-2.0`, and for cloned voice verification. Enable the
models you use in that project and make sure its voice library contains any
cloned voices you use.

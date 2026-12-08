---
title: Docker image publication
status: canonical
owner_surface: repository
last_reviewed: 2026-11-17
---

# Docker image publication

GitHub Actions builds the public API and Web images from the repository root
using `src/api/Dockerfile` and `src/web/Dockerfile`. This path is independent
of the production CICD/Drone build and its deployment Dockerfiles.

## Frontend source revision

Before building Web, both the reusable native-image workflow and the runtime
harness write the checked-out `git rev-parse HEAD` to
`src/web/.app-build-sha`. Use the checkout's actual HEAD rather than the event's
SHA so release tags and PR merge checkouts retain the correct source identity.
The generated file is Git-ignored and remains included by Docker ignore rules.
The tested and published images use the same prepared source context.

Production CICD replaces the repository Dockerfiles, so its existing
`build_before` preparation must also generate the marker, after checkout and
before the Web image build:

```bash
git -C /drone/src rev-parse HEAD > /drone/src/src/web/.app-build-sha
```

Append that command without replacing plugin, Dockerfile or translation
preparation. The production Web Dockerfile's existing `COPY . .` includes the
marker before Next compiles the public version constants. Manual Docker builds
use the same marker preparation from the repository root. See the
[frontend configuration reference](../../src/web/src/config/ENVIRONMENT_CONFIG.md#frontend-build-identity).

## Destinations and permissions

Publishing callers enable GHCR at
`ghcr.io/<lowercase repository owner>/<image name>` and grant
`contents: read` plus `packages: write`. The GHCR publication job logs in with
the automatic repository `GITHUB_TOKEN`.

Docker Hub remains enabled when `DOCKERHUB_USER` and `DOCKERHUB_TOKEN` are
configured. Aliyun remains enabled when `ALIYUN_USER` and `ALIYUN_TOKEN` are
configured; its registry defaults to `registry.cn-beijing.aliyuncs.com` and
its public-image namespace remains `ai-shifu`. This is distinct from the
production CICD's `agix` namespace. Currently all three destinations are
intended for the AI-Shifu repository. Forks can publish to their own GHCR
namespace without the optional mirror credentials.

The image names default to `ai-shifu-api` and `ai-shifu-web`.
`AI_SHIFU_API_IMAGE_NAME` and `AI_SHIFU_WEB_IMAGE_NAME` repository variables
override those names consistently for latest, release and candidate builds.
The old `AI_SHIFU_COOK_WEB_IMAGE_NAME` variable is no longer read. Existing
`ai-shifu-cook-web` packages and historical tags are retained; new publications
use the Web name without also updating the old package.

Verify GHCR package visibility on first publication, even for public source
repositories. If a package is private, set its visibility to **Public** in
package settings before advertising anonymous pulls. An existing package must also
grant this repository Actions access. A successful authenticated push alone
does not establish anonymous availability. If Public is disabled in package
settings, an organization owner must review **Settings → Packages → Package
creation → Public**. That policy affects all members; obtain explicit authority
before changing it, even when only two packages need to be public. See GitHub's
[Container registry guidance](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).

## Triggers and backfills

| Entry point | Trigger | Tags | Publication |
| --- | --- | --- | --- |
| Build Latest Docker Images | Push to main, or manual Run workflow on main | `latest`, full commit SHA | GHCR and configured mirrors |
| Build and Deploy on Release | Published non-draft, non-prerelease release | Existing release tag rules | GHCR and configured mirrors |
| Critical Path Runtime Checks | Runtime-affecting pull request or manual dispatch | Local production AMD64 images | No login or push |
| Docker Packaging Checks | Pull request with packaging changes, affected services on native ARM64 | Local validation name | No login or push |
| Docker Packaging Checks | Ordinary manual dispatch, both services on AMD64 and ARM64 | Local validation name | No login or push |
| Docker Packaging Checks, publish-candidates=true | Explicit manual dispatch on the branch to test | `candidate-<run id>-<attempt>` | GHCR and configured mirrors |

`PUSH_LATEST_IMAGES=false` disables every registry push for latest builds,
including manual backfills. Manual latest dispatch on another branch is skipped
so a feature branch cannot overwrite `latest`. Candidate publication remains
available for testing that branch without moving normal tags.

To backfill the current main, open **Actions → Build Latest Docker Images →
Run workflow**, select **main**, and run it. This rebuilds both services for both
architectures and publishes the current main's SHA and latest tags. It does not
rebuild historical releases. For a failed existing release workflow, rerun that
original run so it retains its release event and tag. Expired image artifacts
require a full rerun. Do not create another release merely to backfill latest.

## PR-first release gates

`Prepare Release PR` accepts a final `vX.Y.Z` increase on main and creates only
`release/version-bump-<tag>`. Its version-file scope is the two npm manifests and
lock roots, the vendored engine version, and first-party pinned Compose images.
It does not create a formal tag, Release or deployment. AI/scripts must never
merge or enable auto-merge; a human reviews CI and manually merges into main.

`Prepare Merged Release Draft` runs on main pushes without changing latest or
production CICD/Drone configuration. It freezes the event SHA and compares the
primary Web version at `before` and `after`. No change or an initial absent
baseline skips. Invalid/decreasing versions, forced pushes, inconsistent npm /
engine / Compose versions, or missing exact merged-release-PR provenance fail.
The source must itself introduce the version increase; a batched push ending in
a later non-version commit is not silently substituted for the merge source.

The provenance guard requires a merged same-repository release branch targeting
main, an exact `merge_commit_sha`, no recorded `auto_merge`, and a non-bot merger.
It explicitly excludes the known `ai-shifu-bot` automation account even though
GitHub reports its type as `User`. **User metadata does not prove a physical
human**, and GitHub may clear auto-merge metadata after completion. Manual review
and repository branch/access policy remain necessary; these workflows do not
change settings or claim to fully attest a human action.

The draft helper pins the formal tag to that exact source (including peeled
annotated tags), never force-updates a tag, and creates a draft with explicit
`draft=true`, `prerelease=false`, and `make_latest=false`. Tag, target SHA, title,
source marker, source versions and pinned images must agree. It reads the exact
tag and Release back after writes. Same-source reruns retain human note edits;
public releases and conflicting targets fail closed without editing them.

Only the draft-writing step selects the existing `PAT_TOKEN` secret before
falling back to `GITHUB_TOKEN`; note lookups retain the repository token. The PAT
must have repository access plus the classic `workflow` scope, or fine-grained
Contents and Workflows write permissions plus Pull requests read permission for
this repository. GitHub requires workflow-write authorization when a frozen
target's workflow files differ from the current default branch, including a
delayed draft or retry after main changes a workflow. `GITHUB_TOKEN` cannot be
granted that authorization. The fallback therefore covers targets that do not
require workflow-write permission; it does not replace a correctly scoped PAT
for those delayed drafts. See GitHub's
[release API permission requirements](https://docs.github.com/en/rest/releases/releases#create-a-release).
Credential selection does not change the event, provenance, version or immutable
tag guards.

A human separately reviews and Publishes in GitHub. Before release-image builds,
the published-event guard rechecks the source, tag, metadata, versions and PR
provenance, then supplies an immutable source SHA to both reusable image jobs.
An invalid premature publication therefore cannot quietly publish mislabeled
images through this new workflow. Historical workflow runs/tags are not rewritten
or retroactively protected; investigate an existing mismatch rather than moving
its tag or merging an old PR to catch up.

For interrupted new drafts, rerun the original main-push workflow so its event
commit stays frozen. An exact-source tag with no draft is recoverable; a tag or
Release mismatch requires manual investigation. Ref and Release writes are not
an atomic transaction. If a retry returns 403/404 after main changes workflow
files, verify `PAT_TOKEN` has the workflow-write authorization described above,
then rerun that original event; do not switch its source to current main.
Never publish as part of retry/recovery. The preparation PR has a concise,
file-based manual handoff rather than a notes preview. Final product/MarkdownFlow
notes use the highest reachable lower final tag at the frozen candidate, not
later main tags.
Commitizen runs with `--start-rev` in a temporary local clone checked out at the
candidate, preserving breaking-change bodies and candidate-specific note
configuration without changing the caller's checkout or local edits. Each
rendered entry covers only its own change type, scope and complete subject;
sharing a PR number does not hide another omitted change.
Dependency lookups remain best-effort, with their existing registry-time window,
three-page scan and twenty-line detail limits. CI runs the local release tests
with mocked HTTP writes and real pinned Commitizen execution; it does not
perform real release operations as tests.

## Pull request validation

Every explicit packaging input declared by `scripts/select_docker_checks.py`
must trigger both the ARM64 packaging workflow and the AMD64 runtime harness.
Regression tests read both workflows' path filters, including exclusions, so
release-workflow edits cannot silently lose one architecture's build and smoke
coverage.

The runtime harness builds `src/api/Dockerfile` and `src/web/Dockerfile` once with
Docker Bake on the same AMD64 runner and loads both final production images into
that runner's Docker engine. It runs the production-image smoke checks against
those exact images, including their default commands, before starting Compose
with `up --no-build` and running the browser smoke tests. The browser tests reuse
the same images instead of rebuilding them with a separate harness Dockerfile.

Compose applies the API migration and demo-seeding command for the integrated
test stack. Web keeps its production command and user, sets `PORT=5000` to match
the shared nginx route, and reads translations from `/app/i18n`. The image smoke
checks cover default startup independently of the API command override.

Ordinary application code, shared i18n, and production Markdown changes receive
this production AMD64 build, startup, and browser validation. Packaging-related
changes additionally select the affected service's native ARM64 build and smoke
check in Docker Packaging Checks. These include Dockerfiles, runtime dependency
manifests and locks, production dependency checks, and Docker build workflows
and scripts; changes shared by both images select both services.

Ordinary manual packaging dispatch still validates both services on both
architectures. Candidate publication, latest builds, and release builds also
retain both native architectures for both services. An ordinary application
change can therefore first expose an ARM64-specific failure in the main build;
a passing AMD64 runtime harness does not establish ARM64 compatibility or
successful registry publication.

## Acceptance and consumer pulls

Publishing builds use native AMD64 and ARM64 runners. Each build exports one
Docker archive, loads it for production smoke tests, and verifies that the
archive manifest references the tested config digest. The workflow transfers the
tested archives and their digest records through Actions artifacts.

GHCR, Docker Hub, and Aliyun publish in independent jobs for each service.
Each configured job copies the same two image manifests and their layers by
digest using ORAS. It preflights those digests in its own repository, updates
the requested multi-platform tags, and inspects each tag. An unrecovered
registry failure remains visible in the workflow result. Sibling registry jobs
can complete and advance their tags, so published versions may differ until
the failed destination recovers.

Registry commands get up to three attempts with 2- and 4-second retry delays.
Aliyun gives each archive copy one attempt on its first runner. A failed copy
schedules one job on a fresh runner with two attempts per archive and the
same tested inputs. The archive copies use HTTP/1.1 and log layer progress.
The retry job publishes and verifies the tags after both copies succeed.
Each archive copy has a two-minute timeout per attempt. Login and manifest
commands have a 30-second timeout per attempt. Any subprocess still running
five seconds after timeout is killed. Each publication job has a 20-minute
limit, including setup and artifact downloads.

Use **Re-run failed jobs** to retry a destination with that run's native
artifacts. Before retrying a job that writes `latest`, check the service's
current tag in the affected registry. A retry publishes the original run's
digests. If a newer run already published `latest` there,
[backfill from current main](#triggers-and-backfills) to avoid rolling the tag
back. A retried candidate destination uses the new attempt suffix. The archives
expire after seven days.

After public visibility is configured, verify from a Docker client with no GHCR
credentials:

```bash
docker pull ghcr.io/ai-shifu/ai-shifu-api:latest
docker pull ghcr.io/ai-shifu/ai-shifu-web:latest
```

### Compose consumers

The latest Compose bundle uses `aishifu/ai-shifu-api:latest` and
`aishifu/ai-shifu-web:latest`. Prepare Release PR updates the pinned bundle
when advancing the release version. Historical tags remain available from
their original repositories.

A local Compose override can switch the API, both Celery roles, and Web to
GHCR. Use the current frontend service key, `ai-shifu-web`. If an older override
defines `ai-shifu-cook-web`, rename that key before upgrading. Compose treats a
key that still appears in an override as part of the project.

This example switches the Web image in the latest bundle. Set a matching release
tag when overriding the pinned bundle.

```yaml
services:
  ai-shifu-web:
    image: ghcr.io/ai-shifu/ai-shifu-web:latest
```

Save the override as `compose.ghcr.yaml`, then verify which image Compose
will use for the serving frontend before applying the configuration.

```bash
docker compose -f docker-compose.latest.yml -f compose.ghcr.yaml config --format json |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["ai-shifu-web"]["image"])'
```

Follow the [Compose upgrade instructions](../../INSTALL_MANUAL.md#upgrade-an-existing-compose-installation)
when applying the renamed service to an existing installation.

For historical releases use the retained `ai-shifu-cook-web` package. Use one
identical version for all four application services; do not mix release and
latest images.

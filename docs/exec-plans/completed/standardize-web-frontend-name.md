---
title: Standardize the Web frontend name
status: completed
owner_surface: repository
last_reviewed: 2026-12-05
---

# Standardize the Web frontend name

## Purpose / Big Picture

Use Web frontend for the Next.js application. Align the active Compose services,
local development image, and CI targets with the published Web image name.

## Progress

- [x] 2026-12-05 12:02 CST: Inventory the current names and legacy compatibility.
- [x] 2026-12-05 12:08 CST: Validated all Compose modes, the installation overlay, and the packaging and release regressions.

- [x] 2026-12-05 12:48 CST: Added gateway recreation, documented override migration, and covered both paths with upgrade tests.

## Surprises & Discoveries

The public image names are already current. The Compose services, Nginx
upstreams, local development image, and build targets still use an older name.

## Decision Log

- 2026-12-05 12:02 CST: Keep exact legacy identifiers where release history, older release
  tags, or retired path checks depend on them.

## Outcomes & Retrospective

The development, runtime harness, latest, and pinned configurations resolve to
the renamed frontend services. The release tests still accept older image names
when preparing historical releases.

## Context and Orientation

The frontend lives in [src/web](../../../src/web/README.md). Compose and Nginx
wire it into local development and self-hosted installations. The runtime
harness builds and starts the same named services. The published images are
defined in [Docker image publication](../../references/docker-image-publication.md).

## Plan of Work

Update current references together with their consumers and packaging tests.

## Concrete Steps

Align the development, runtime harness, latest, and pinned Compose variants.
Update Nginx upstreams, the local image build, and CI build and smoke steps.

## Validation and Acceptance

Render each Compose variant and verify service dependencies and image references.
Run the packaging, release, and document checks. The Docker packaging workflow
also upgrades a running gateway against a replacement frontend at a different
address. The installation tests render the old and migrated GHCR overrides.

## Idempotence and Recovery

Migrate local override keys and reapply the same Compose project with orphan
removal. The gateway label changes when the upstream name changes, so Compose
recreates Nginx during the upgrade. See the [installation manual](../../../INSTALL_MANUAL.md#upgrade-an-existing-compose-installation).

## Interfaces and Dependencies

Published image repositories, image tags, environment keys, ports, and paths
retain their current contracts.

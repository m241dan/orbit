---
type: plan
title: Habitat records requirements
status: in-progress
date: 2026-12-13
---

# Habitat records requirements

The requirements for step 4 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code; this record stands without the design. Nothing is built or run: this step names each repository's habitat, stores it, and tells frontends about it.

## Goal

Every repository Orbit works on will get a habitat: a container image built from the repository's own dev Dockerfile, proven when the repository's checks pass in it (design decisions 2, 7–9). This step adds where a repository says which Dockerfile is its habitat, a stored record of each repository's habitat, detection of the Dockerfile when a repository opens, and the protocol event and snapshot field that carry the record to frontends.

## Definition of done

With `[habitats] enabled = true`:
- Opening Orbit's own repository records and reports `state = "none"`, `source = "configured"`, `dockerfile_path = "deploy/Containerfile"`, `target = "toolchain"`.
- Opening a repository with only `uv.lock` records and reports `state = "none"` with no `dockerfile_path`.
- Snapshots of an attached session carry the workspace's habitat, and a change of the record is sent as `HabitatChanged`.

With it off, nothing is detected, stored or sent, and every existing test passes unchanged.

## The project's `[habitat]` table

1. `.orbit/config.toml` gains an optional `[habitat]` table: `dockerfile` (a path in the repository; default: `Containerfile`, then `Dockerfile`, at the root), `target` (a build stage; default: the last), `inputs` (more paths whose changes mean a rebuild, beside the built-in lockfile and tool-version patterns) and `allowed_hosts` (hosts a habitat's builds and runs may reach beyond the registries every repository may). Paths are relative with no `..`, as `[setup] watch` requires; hosts are plain host names. `verify` and `test_podman` join it in the steps that use them (5 and 11).
2. Orbit's own `.orbit/config.toml` gets `[habitat]` with `dockerfile = "deploy/Containerfile"`, `target = "toolchain"` and `allowed_hosts = ["cdn.playwright.dev"]`, the one host its setup downloads from beyond the public registries (Playwright's browsers).

## The habitat record

3. `HabitatRecord` (Domain, `orbit.agent.domain.habitats`) has the design's fields: `workspace_id`, `source` (`configured`, `repository` or `builder`), `dockerfile_path`, `target`, `base_digest`, `habitat_digest`, `slice_digest`, `inputs` (repository path to blob id), `verify` (verification steps), `allowed_hosts`, `state` (`none`, `building`, `proving`, `proven`, `broken`, `stale`), `built_at_commit`, `proven_at` and `last_failure`.
4. It's stored in a new table `habitats`, one row per workspace, with `habitat_proofs` (workspace id, digest, commit, started, finished, outcome, output) beside it for step 5, both in the next numbered migration. Purging a workspace deletes both, as it does every per-workspace table.

## Detection

5. When a workspace opens with `[habitats] enabled`, and it isn't read-only, Orbit finds its Dockerfile at the base commit with `find_dockerfile(files, configured)`: the configured `[habitat] dockerfile` when set, else a root `Containerfile`, else a root `Dockerfile`, each only if tracked at the base commit.
6. `source` is `configured` when `[habitat] dockerfile` is set, else `repository`; `builder` comes with step 6. Over a separate "nothing found" source: the design's three values cover it, as a repository with no Dockerfile is the repository's to fix.
7. A configured Dockerfile that isn't tracked at the base gives `state = "none"`, no `dockerfile_path`, and `last_failure` saying the configured file isn't in the repository at the base commit. Over `broken`: nothing was built, and `broken` means a build or proof failed.
8. The stored record is kept when its `source`, `dockerfile_path` and `target` match what detection finds, so later steps' digests and proofs survive a restart; otherwise it's replaced by a fresh `none` record. A failure reading the tree or the store leaves the record as it was, recorded on the workspace's telemetry, and the workspace opens anyway.

## On the wire

9. A new event `HabitatChanged` (`workspace_id`, `state`, `source`, `dockerfile_path`, `target`, `digest` (the slice digest), `proven_at`, `failure`), sent to the connections attached to that workspace whenever its record changes. A new `Snapshot` field `habitat`, the same model or `None`, carries the current record in every snapshot. Both are additive within `PROTOCOL_VERSION = 6`; the schema and the web app's generated types are regenerated. The design's `HabitatProgress`, `BuildHabitat` and `ConfirmHabitat` come with steps 5 and 6.
10. The TUI and the web app accept the event and ignore it for now; the web app's Trust zones tab is the web frontend's work, and `orbit habitat status` comes with step 5.

## How it will be built

1. Write this record.
2. Add the project's `[habitat]` table (`HabitatConfig` in `orbit.agent.domain.habitats`, `OrbitConfig.habitat`), its reference example, and Orbit's own table.
3. Add `HabitatRecord`, its states and sources, migration 21 with `habitats` and `habitat_proofs`, and the store's `habitat(workspace_id)` and `save_habitat(record)`.
4. Add `HabitatChanged` and `Snapshot.habitat`, regenerate the schema and web types, and accept the event in the TUI, the web app and `orbit overview`'s progress.
5. Detect the habitat when a workspace opens (`find_dockerfile`), store and publish it, and mark this record done.

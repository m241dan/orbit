---
type: concept
title: Habitat records
description: The record orbit keeps of each workspace's habitat, its fields, sources and states, how it's detected as the workspace opens, stored per workspace in the SQLite store with its proofs, and deleted when the workspace is purged.
covers:
  - src/orbit/agent/domain/habitats.py
  - src/orbit/agent/application/habitat_detection.py
  - src/orbit/agent/external/sqlite_habitats.py
---

# Habitat records

Orbit keeps one record of each workspace's habitat, the container image its agents' work will
run in, in the [SQLite store](../storage/sqlite-store.md). With habitats on, orbit detects it as
the workspace opens (see [Detection](#detection)) and tells frontends about it (see
[Habitats on the wire](../protocol/habitats.md)); nothing builds or proves it yet.

A record (`HabitatRecord`, in `orbit.agent.domain.habitats`) holds:

- `workspace_id`: the workspace it belongs to; there's one record per workspace.
- `source`: where its Dockerfile came from: `configured` (the project's
  [`[habitat]` table](../configuration/project-config.md#the-habitat)), `repository` (a root
  `Containerfile` or `Dockerfile`) or `builder` (the habitat builder).
- `dockerfile_path` and `target`: the Dockerfile in the repository, if one was found, and its
  build stage, none for the last.
- `base_digest`, `habitat_digest` and `slice_digest`: the digests of the base image, the habitat
  image and its slice, once built.
- `inputs`: the repository paths it was built from, each mapped to its blob id, so a change to
  one means a rebuild.
- `verify`: the verification steps that prove it.
- `allowed_hosts`: the hosts its builds and runs may reach beyond the public registries.
- `state`: `none` (not built), `building`, `proving`, `proven` (the checks passed in it),
  `broken` (a build or proof failed) or `stale` (proven before its inputs changed).
- `built_at_commit`, `proven_at` and `last_failure`: the commit it was built at, when it was
  last proven, and why it last failed.

A fresh record (`start_habitat`) is `none`, with no digests, inputs, steps or proofs.

The store keeps each record in a row of the `habitats` table, its inputs, steps and hosts as
JSON and `proven_at` as a UTC time; saving a workspace's record replaces the one it had.
A workspace's store saves only that workspace's record: one whose `workspace_id` names another
workspace is refused, with nothing written. A row
that can't be read as a record fails the read rather than passing a wrong record on. Beside it,
`habitat_proofs` will hold the proofs of a workspace's habitats, numbered in each workspace: the
digest proven, the commit, when the proof started and finished, its outcome and its output.
Purging a workspace (see [Forgetting a workspace](../storage/forgetting.md)) deletes its record
and its proofs with its other records.

## Detection

With `[habitats] enabled = true` in your user config, orbit detects a workspace's habitat as it
opens, in the background, so opening never waits for it or fails because of it. A read-only
orbit, one whose repository another orbit owns, detects nothing: the record is the owner's to
keep. Once it takes the repository over (see
[Read-only orbits](../protocol/read-only-orbits.md#taking-the-repository-over)), it detects the
habitat then, as it would have on opening; declining detects nothing. Each orbit detects it at
most once while it runs. With habitats off, nothing is detected, saved or sent, and Snapshots carry no habitat.

Detection reads the files git tracks at the base commit (none outside a git repository) and finds
the Dockerfile with `find_dockerfile`:

1. the project's `[habitat] dockerfile`, when set, if it's tracked;
2. else a root `Containerfile`, if tracked;
3. else a root `Dockerfile`, if tracked.

Names match exactly, at the root only: a `sub/Dockerfile` isn't found. A configured Dockerfile
never falls back to the root ones.

`detect_habitat` then decides the record. Its `source` is `configured` when `[habitat]
dockerfile` is set, else `repository`, and its `target` and `allowed_hosts` come from the
`[habitat]` table. A configured Dockerfile that isn't tracked gives no `dockerfile_path` and
`last_failure` "The configured habitat Dockerfile <path> isn't in the repository at the base
commit."; the state stays `none`, as nothing was built. The stored record is kept as it is when
its `source`, `dockerfile_path` and `target` match what was found, so its digests and proofs
survive a restart; otherwise a fresh `none` record replaces it.

A record that changed is saved and sent to the workspace's connections as `HabitatChanged`; one
kept as it was sends nothing. The workflow, `HabitatDetection` in
`orbit.agent.application.habitat_detection`, owns the workspace's current habitat, which every
Snapshot carries. When git can't list the files, or the store can't read or save the record, the
record is left as it was: the current habitat is the stored one, or none if it couldn't be read.
The failure is recorded on the detection's span, `orbit.habitat.detection` (see
[Spans](../telemetry/spans.md)), and the workspace opens anyway.

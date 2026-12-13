---
type: concept
title: Habitat records
description: The record orbit keeps of each workspace's habitat, its fields, sources and states, stored per workspace in the SQLite store with its proofs, and deleted when the workspace is purged.
covers:
  - src/orbit/agent/domain/habitats.py
  - src/orbit/agent/external/sqlite_habitats.py
---

# Habitat records

Orbit keeps one record of each workspace's habitat, the container image its agents' work will
run in, in the [SQLite store](../storage/sqlite-store.md). Nothing reads or writes it yet: the
steps of the [habitat records plan](../plans/00076-feature-habitat-records.md) that detect a
repository's Dockerfile and tell frontends about it come next.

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

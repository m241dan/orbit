---
type: concept
title: Habitat records
description: The record orbit keeps of each workspace's habitat, its fields, sources and states, its inputs and when they're stale, the steps that prove it, its transitions, how it's detected as the workspace opens, stored per workspace in the SQLite store with its proofs and the images proven for a task's own recipe, how work's image is chosen from its recipe, taken by the record as the recipe lands and deleted when its task ends without it, and deleted when the workspace is purged.
covers:
  - src/orbit/agent/domain/habitats.py
  - src/orbit/agent/domain/habitat_inputs.py
  - src/orbit/agent/domain/habitat_proofs.py
  - src/orbit/agent/application/habitat_detection.py
  - src/orbit/agent/external/sqlite_habitats.py
  - src/orbit/agent/domain/recipes.py
  - src/orbit/agent/application/recipe_images.py
  - src/orbit/agent/external/sqlite_recipe_images.py
  - src/orbit/agent/application/recipe_landings.py
---

# Habitat records

Orbit keeps one record of each workspace's habitat, the container image its agents' work will
run in, in the [SQLite store](../storage/sqlite-store.md). Orbit detects it as
the workspace opens (see [Detection](#detection)) and tells frontends about it (see
[Habitats on the wire](../protocol/habitats.md)), then builds and proves it as
[Building and proving habitats](building.md) says.

A record (`HabitatRecord`, in `orbit.agent.domain.habitats`) holds:

- `workspace_id`: the workspace it belongs to; there's one record per workspace.
- `source`: where its Dockerfile came from: `configured` (the project's
  [`[habitat]` table](../configuration/project-config.md#the-habitat)), `repository` (a root
  `Containerfile` or `Dockerfile`) or `builder` (the habitat builder).
- `dockerfile_path` and `target`: the Dockerfile in the repository, if one was found, and its
  build stage, none for the last.
- `base_digest`, `habitat_digest` and `slice_digest`: the digests of the base image, the habitat
  image and its slice, once built. `find_proven_slice` gives the slice a record was last proven
  on, kept while it's rebuilt, broken or stale, or none: what runs start from and what steps run
  from, so a role's work is refused exactly when its steps are.
- `inputs`: the repository paths it was built from, each mapped to its blob id, so a change to
  one means a rebuild.
- `verify`: the verification steps the owner confirmed for it (see
  [Confirmation](builder.md#confirmation)), which prove it while the repository configures no
  task checks.
- `allowed_hosts`: the hosts its builds and runs may reach beyond the public registries.
- `state`: `none` (not built), `building`, `proving`, `proven` (the checks passed in it),
  `broken` (a build or proof failed) or `stale` (proven before its inputs changed).
- `built_at_commit`, `proven_at` and `last_failure`: the commit it was built at, when it was
  last proven, and why it last failed.

A fresh record (`start_habitat`) is `none`, with no digests, inputs, steps or proofs.

## Inputs and staleness

A habitat's inputs (`find_habitat_inputs`) are the files tracked at the base commit that are:

- its Dockerfile, and the `.dockerignore` at the root and beside the Dockerfile;
- the `[habitat] inputs` and `[setup] watch` paths;
- any file, at any depth, named one of `HABITAT_INPUT_NAMES` or `requirements*.txt`: `uv.lock`,
  `poetry.lock`, `Pipfile.lock`, `requirements*.txt`, `package-lock.json`, `yarn.lock`,
  `pnpm-lock.yaml`, `Cargo.lock`, `go.sum`, `Gemfile.lock`, `composer.lock`, `.tool-versions`,
  `mise.toml`, `rust-toolchain`, `rust-toolchain.toml`, `.python-version`, `.nvmrc`,
  `Containerfile` and `Dockerfile`. Only the file's name is compared, so `uv.lock.bak` or
  `Dockerfile.dev` isn't one.

The configured paths, the Dockerfile's included, are normalized before they're compared, so
`./tools/x.sh` or `tools//x.sh` names the tracked file `tools/x.sh`; the inputs are kept by their
git paths.

`can_change_habitat_inputs` applies the same rule to the paths a landing changed, tracked or not:
when none of them could be an input, the inputs are as they were before the landing, and the
rebuild check lists nothing (see
[Rebuilds after a landing](building.md#rebuilds-after-a-landing)).

A proven record keeps each input's blob id. `find_stale_inputs` compares the inputs' blob ids
at a new base with a baseline and gives the paths, sorted, that differ, inputs added or removed
included; any such path means the habitat has gone stale. `choose_input_baseline` picks the
baseline: the record's own inputs while it's `proven` or `stale`, else the inputs before the
landing, as a broken, never built or mid-build habitat isn't running on its record's inputs.

## Proof steps

A habitat is proven by running `[setup]`'s command, as the step `setup`, then the task checks
(the steps in no set), as `choose_proof_steps` gives them; while the repository configures no
task checks, the record's confirmed `verify` steps take their place, after `setup` as usual.
With neither there is nothing to prove it with, and it says "No task checks are configured to
prove this habitat; add verification steps to .orbit/config.toml."

## Transitions

Each change of state is a pure function of the record and what happened:

- `start_building`: `building`; `start_proving`: `proving`.
- `prove`: `proven`, with the build's habitat and slice digests, the commit it was built at,
  its inputs' blob ids, the confirmed `verify` steps it was proven with and `proven_at`, and
  no `last_failure`.
- `break_habitat`: `broken`, with `last_failure`, cut to its last 4,000 characters
  (`MAX_LAST_FAILURE_CHARACTERS`) behind a `… ` marker when longer.
- `mark_stale`: `stale`.

All but `prove` keep the digests of the last proven build, so they stand until a rebuild is
proven. When a workspace opens, `is_built_on_open` says to build and prove a habitat that
has a Dockerfile and is `none`, `stale`, or `building` or `proving` (left so by a stopped
orbit); a `broken` one waits for a change of its inputs or a rebuild asked for. The habitat
builder applies them (see [Building and proving habitats](building.md)).

The store keeps each record in a row of the `habitats` table, its inputs, steps and hosts as
JSON and `proven_at` as a UTC time; saving a workspace's record replaces the one it had.
A workspace's store saves only that workspace's record: one whose `workspace_id` names another
workspace is refused, with nothing written. A row
that can't be read as a record fails the read rather than passing a wrong record on. Beside it,
`habitat_proofs` holds the proofs of a workspace's habitats, numbered in each workspace
(`save_habitat_proof` gives the next number): the slice digest proven, the commit, when the
proof started and finished, its outcome (`passed` or `failed`) and its output, cut as
`last_failure` is (`end_proof`). Only the newest 20 (`PROOFS_KEPT`) of a workspace's proofs are
kept: storing one more deletes the oldest in the same transaction, and the numbers carry on from
the highest given, never reused.
Purging a workspace (see [Forgetting a workspace](../storage/forgetting.md)) deletes its record,
its proofs and its recipe images with its other records.

## Recipe images

In a workspace `[habitats] pod_commands` lists, a proposal the forge smith made for a coder's
need isn't landed (see [Habitat needs](needs.md#a-recipe-proven-for-the-coder)): its image is
kept as a `RecipeImage` (in `orbit.agent.domain.recipes`) under the recipe's own files, and the
repository's record stays as it was. A recipe (`Recipe`, read by `read_recipe` from a tree's
files at the paths `list_recipe_paths` names) is the Dockerfile detection finds there and its
text, the root `.dockerignore`'s text, and `[habitat]`'s `dockerfile`, `target` and `inputs`
(`RECIPE_KEYS`), the keys a proposal may set; `name_recipe` names it by a hash of those, the
texts' ends stripped, so other files and other config keys never change it. A `RecipeImage`
holds the recipe's name, the habitat and slice digests, the allowed hosts, the id of the proof
that passed (`ProvenBuild.proof_id`, from `save_habitat_proof`), the session and task that asked,
the recipe's files as the proposal wrote them over the base, a path mapped to null deleted, the
name of the base's recipe it was proven over (`base_recipe`), and the Dockerfile path, target and
confirmed `verify` steps (the proof's `ProvenBuild.verify`) the record takes when it lands; an
image kept before images kept their steps has none, and lands with the record's own `verify`.

The store keeps them in the `recipe_images` table (migration 44, which changes no other table or
row, and migration 45, which adds `base_recipe`, empty for a row kept before it, as no base's
recipe is named so, and `dockerfile_path` and `target`, and migration 52, which adds `verify`,
null for a row kept before it): one row per workspace and recipe name, the hosts, files and
`verify` steps as JSON, the steps encoded as the habitat record's are; `save_recipe_image` replaces a recipe's row as the newest,
`delete_recipe_images` deletes those of the recipes named, and `list_recipe_images` reads a
workspace's, oldest first, a row that can't be read failing the read. `RecipeImages` (in
`orbit.agent.application.recipe_images`) owns them for the workspace: read as the workspace
opens, after detection, or on the first ask before that (a failed read is recorded on the span
and tried again on the next ask), and kept there as each is proven. Image removal keeps every
recipe image's digests (`choose_kept_images`), and removes nothing while they can't be read.

`choose_work_image` picks the slice of a piece of work from its recipe: the repository's proven
slice while the work's recipe is the one it shares with the base, else the newest image proven
for that recipe; a recipe that differs and has none is refused, `Orbit has proven no habitat for
the recipe this work carries: …; ask for what you need with needs_habitat …` (`UNPROVEN_RECIPE`).
In a listed workspace `WorkRecipes` reads the work's recipe from its checkout, the files it
changed since the commit it shares with the base (`Checkouts.read_files` for its config, which
syncs the mirror, then `Checkouts.read_files_since` that commit for the paths the config names,
so one read is one fetch) and the rest as that commit has them, and compares it with the recipe that same commit has, never the base tip's: so
work that didn't change its recipe runs on the repository's slice even after the base's
Dockerfile, `.dockerignore` or `[habitat]` keys moved past it, on a first run, a fix or a recheck
after a rebase alike, as each reads the commit its checkout shares with the base then. Work that
changed its recipe needs that recipe's image either way. `StepImages.choose_work_image` and
`choose_work_check_image` use it; a read that fails refuses the image saying why. Elsewhere they
choose as `choose_image` does.

`RecipeLandings` (in `orbit.agent.application.recipe_landings`) lands them with their work (see
[Landing the recipe](needs.md#landing-the-recipe)). After every landing in a listed workspace,
and whenever it checks ended tasks, it takes the image proven for the recipe the base now has,
any session's (`find_landed_image`), as the repository's: the record proven with it
(`take_recipe_image`) when the image tells the record something it lacks (`is_new_to_record`):
another slice, verify steps confirmed with it other than the record's, or other allowed hosts. An
image kept with a confirmation whose slice equalled the record's is still taken for its steps,
while one kept without steps and with the record's slice and hosts isn't. Then the image is
deleted, then the images
no one holds removed (`HabitatBuilder.remove_superseded`). Each step comes after the one that can
fail before it, so a record that couldn't be saved keeps the image for the next try, and an image
that couldn't be deleted is only deleted next time.

An image whose task ended without its recipe landing is deleted with its images: the workspace
host checks the open session's images (`list_ended_images`) on every change to the task board or
the habitat wait, as
the session opens or is switched to, and once the images are read as the workspace opens. A task
is live while it's on the board unsettled, or while the work lane holds its finished work
(`WorkLane.held_tasks`: waiting under a merge hold, or parked for its pair), or while the
session's habitat wait names it, as a rerun cancelled or ended in error keeps it to run again on
its work (see [Habitat needs](needs.md#the-rerun)), and so is every task
up a live task's chain of fixes to its root (`list_recipe_carriers`), since a fix carries its
root's recipe, those removed from the board included: removing a task records it in the
`fixes_removed` of each task fixing it, with the removed tasks it recorded itself, as those
tasks go on to fix what it fixed (`TaskBoard.remove`), so a fix still running on a removed root's
or middle task's work keeps that task's image until it settles; any other task's
image, given up, cancelled, removed, refused or landed, goes, once the one named for the base's
recipe, if any, is taken; a take that fails stops the check before it deletes anything. One check
runs at a time, in the background (`Background`
`recipe cleanup`); a change while it runs checks again once it ends. Another session's images
are left to it, and a read-only or closing orbit deletes nothing. A failure is recorded on the span, and
the next check tries again. A run holding one of the images keeps it until it ends, as
`choose_kept_images` keeps every image a run holds.

## Detection

Orbit detects a workspace's habitat as it
opens, in the background, so opening never waits for it or fails because of it. A read-only
orbit, one whose repository another orbit owns, detects nothing: the record is the owner's to
keep. Once it takes the repository over (see
[Read-only orbits](../protocol/read-only-orbits.md#taking-the-repository-over)), it detects the
habitat then, as it would have on opening; declining detects nothing. Each orbit detects it at
most once while it runs: its first detection is not started, detecting, or detected, however it
ended, and until it starts, work is judged ready whatever the record.

Detection reads the files git tracks at the base commit (none outside a git repository) and finds
the Dockerfile with `find_dockerfile`:

1. the project's `[habitat] dockerfile`, when set, if it's tracked, normalized as the inputs are
   (`./deploy//Dockerfile` finds `deploy/Dockerfile`) and kept by its git path;
2. else a root `Containerfile`, if tracked;
3. else a root `Dockerfile`, if tracked.

Names match exactly, at the root only: a `sub/Dockerfile` isn't found. A configured Dockerfile
never falls back to the root ones.

`detect_habitat` then decides the record. Its `source` is `configured` when `[habitat]
dockerfile` is set, else `repository`, and its `target` and `allowed_hosts` come from the
`[habitat]` table. A configured Dockerfile that isn't tracked gives no `dockerfile_path` and
`last_failure` "The configured habitat Dockerfile <path> isn't in the repository at the base
commit.", naming the path as configured, unnormalized; the state stays `none`, as nothing was built. The stored record is kept as it is when
its `source`, `dockerfile_path` and `target` match what was found, so its digests and proofs
survive a restart, but for the hosts the `[habitat]` table adds to `allowed_hosts`, which join its
own, so hosts you add to the project's config by hand count the next time orbit opens it; a `builder` record is kept when its `dockerfile_path` and `target` match,
whatever source detection names, since a proposal only lands with config that finds them (see
[The habitat builder](builder.md#how-a-proposal-is-taken)). Otherwise a fresh `none` record
replaces it.

A record that changed is saved and sent to the workspace's connections as `HabitatChanged`; one
kept as it was sends nothing. The workflow, `HabitatDetection` in
`orbit.agent.application.habitat_detection`, owns the workspace's current habitat, which every
Snapshot carries. When git can't list the files, or the store can't read or save the record, the
record is left as it was: the current habitat is the stored one, or none if it couldn't be read.
The failure is recorded on the detection's span, `orbit.habitat.detection` (see
[Spans](../telemetry/spans.md)), and the workspace opens anyway.

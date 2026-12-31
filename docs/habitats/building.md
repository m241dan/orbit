---
type: concept
title: Building and proving habitats
description: How orbit builds a workspace's habitat image through the runner from a checkout at the base, adds the agent slice, proves it by running setup and the task checks in fresh containers holding a check slot, records the proof, rebuilds it as a landing changes its inputs, and does the job the startup check once did.
covers:
  - src/orbit/agent/application/habitat_builder.py
  - src/orbit/agent/application/habitat_checkouts.py
  - src/orbit/agent/application/fresh_checkouts.py
  - src/orbit/agent/application/cleanups.py
  - src/orbit/agent/application/held_images.py
  - src/orbit/agent/application/run_site.py
  - src/orbit/agent/application/container_steps.py
  - src/orbit/agent/application/habitat_rebuilds.py
  - src/orbit/agent/domain/build_progress.py
  - src/orbit/agent/domain/habitats.py
  - src/orbit/agent/domain/habitat_inputs.py
  - src/orbit/agent/domain/habitat_proofs.py
  - src/orbit/agent/application/workspace_host.py
---

# Building and proving habitats

Habitats are always on (see [Habitat settings](settings.md)), and each workspace whose agents work
in a git repository has one `HabitatBuilder` (`orbit.agent.application.habitat_builder`), the
single owner of its habitat's builds. A build makes the habitat image, adds the agent slice onto
it, and proves the result by running the repository's own checks in it; the record (see
[Habitat records](records.md)) goes `building`, `proving`, then `proven` or `broken`, each saved
and sent as `HabitatChanged`.

## When it builds

As a workspace opens, once its habitat is detected (see [Detection](records.md#detection)), a
habitat that has a Dockerfile and is `none`, `stale`, or `building` or `proving` (left so by a
stopped orbit) is built and proven in the background, as `is_built_on_open` says. A `broken` or
`proven` one isn't. The builder's `open` detects the habitat and starts that build; the host only
starts `open` and closes the builder. A read-only orbit builds nothing, as it detects nothing.
Closing the workspace closes the builder, cancelling its build and starting none after.

Every build starts the same way, through the builder's `start`: it runs the build in the
background, with no span current, or, while one runs or was just started, queues it behind that
one, at most one queued and the newest reason winning. The build coroutine itself is private to
the builder, and its `activity` is derived from its background task alone: `building` from the
moment `start` runs it, before its task first runs, and `idle` once the background is quiet.

After each landing that moves the base, the habitat is checked for inputs that changed, and
rebuilt if any did (see [Rebuilds after a landing](#rebuilds-after-a-landing)).

The owner can ask for a build at any time with `BuildHabitat` (see
[Habitats on the wire](../protocol/habitats.md#buildhabitat)), as `orbit habitat build` sends it
(see [The habitat commands](commands.md)): the host's `build_habitat` starts it in the background
through the builder's `start`, for the reason `asked by the owner` (`ASKED`), whatever the
habitat's state.

One build runs per workspace at a time: asking for another while one runs is refused, saying
"This habitat is already being built.", and a habitat without a Dockerfile is refused with "This
repository has no habitat Dockerfile yet." The domain's `check_build` makes every one of those
decisions, in this order: a build running, then no record or no Dockerfile in it. It takes the
habitat record the builder detected, or `None` when there is none or no builder, and whether a
build runs, and returns the record to build or a `BuildBlocked` holding its `HabitatRefusal`,
which `refuse_build` codes and words as `orbit.protocol.habitats` does; without a builder the
host passes `None`, so it's refused as having no Dockerfile. The host only gathers the record
and asks once, refusing on its own only once closing. Each phase's name is the domain's
too. A build that fails
never stops the workspace opening.

## Building and the slice

The build context is a checkout made from the workspace's mirror at the base commit (see
[Mirrors and checkouts](mirrors.md)), named `build-<n>`; a checkout of that name left by an
earlier orbit is dropped first. The builder and its proposals make their checkouts through one
`NumberedCheckouts` per workspace (in `orbit.agent.application.habitat_checkouts`), which numbers
every kind, `build`, `proof` and `proposal`, from one count, so no two checkouts made in one
orbit share a name, and drops each the same way, as below. Every fresh checkout, a run's
mounts and a container step's included, is made through one `make_fresh_checkout` (in
`orbit.agent.application.fresh_checkouts`), which drops the checkout left under its name first;
the builder's, its proposals' and a container step's are entered through one
`enter_fresh_checkout` beside it, which makes the checkout so and drops it as the work in it
ends, through `clean_up` (in `orbit.agent.application.cleanups`), as below. The runner builds the record's Dockerfile, relative to the
checkout, up to its `target`, labelled `orbit.workspace=<workspace-id>` (see
[The runner](runner.md)). The checkout is dropped as the build ends, however it ends.

The runner then adds the agent slice from `[habitats] tools_image` onto the image built. The ids
of the two images become the record's `habitat_digest` and `slice_digest` once proven;
`base_digest` stays empty for now.

Once a build ends, its record saved, proven or broken, the builder asks the runner to remove the
workspace's images but those kept (`remove_images`, see [The runner](runner.md#the-wire)): the
record's `habitat_digest` and `slice_digest`, which are those it was last proven on while a
rebuild is broken or stale, as runs keep starting from that slice; every bootstrap slice
built so far; every digest a run holds now; and both digests of every image proven for a task's
own recipe (see [Recipe images](records.md#recipe-images)), as `choose_kept_images` (in
`orbit.agent.domain.run_images`) says. While the recipe images can't be read, nothing is
removed, the failure recorded on the span as an `orbit.habitat.cleanup_failed` event. So a proven rebuild removes the images before it, and a
broken one its own. The same removal runs once a recipe image is taken by the record or deleted
as its task ended (see [Recipe images](records.md#recipe-images)), so the repository's image
before a landed recipe, and a dropped recipe's images, go once no run holds them.

A run holds the digest it starts from for as long as it lasts, as it starts a fresh container
from it step after step and between two steps no container keeps it in use: a task's run holds
its slice from its start until it ends, a check with no image of its own the slice
`Verifier.check` chooses once for all its steps until the check ends, a landing's recheck after
its rebase the image `choose_work_image` reads from the work's own recipe then, for all its
steps, a named set's run for its whole run, and a turn its
image from its choice, before the awaits that start its container, until the container is
removed; each releases it however it ends, cancellation included. `HeldImages` (in
`orbit.agent.application.held_images`) is the workspace's one owner of what runs hold: the
`held` of its `RunSite` (in `orbit.agent.application.run_site`), which `WorkspaceHost` builds
once, with its runtime, and gives its desk's contained turns, the
`ContainerSite` of its step images and the builder's `BuilderSite`, whose removal keeps what it
holds. The same `RunSite` carries the runtime they start their containers through, the
`[habitats]` memory sizes as one `MemorySizes` (`find_memory_sizes`, read only there: a check's
`memory_mb`, and the `agent_memory_mb` and `reader_memory_mb` a turn's level chooses between) and
the orbit's id each container is labelled with, so a turn's, a check's, a named set's and a
proof's containers agree on them, and the workspace's `RunAddresses`, where `enter_container` notes each of those
containers' addresses while it runs ([The gateway](gateway.md)). `StepImages.hold_image` holds a run's `DigestSteps`, and nothing for steps
refused. A superseded image left because a run held it is removed by the next
removal after the run releases it, at the next build's or proposal's end. A proposal's build that ends
without landing has its images removed the same way, unless a build runs, whose end removes
them. The runner passes over an image a container uses and those a kept one is built on. The
removal runs as a cleanup: a failure is recorded on the span as `orbit.habitat.cleanup_failed`, and
the build's outcome stands.

Purging a workspace, with `orbit db forget` or a server's `purge`, removes the rest: once its
records are deleted, `erase` asks the runner to remove all its images, keeping none, through
`clean_up` too, so a runner that's down or a failed removal never fails or reverses the purge
(see [Forgetting a workspace](../storage/forgetting.md)). Removing a workspace without purging
it leaves its images.

## The proof

The proof runs on the slice image, the one runs will use. Holding its containers' memory and then
one check slot for its whole run, at the background seat named sets use (see
[Verification steps](../verification/steps.md)), it makes a checkout at the base, named `proof-<n>`,
then runs the steps `choose_proof_steps` gives (see [Proof steps](records.md#proof-steps)),
each in a fresh container of its own:

- `setup` mounts the checkout writable, so what it installs, such as a `.venv` or
  `node_modules`, stays for the checks;
- each task check mounts it as an overlay, so no check sees another's writes.

Every container mounts the checkout, as the bullets above say, and the mirror, read-only, each
at its own path, as the checkout's alternates need the mirror; runs as the mapped user, as a verification step does, so files
setup writes stay orbit's and a check that relies on file permissions passes as it will later; joins the workspace's run
network; and gets only the image's own environment, `NO_COLOR=1` and the variables sending its
traffic through the gateway's proxy, never orbit's (see
[Network modes](network.md#through-the-proxy)). When the project sets `[habitat] check_tmp_mb`,
each container has an in-memory `/tmp` of that size (`choose_tmp_size`), and when it sets
`[habitat] test_podman`, each asks for the test Podman (`choose_test_access`), as verification's
check containers do (see [The test Podman](runner.md#the-test-podman) and
[An in-memory /tmp](runner.md#an-in-memory-tmp)). The build itself runs on the run network too,
with those variables as build arguments. Each step runs through
the step runner in a `ContainerPlace`, in the checkout, through `run_step_in_container` (in
`orbit.agent.application.container_steps`), the helper verification's steps share (see [Verification steps](../verification/steps.md#in-the-habitat)); the proof's
container that can't start still fails the phase as `Proof failed:`. The proof stops at the
first step that fails. Every container is stopped as its step ends, and the checkout dropped as the proof ends,
however they end, a cancellation included; a proof cancelled while a step's container starts
waits for the start and stops the container started.

A container that won't stop, or a checkout that won't drop, never changes how the build comes
out: the cleanup is still waited out, a cancellation included, and its runtime's or git's error
is recorded on the build's span as an `orbit.habitat.cleanup_failed` event, with that error as
its `error` attribute, rather than breaking the habitat or hiding the step's own failure.

With no task checks, the record's confirmed `verify` steps prove it in their place; with none
of those either, the habitat breaks with "No task checks are configured to prove this habitat;
add verification steps to .orbit/config.toml.", and no container starts.

## What's recorded

Each proof is stored in the store's `habitat_proofs` table, numbered in its workspace: the slice
digest, the commit, when it started and finished, `passed` or `failed`, and why it failed, cut as
`last_failure` is. Only the newest 20 (`PROOFS_KEPT`) of a workspace's proofs are kept, the
oldest dropped as each is stored. On success the record is `proven`, with the new digests, `built_at_commit`
the base, `inputs` the blob ids of the habitat's inputs at the base (see
[Inputs and staleness](records.md#inputs-and-staleness)), `verify` the confirmed steps it kept,
`proven_at`, and no `last_failure`.

The builder, at proof time, and the rebuilds after a landing read the inputs the same way,
through `read_habitat_inputs` (`orbit.agent.application.habitat_detection`), each passing the
Dockerfile path it holds: one listing of the tree at the commit (`CoderTree.read_blob_ids`, a
single `git ls-tree -r --full-tree -z`) gives every tracked file's blob id, and
`find_habitat_inputs` picks the inputs from those paths, matched exactly, never as pathspecs. So
a habitat just proven isn't found stale by the next landing for reading its inputs differently.

On failure the record is `broken`, keeping the digests of its last proven build, with
`last_failure` naming what failed and holding the end of its output: `Build failed:` or
`Slice failed:` and the runtime's message, such as a runner that doesn't answer at its socket, or
git's; `Proof failed:` and the runtime's or git's message when a proof container or checkout
can't be made; or `<step> failed:` and the step's output. A build or slice that fails stores no proof, as
none ran.

A store that can't save the record or the proof ends the build, the failure recorded on its span:
the stored record stays as last saved, while the record the workspace holds goes `broken`, its
`last_failure` `The habitat's build couldn't be saved: ` and the store's error
(`word_save_failure`), and is published unsaved, so whoever follows the build, such as
`orbit habitat build`, sees it end. It holds until the next change, or until the workspace opens
again and reads the stored one.

Each build is one span, `orbit.habitat.build`, starting its own trace (see
[Spans](../telemetry/spans.md)).

## Progress

Each phase's output goes to the workspace's connections as `HabitatProgress` lines, `build`,
`slice` or `prove` (see [Habitats on the wire](../protocol/habitats.md)): the build's and the
slice's lines as the runner streams them, and for each proof step a `Running <step>` line, then
its output once it ends. At most one line goes out each 500 ms (`PROGRESS_INTERVAL`, in
`orbit.agent.domain.build_progress`), the latest held back meanwhile in place of the one before.
A line held back is sent once 500 ms have passed since the last went out, unless a newer line or
the phase's end beats it, so a `Running <step>` line or a build's last line before it works
quietly goes out while the step or build still runs; the builder's timer for it waits through
`BuilderParts.sleep`, and is stopped and awaited as each phase and the build end, cancellation
included. The line held back as a phase ends, its last, is always sent.

## Rebuilds after a landing

`HabitatRebuilds` (`orbit.agent.application.habitat_rebuilds`) hears of every landing the work
lane makes, a task's own or work waiting under a hold that lands stacked. When the habitat
has a Dockerfile, it notes the base's commit before the landing; if the
base moved, it asks git for the files the landing changed (`CoderTree.changed_files` from the
commit before to the new base). When none of them could be an input (`can_change_habitat_inputs`,
the rule of [Inputs and staleness](records.md#inputs-and-staleness) applied to the changed
paths), the inputs are as they were, and nothing is listed, so a landing in a large repository
that touches only sources pays for its change, not for the tree. Otherwise it lists the
habitat's inputs tracked at the new base with their blob ids, and
`find_stale_inputs` compares them with a baseline `choose_input_baseline` picks. A `proven` or
`stale` habitat's baseline is the record's inputs, those it was proven from. Any other habitat
isn't running on those: a `broken` one, whose record keeps the inputs of its last proven build,
or none if it never was proven, one never built (`none`), or one mid-build. Its baseline is the
inputs at the base before the landing, so only the landing's own change of them counts. Any
input added, removed or changed against the baseline marks the habitat `stale`, saved and sent
as `HabitatChanged`, and starts a build in the background for the reason
`inputs changed: <paths>`, naming those inputs. A landing that moved no base, or changed only
other files, such as `src/a.py`, changes nothing, so a `broken` habitat waits for a change of
its inputs or the owner's rebuild, however many landings it sees.

In a workspace `[habitats] pod_commands` lists, a landing that carried a recipe Orbit proved for
its task has the record take that recipe's image first (`HabitatRebuilds.take_landed_recipe`, see
[Landing the recipe](needs.md#landing-the-recipe)), with the inputs at the new base, so the check
that follows finds them as the record has them and starts no build. A landing whose record
couldn't take the image is checked as any other.

The builder alone says whether a build runs: `can_start_rebuild` takes the builder's
`BuildActivity` and says the rebuild starts now, with the record marked `stale` first, for an
idle builder, or waits, only queued, for one building, whatever the record says yet, as in the moment
between a build starting and its first save of the `building` record. While a build runs, the
record is left as the build saves it, and the change only queues one more build, run as soon as
the running one ends, whatever started it, as the builder's `start` queues it. At most one
build is queued: a later landing replaces the queued build's reason, so the newest base is built once.
The record keeps its proven digests while `stale`, `building` and `proving`, so anything reading
the slice digest meanwhile gets the last proven image until the rebuild is proven; a rebuild
that breaks keeps them too.

A landing never waits for the build, and its results and events are the same whether or not
it starts one. When git can't list the inputs, or the store can't save the record, the error is
recorded on the landing's task span and nothing changes.

## Builds of a proposal

The habitat builder's proposals (see [How a proposal is taken](builder.md#how-a-proposal-is-taken))
are built through `build_proposal`, which takes a prepared checkout holding the proposal's files,
the record the proposal would make, its `source` `builder` and its Dockerfile and target, whose
confirmed `verify` steps it carries. It takes its turn with the background builds: it waits for one running, and a
build started while it runs is queued and starts once it ends; `activity` is `building`
meanwhile. The build, slice and proof run as any build's, under a span with the reason `proposed
by the builder`, the proof stored as any proof is, the proof steps the task checks, else the
record's confirmed `verify` steps. The habitat's record is only published `building` and `proving`,
unsaved, and put back as it was once it ends: whoever proposed it decides whether it's proven,
once it lands, or broken. Only a background build that ends `broken` tells the builder's
`on_broken`, which queues a builder task to fix it.

## In place of the startup check

The [startup check](../verification/startup-check.md) is gone, and the proof does its job: it
runs the setup and the task checks in the habitat's containers, so a broken setup shows up
before the first task. Opening a workspace runs no startup check, whether or not a build starts.

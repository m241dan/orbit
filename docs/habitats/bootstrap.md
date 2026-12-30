---
type: concept
title: The bootstrap image and work before a proven habitat
description: The bootstrap stage of deploy/Containerfile, Wolfi with git and CA certificates that every role that can't run commands (none, read, write) runs in, whatever the repository, as the habitat builder always does and the planner does before its repository's habitat is proven, its slice built once per image; choose_run_start, which picks what each role's run starts from by its role, workspace level and habitat record; and the habitat_not_ready refusal of other roles' work, whose tasks orbit queues itself wait instead.
covers:
  - deploy/Containerfile
  - src/orbit/agent/domain/run_images.py
  - src/orbit/agent/application/bootstrap_slices.py
  - src/orbit/agent/application/work_commands.py
  - src/orbit/agent/application/lane_runner.py
  - src/orbit/agent/application/work_lane.py
---

# The bootstrap image and work before a proven habitat

Habitats are always on (see [Habitat settings](settings.md)), so every role's run starts from an
image. In the words of the [habitats update plan](../plans/00121-feature-habitats-update.md), the
habitat is where agents live, one image for every repository, which the code still calls the
bootstrap image and its slice (`[habitats] bootstrap_image`, `tools_image`); a forge image is one
repository's toolchain, which the code still calls the repository's habitat (`[habitat]` in
`.orbit/config.toml`, the habitat records and proofs, `orbit habitat`). Every role that can't run
commands, at the `none`, `read` or `write` workspace level, lives in the habitat, whatever the
repository; only roles at the `shell` level use the forge image, the repository's proven slice,
and the planner the habitat until there is one.

## The bootstrap stage

`deploy/Containerfile`'s `bootstrap` stage is `wolfi-base:latest`, from the registry the
`CHAINGUARD_REGISTRY` build argument names (`cgr.dev/chainguard` by default), with
`apk add --no-cache git ca-certificates shadow posix-libc-utils` and `/usr/local/bin` made,
nothing else: git and CA certificates for the planner's and the habitat builder's work, and
shadow's `useradd` and posix-libc-utils' `getent` for the agent slice's user step (see
[The agent slice](runner.md#the-agent-slice)). The slice adds orbit's tools, as onto any habitat. Nothing
publishes it yet, so build it locally, tagged as `[habitats] bootstrap_image` names it by default:

```sh
podman build --target bootstrap -t localhost/orbit-bootstrap:latest deploy
```

`tests/test_deploy.py` holds the stage on Wolfi's base, installing only those four packages.

## The run image

`choose_run_start(role, level, record)`, in `orbit.agent.domain.run_images`, says what a run of
`role` at the workspace level `level` (its launch's `workspace_level`) starts from, given the
habitat's record. It refuses first, as `check_habitat_ready` does, so which work is refused
before a proven image doesn't depend on the level:

| Role | Level | Habitat | Start |
| --- | --- | --- | --- |
| `habitat-builder` | any | any | `BootstrapRun`, the bootstrap slice |
| `planner` | `none`, `read` or `write` | any | `BootstrapRun`, the bootstrap slice |
| `planner` | `shell` | a proven slice | that slice |
| `planner` | `shell` | none proven | `BootstrapRun`, the bootstrap slice |
| any other | any | none proven | `RefusedRun(HABITAT_NOT_READY)` |
| any other | `none`, `read` or `write` | a proven slice | `BootstrapRun`, the bootstrap slice |
| any other | `shell` | a proven slice, even `stale`, `broken` or `building` with one proven before | that slice |

The bootstrap slice is the agent slice added onto `[habitats] bootstrap_image` from
`tools_image`, with `HabitatRuntime.add_slice`. `BootstrapSlices`, in
`orbit.agent.application.bootstrap_slices`, builds it the first time it's asked for and remembers
it by image, one build at a time; a failed build is remembered as nothing, so the next ask builds
it again. `choose_run_start` says what a run starts from without the slice's id: a digest,
`BootstrapRun` or a `RefusedRun` carrying its `WorkRefusal`. `orbit.agent.application.turn_containers` asks
`BootstrapSlices` for the slice only when the rule says `BootstrapRun`, so it's built only when a
run needs it, and refuses the turn with `word_work_refusal`'s wording of the reason on a `RefusedRun` (see
[How a turn runs in a container](runs.md)).

## Work refused before a proven habitat

While `check_habitat_ready` gives `HABITAT_NOT_READY`, as the habitat has no proven slice (`none`, never
built, or no record detected yet), the work commands refuse what would start a role's work but
the planner's and the habitat builder's (`EXEMPT_ROLES`), with `not_configured` and "This
repository has no proven habitat yet; build one first." (reason `habitat_not_ready`, see
[Habitats on the wire](../protocol/habitats.md#work-before-a-proven-habitat)): `AddTask`,
`AcceptTask` and `EditTask` for another role's task, `RunTasks`, `FireTrigger` for any trigger
but one `is_exempt_trigger` allows (not a review's, running no checks and queuing only the exempt
roles' tasks), and `SendMessage` to a conversational role other than the planner. The planner's
chat is never refused for it.

The tasks orbit queues itself meanwhile, such as fixes and reviews, wait on the board rather than
run: the lanes that start by themselves skip the tasks of a role the habitat isn't ready for, and
the work lane's `next_work` passes them over. As the habitat's record changes, the host kicks
those lanes, so the tasks left waiting start once it's proven.

---
type: concept
title: A run's mounts
description: What each role workspace kind becomes while habitats are enabled, the mounts choose_mounts picks and their modes, the checkouts made from the mirror at their own paths, the mirror bound read-only, the workdir and binds place_mounts derives, the planner's uploads, and throwaway checkouts dropped after each run.
covers:
  - src/orbit/agent/domain/mounts.py
  - src/orbit/agent/application/run_mounts.py
---

# A run's mounts

With [`[habitats] enabled`](settings.md) on, a run's [role workspace](../configuration/role-workspaces.md)
is no longer a directory of the main repository: it's a set of mounts for the container the run
will work in, made from the workspace's [mirror](mirrors.md). Nothing starts containers with them
yet, so agents still run on the host, in the checkout the mounts name.

## Choosing the mounts

`choose_mounts` (in `orbit.agent.domain.mounts`) maps the role's workspace kind, the base commit
and the workspace's id to logical mounts:

| Kind | Mount | Mode |
|---|---|---|
| `worktree` | the coder's checkout, kept between tasks | writable |
| `snapshot` | a checkout at the commit under review, the base commit | read-only |
| `copy` | a checkout at the base commit, thrown away after the run | writable |
| `checkout` | a checkout at the base commit | read-only |
| `none` | no checkout: the run works in `/work` inside the container | |

The planner's conversation also mounts the repository's uploads folder, `.orbit/uploads/`,
read-only at `/work/.orbit-uploads`, whatever its kind; no other conversational role's does. A runtime's state for the agent's
identity is a mount too (`RuntimeStateMount`), added by whatever knows the runtime; its binds are
`choose_state_binds`' (see [An identity's runtime state](identity.md)).

## Making them

`RunMounts` (in `orbit.agent.application.run_mounts`) makes each mount real for a run:

- The coder's checkout is [the coder's checkout](mirrors.md#the-coders-checkout), readied for
  the task as without habitats.
- Every other checkout is the run's own, made from the mirror with `Checkouts.make` and named for
  its kind and numbered, as `snapshot-3`; one an earlier orbit left under that name is dropped
  first. It's dropped when the run's workspace ends, however the run ends, cancelled or failed
  included; a drop that fails is reported (`The checkout at … couldn't be dropped and is left
  over: …`) and the run's outcome stands.
- Each checkout is bound at its own path, as its mount's mode says, and the mirror is bound
  read-only at its own path beside them, as a shared checkout's alternates name it.
- The uploads folder is bound read-only at `/work/.orbit-uploads`, but only while it's a real
  directory in your checkout, looked at as each run's place is made (`make_uploads`, the same
  check that keeps orbit from storing uploads through a link). When `.orbit/uploads/` is
  missing, it's made first, empty, so a planner conversation whose first upload comes after its
  first turn reads that upload from the folder its place binds; a place is made once per
  conversation, and a container's binds can't change once it starts. When `.orbit/uploads/` is
  a symlink, or reached through a symlinked `.orbit/`, nothing is made, it isn't bound at all,
  rather than binding whatever the link points at, and the place names no uploads, so the
  planner's note names each file as `.orbit/uploads/…`, never through the link. The place also
  says where the run reads it: while runs run on the host, the folder's own path in your
  checkout, as the run's checkout, made from the mirror, never has the uploads, which git ignores. So the
  planner's prompt names each file a message carries by its absolute path,
  `Attached: /src/app/.orbit/uploads/2026-12-14-spec.md (text)`, rather than
  `.orbit/uploads/…`; once runs start in containers, it will name it under
  `/work/.orbit-uploads`.
- A run with no checkout works in `/work` inside the container, with no checkout bound; on the
  host it gets a new temporary directory, removed after it.

`RunMounts` only makes and drops the checkouts and the temporary directory, and finds the
uploads folder. Which binds those give and where the run works are Domain rules:
`place_mounts` (in `orbit.agent.domain.mounts`) takes the logical mounts and the host paths
they were made at (`MountPaths`: the checkouts', the mirror's and the uploads folder's) and
returns the container's workdir and binds (`MountPlace`), and `name_checkout` names a run's own
checkout, `<kind>-<n>`.

Host runs work in the first checkout's path, so a `checkout` role reads a fresh checkout of the
base, not your checkout, while habitats are on.

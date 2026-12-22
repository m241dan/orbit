---
type: concept
title: Served workspaces
description: What a workspace is, how one orbit serve serves many, and how they're added, removed, cloned, purged and re-attached.
covers:
  - src/orbit/agent/domain/workspaces.py
  - src/orbit/agent/domain/fingerprints.py
  - src/orbit/agent/domain/clones.py
  - src/orbit/agent/domain/purging.py
  - src/orbit/agent/application/control_plane.py
  - src/orbit/agent/application/workspace_host.py
  - src/orbit/agent/application/served_set.py
  - src/orbit/agent/application/workspace_source.py
  - src/orbit/agent/application/clones.py
  - src/orbit/agent/application/purge.py
  - src/orbit/agent/external/workspace_registry.py
  - src/orbit/agent/external/served_workspaces.py
  - src/orbit/agent/external/run_file.py
---

# Served workspaces

A workspace is a project orbit works on: a repository's top level, or a plain directory. Each has
its own sessions, its own active session, its own work and its own lock, and a control plane routes
each command to the workspace its connection is attached to. `orbit serve` is a host for
workspaces: frontends add, remove and switch between the workspaces it serves, each running its own
work. An orbit running its backend in-process, as `orbit overview` may and `orbit-tui chat --local`
does, stays the one-repository mode: it serves exactly its own repository,
attaches straight to it, and refuses adding and removing workspaces (`A local orbit works on one
repository; run orbit serve to work on several.`) and browsing for them (`A local orbit works on
one repository; run orbit serve to browse for others.`).

## The registry

The store registers every workspace orbit has worked on, by an id that stays the same wherever the
repository goes: its path, its fingerprint (its root commits and its `origin` URL), its name, and
whether a server serves it, whether it's a clone orbit made (managed) and when it was last added. A
server serves the workspaces flagged as served, so it isn't tied to the directory it starts in:
`orbit serve --add` and a frontend's `AddWorkspace` flag a workspace, `RemoveWorkspace` clears the
flag, and with none flagged a server starts empty. There's one `orbit serve` per state directory,
kept so by its serve lock and found through `run/server.json` there (see
[Finding the server](../serving/finding-the-server.md)).

## Adding and removing

Adding takes an absolute path on the server's host to a directory; a directory in a repository
stands for the repository's top level. A path where there's nothing is refused as `unknown`, a file
as `invalid`, and adding a workspace already served changes nothing. An added workspace opens its
latest session, takes its lock and detects its habitat, as at the server's start.

Removing one is refused as `busy` while its active session runs work or another frontend views
one of its sessions; otherwise it lets its lock go, keeps its sessions for when it's added again,
and leaves the frontend that removed it on no workspace, to pick another, as the web app does in
[its workspace picker](../web/pickers.md#the-workspace-picker), keeping
its [uploads](../planning/uploads.md) too. With `purge`, its records and uploads go too, and a
managed clone's directory with its mirror and checkouts; a directory orbit didn't clone into is
never deleted. A purge is refused whole, having deleted nothing, when the clone holds work its
remote doesn't have or the coder's checkout holds work that hasn't landed. `orbit db forget` purges a workspace no server serves with the
same rules (see [Purging](../serving/purging.md)).

## Cloning and re-attaching

A workspace can also be added by a repository's URL: the server clones it into its `clone_dir`,
in the background, reporting git's progress to every frontend, then serves it like any added
workspace, marked managed (see
[Cloning](../serving/cloning.md)).

A repository that's moved keeps its sessions: registering a path orbit doesn't know takes over the
one workspace whose fingerprint matches and whose path has gone, with its sessions and events (see
[Moved repositories](../storage/moved-repositories.md)).

The [many workspaces plan](../plans/00015-feature-many-workspaces.md) records why one control plane
serves many workspaces, and the
[clones, re-attaching and purging plan](../plans/00017-feature-clones-and-purging.md) how
fingerprints match and what a purge may delete.

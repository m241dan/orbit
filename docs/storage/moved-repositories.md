---
type: concept
title: Moved repositories
description: How a repository that moved keeps its sessions, found by its root commits and origin.
covers:
  - src/orbit/agent/domain/fingerprints.py
  - src/orbit/agent/external/workspace_registry.py
  - src/orbit/agent/external/git_tree.py
---

# Moved repositories

A repository that's moved keeps its sessions. Orbit records each repository's root commits and
its `origin` URL; when it starts on a path it doesn't know (a local `orbit-tui chat`, `orbit serve`,
or a frontend adding a workspace), it looks for a workspace with the same root commits, and the
same `origin` or none on one side, whose path has gone. The `origin` matches however it's
written: `git@github.com:o/r.git`, `ssh://git@github.com/o/r` and `https://github.com/o/r` are
the same.

If exactly one is found, the new path takes it over, with its sessions and events, and the first
frontend to attach is told `Re-attached the sessions of <old path>, which moved to <new path>.` A
clone orbit made, taken over by a path it didn't clone into, is no longer managed, so purging it
later leaves that directory alone.

A second clone while the first is still where it was gets a workspace of its own, as does a
repository with no commits yet; if several gone workspaces match, none is taken and the note says
`<new path> looks like <old a>, <old b>; started it as a new workspace.`

The [clones, re-attaching and purging plan](../plans/00017-feature-clones-and-purging.md) records
the requirements.

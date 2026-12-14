---
type: concept
title: Where a role works
description: A role's workspace, worktree, snapshot, checkout, none or copy, which sets the directory its agents work in, whatever lane runs them.
covers:
  - src/orbit/agent/application/role_workspace.py
  - src/orbit/agent/application/role_copies.py
  - src/orbit/agent/domain/copies.py
  - src/orbit/agent/external/directory_copies.py
---

# Where a role works

A role's `workspace` is where its agent works, in whichever lane runs it (not to be confused with
the workspace level in its `tools.workspace`, which says what the agent may do there; see
[What a role's agents may use](../runtimes/role-tools.md)):

- `worktree`: the coder's separate worktree, readied for each task as
  [Where tasks run](../tasks/worktree.md) says.
- `snapshot`: a fresh read-only snapshot of the base commit under `.git/orbit`, made for each run
  and dropped after it.
- `checkout`: your checkout, read in place.
- `none`: a new, empty temporary directory, `orbit-agent-…` in the system's temporary directory,
  made for each run and removed after it, however the run ends.
- `copy`: a writable copy of the base commit under `.git/orbit/copies`, with the project's `setup`
  run in it; outside a git repository, or with `--no-worktree`, a copy of the workspace's
  directory, without `.orbit/` and `.git/`, under `copies/<workspace id>` in orbit's state
  directory, set up there; never your checkout, and it never merges.

Only work done in the worktree can land: a task in another workspace commits nothing, even in the
work lane. A temporary directory that can't be made ends the task in error before an agent starts
(`Couldn't make a temporary directory: …`). Orbit's own reviews of the commits that land still run
in a snapshot of the last commit they review, whatever the reviewers' `workspace`; a `reviewer`
task you add works in its role's. Outside a git repository, or with `--no-worktree`, `worktree` and
`snapshot` work in place. Tasks in a role with `workspace = "worktree"` count toward `max_coders`
(see [Taking turns](../tasks/taking-turns.md)).

## With habitats enabled

With [`[habitats] enabled`](../habitats/settings.md) on, each kind becomes checkouts of the
workspace's mirror, bound into the run's container as [A run's mounts](../habitats/mounts.md)
says: `worktree` the coder's checkout, writable; `snapshot` and `checkout` a fresh checkout of the
base commit, read-only; `copy` a fresh checkout of the base commit, writable; each made for the
run and dropped after it but the coder's; `none` no checkout, working in a new, empty workroom,
`workroom-<n>` among the workspace's checkouts in orbit's state directory (under the runner's
`--checkouts` root, not the system's temporary directory), bound writable at `/work` and dropped
after the run, however it ends; a workroom that can't be made ends the task in error before an
agent starts. The planner's
container also mounts the uploads at `/work/.orbit-uploads`, and the planner is told of the files
a message carries there. Each turn runs in a container of its own (see
[How a turn runs in a container](../habitats/runs.md)), so a `checkout` role reads a checkout of
the base rather than yours.

## Copies

A task in a `copy` role gets a fresh copy for each run, removed after it. A conversational role's
copy is made at its conversation's first turn, reused by the turns after it and recorded in the
session, so it survives switching sessions and restarting orbit; it's removed when you reset the
conversation (ctrl+n), or once its role's `copy_ttl_hours` have passed since the conversation's
last turn, checked as orbit starts, for every saved session's copies, along with copy folders no
session records, and every hour while it runs; the next turn makes a new one. With habitats
enabled, a conversational role's copy is instead a writable checkout of the mirror, made at its
conversation's first turn, reused by the turns after it and dropped when the conversation ends or
is reset, as any other conversation's directory is; it isn't recorded in the session.

## A conversation's directory

A conversational role's run, the planner's included, is its whole conversation: its snapshot or
directory is made on its first turn and kept for the turns after, as Claude Code resumes a
conversation only from the directory it ran in, until the conversation ends with the session or a
reset; a turn whose temporary directory can't be made ends in error, and the next tries again.

`workspace = "checkout"` can't go with a workspace level that edits files, and
`workspace = "worktree"` has rules of its own (see [Rules across a role's fields](role-rules.md)).
The [lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) records the requirements.

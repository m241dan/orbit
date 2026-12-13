---
type: concept
title: Mirrors and checkouts
description: Each workspace's bare git mirror in orbit's state directory, the shared checkouts made from it, their refs under refs/orbit, when the mirror fetches, the alternates check, and why nothing in a checkout names the main repository.
covers:
  - src/orbit/agent/external/git_mirror.py
  - src/orbit/agent/external/git_checkouts.py
---

# Mirrors and checkouts

Containers must never mount a repository's real `.git`. So orbit keeps a bare mirror of each
workspace's repository in its own state directory, and makes the trees agents will work in as
shared checkouts from that mirror. Nothing in orbit uses them yet: the coder's tree is still
the worktree, and a later step chooses a checkout instead when [`[habitats] enabled`](settings.md)
is on.

## The mirror

`GitMirror` (`orbit.agent.external.git_mirror`) keeps the mirror at
`<state>/mirrors/<workspace-id>.git`. Its `sync` makes it on first use, a bare repository whose
remote `origin` is the workspace's main checkout, and then runs `git fetch --prune origin`;
it's built under a name of its own beside that path and renamed into place, so a creation
that stops partway leaves nothing there and the next `sync` starts afresh.

Its fetch refspecs are exactly `+refs/heads/*:refs/heads/*` and `+refs/tags/*:refs/tags/*`,
not `git clone --mirror`'s `+refs/*:refs/*`: a pruning fetch then deletes only branches and
tags the main checkout no longer has, and leaves `refs/orbit/*` alone. Those are orbit's, and
they keep every object a checkout borrows reachable. `gc.auto` is 0, and orbit never runs
`gc --prune=now` or `repack -a -d` in a mirror.

The mirror fetches before each checkout is made from it.

Everything that makes the mirror or fetches into it, `sync` and `collect`'s fetch, holds a lock
kept per mirror path (`GitMirror.lock`), so two makes in a new workspace don't both build the
mirror and race to rename it into place, and overlapping fetches don't contend for its ref
locks. `sync` looks for the mirror again once it holds the lock.

## Checkouts

The `Checkouts` port (`orbit.agent.application.ports`) makes, collects, drops and finds
checkouts; `GitCheckouts` (`orbit.agent.external.git_checkouts`) implements it, keeping each at
`<state>/checkouts/<workspace-id>/<name>`. Workspace ids and names must be single path segments
(letters, digits, `.`, `_` and `-`, but not `.` or `..`), since both become paths and refs,
and a checkout's name can't start with a dot, since hidden names are those of checkouts being
built or deleted; any other is refused with `TreeFailed`, creating nothing.

- `make(workspace_id, commit, name)` syncs the mirror, writes `refs/orbit/checkouts/<name>` there
  at the commit, runs `git clone --shared --no-checkout` from the mirror and checks the commit
  out, detached, or on a new branch when the caller passes `branch`. It clones and checks out
  in a new hidden directory beside the checkout's path (`.<name>.<random>`), checks its
  alternates there and renames it into place last, so a make that fails or is cancelled
  partway, such as when orbit shuts down or a task is stopped, deletes that directory and the
  ref and leaves nothing at the path for `find` to hand out. A name already in use is refused.
- `collect(path, message)` stages everything (`git add -A`); with nothing staged it returns
  `None`, and otherwise commits as the coder's tree commits and fetches the commit into the
  mirror as `refs/orbit/runs/<name>`, returning it.
- `drop(path)` moves the directory aside and deletes it, then deletes both refs; a checkout
  that's already gone is fine.
- `find(workspace_id, name)` returns an existing checkout, such as a tree kept between tasks,
  or `None`.

A shared checkout borrows the mirror's objects through `.git/objects/info/alternates`, and its
`origin` is the mirror's path, so nothing in it names the main repository. Because `git status`
passes even when the borrowed objects are gone, `make` and `find` check that each directory the
alternates file names exists, and raise `TreeFailed` naming the first that's missing, such as
after the mirror was moved away.

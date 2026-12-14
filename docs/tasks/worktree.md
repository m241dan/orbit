---
type: concept
title: Where tasks run
description: The coder's worktree under .git/orbit that agents work in apart from your checkout, the base it catches up with, and the setup command that readies it.
covers:
  - src/orbit/agent/external/git_tree.py
  - src/orbit/agent/external/checkout_tree.py
  - src/orbit/agent/external/worktree_locks.py
  - src/orbit/agent/external/git_excludes.py
  - src/orbit/agent/domain/exclude_lines.py
  - src/orbit/agent/domain/coder_tree.py
  - src/orbit/agent/application/role_workspace.py
  - src/orbit/agent/application/role_copies.py
  - src/orbit/agent/application/snapshots.py
---

# Where tasks run

Inside a git repository, agents don't touch your checkout. The coder, and any role whose
`workspace` is `worktree`, works in orbit's own worktree, `.git/orbit/coder` on the branch
`orbit/coder` (inside `.git`, so your checkout never sees it), and the verification steps run there
too. Other roles' agents work where their `workspace` says: in a snapshot of the base, in an empty
temporary directory, in your checkout, read in place, or, for a `copy` role such as the
experimenter or the habitat builder, in a writable copy of the base (see
[Where a role works](../configuration/role-workspaces.md)). That worktree, the
snapshot worktrees reviews, the startup check, the sets' runs and roles working on a `snapshot` run
in, and the copies' worktrees under `.git/orbit/copies`, a conversational role's kept across its
turns, are all orbit keeps under `.git/orbit`. It adds, removes, prunes and lists a repository's
worktrees one command at a time, as git fails on one while another is registering or removing a
worktree, across all the sessions one orbit runs (the lock lives in that orbit's process, so a
second orbit on the repository, such as a read-only one, doesn't share it); saved sessions live in the store (see
[Saving sessions](../sessions/saving.md)).

Files the verification steps create that git doesn't ignore are added to the repository's
`.git/info/exclude`, sorted, under the comment `# Created by orbit's verification checks:`, each
once; an exclude file that already lists them all is left as it is.

## With habitats enabled

With [`[habitats] enabled`](../habitats/settings.md) on, the coder's tree is instead the mirror
checkout `<state>/checkouts/<workspace-id>/coder` in orbit's state directory, on its own
`orbit/coder` branch (`CheckoutCoderTree`, `orbit.agent.external.checkout_tree`; see
[Mirrors and checkouts](../habitats/mirrors.md)). It's kept between tasks as the worktree is, so
it catches up with the base, puts leftover changes aside in its own stash, runs the setup
command (recording it in its `.git/coder.synced`) and adds files the checks create to its own
`.git/info/exclude`, all as the worktree does; nothing in it names your repository. Reading the
repository's history, snapshots and copies stay on your repository, as without habitats; the
checkout's `orbit/coder` is fetched into it under `refs/orbit/coder` whenever it moves, and its
`HEAD` under `refs/orbit/coder-head`, so the commits of work not yet landed are read there too,
wherever the agent left the checkout's `HEAD`. The
workspace must still be a git work tree, and `--no-worktree` still turns the coder's tree off.

Turning the switch on starts a fresh checkout at the base: work the worktree held back, commits
left on your repository's `orbit/coder` and its stashes, stays in your repository, untouched,
and the notes shown as a frontend attaches still report it beside the checkout's own unmerged
commits and stashes. The checkout's notes name it, and the command that lists its stashes
(`git -C <checkout> stash list`), so they can't be taken for your repository's. Those notes count the checkout's commits against the base it last fetched,
fetching again only when your base branch has moved since, so attaching doesn't sync the mirror
each time.

## The base and the setup command

Before each task the worktree catches up with the branch you had checked out when orbit started
(the **base**), and the project's setup command runs in it: once when the worktree is first
prepared, and again whenever a file it watches changes. Set it in `.orbit/config.toml` (without a
`[setup]` table, nothing runs):

```toml
[setup]
command = ["uv", "sync", "--frozen"]
watch = ["uv.lock"]   # rerun when any of these files change
```

The startup check's and the sets' snapshots are set up with the same command first (see
[The startup check](../verification/startup-check.md) and
[Check sets](../verification/check-sets.md)). A landing that changes `[setup]` sets up worktrees
with the new command from the next task on (see
[Checks reloaded on landing](../verification/reloading-checks.md)).

## Without a worktree

Outside a git repository, or with `--no-worktree`, agents work in the current directory and nothing
is committed.

At the workspace level `shell` an agent can still run commands outside its worktree; the worktree
keeps your checkout out of its way, it doesn't sandbox it.

How a task's work leaves the worktree for your branch is in [How work lands](landing.md).

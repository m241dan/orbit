---
type: concept
title: Where tasks run
description: The coder's checkout of the workspace's mirror that agents work in apart from your checkout, the base it catches up with, the setup command that readies it, and the refusal of a workspace outside a git repository.
covers:
  - src/orbit/agent/external/git_tree.py
  - src/orbit/agent/external/checkout_tree.py
  - src/orbit/agent/external/worktree_locks.py
  - src/orbit/agent/domain/exclude_lines.py
  - src/orbit/agent/domain/coder_tree.py
  - src/orbit/agent/application/role_workspace.py
  - src/orbit/agent/application/left_copies.py
  - src/orbit/agent/application/tree_setup.py
---

# Where tasks run

Agents run in habitats, never on the host, and only in a git repository (see
[Habitat settings](../habitats/settings.md)). The coder's tree is the mirror checkout
`<state>/checkouts/<workspace-id>/coder` in orbit's state directory, on its own `orbit/coder`
branch (`CheckoutCoderTree`, `orbit.agent.external.checkout_tree`; see
[Mirrors and checkouts](../habitats/mirrors.md)), and your checkout is never touched. Other
roles' agents work where their `workspace` says, in checkouts of the mirror too (see
[Where a role works](../configuration/role-workspaces.md)).

The checkout is kept between tasks: it catches up with the base, puts leftover changes aside in
its own stash, runs the setup command (recording it in its `.git/coder.synced`) and adds files
the checks create, sorted, to its own `.git/info/exclude` under the comment
`# Created by orbit's verification checks:`, each once, with the spec folder's line while Orbit's
copy of it is mounted (see [A run's mounts](../habitats/mounts.md#making-them)); nothing in it
names your repository.
Reading the repository's history and copies stays on your repository, through the
`GitCoderTree` the checkout delegates to, which adds, removes and lists the repository's
worktrees under `.git/orbit` one command at a time, as git fails on one while another is
registering or removing a worktree, across all the sessions one orbit runs. The checkout's
`orbit/coder` is fetched into your repository under `refs/orbit/coder` whenever it moves, and its
`HEAD` under `refs/orbit/coder-head`, so the commits of work not yet landed are read there too,
wherever the agent left the checkout's `HEAD`, and the workspace's mirror fetches both from there,
so the checkouts orbit makes at such a commit find it (see
[Mirrors and checkouts](../habitats/mirrors.md#the-mirror)). While an appeal of the coder's task is repaired, its
work, `HEAD` with every change in it, untracked files included, is committed through an index of
its own and kept under `refs/orbit/appeals/<id>`, leaving the checkout, its index and its branch as
they were, until the appeal no longer waits on its repair (see [Repairing an appeal](../reviews/provers.md#repairing-an-appeal)).

Work an earlier orbit's worktree held back, commits left on your repository's `orbit/coder` and
its stashes, stays in your repository, untouched, and the notes shown as a frontend attaches
still report it beside the checkout's own unmerged commits and stashes. The checkout's notes name
it, and the command that lists its stashes (`git -C <checkout> stash list`), so they can't be
taken for your repository's. Those notes count the checkout's commits against the base it last
fetched, fetching again only when your base branch has moved since, so attaching doesn't sync
the mirror each time.

## The base and the setup command

Before each task the checkout catches up with the branch you had checked out when orbit started
(the **base**), and the project's setup command runs in it: once when the checkout is first
prepared, and again whenever a file it watches changes. Set it in `.orbit/config.toml` (without a
`[setup]` table, nothing runs):

```toml
[setup]
command = ["uv", "sync", "--frozen"]
watch = ["uv.lock"]   # rerun when any of these files change
```

The command runs in the habitat, never beside orbit, whose image holds no project's tools: as the
step `setup` in a fresh container from the habitat's slice, the checkout mounted writable, as the
habitat's proof runs it, so what it installs is there for the agent and the checks
(`make_setup_runners`, `orbit.agent.application.tree_setup`, which the workspace's host hands the
tree with `use_setup_runners`). In a workspace `[habitats] pod_commands` lists, the checkout's
image is the one its own recipe was proven for (`choose_work_image`), read once the tree is
readied (`SetupSite.prepare_tree`): a coder's rerun for a recipe Orbit kept has that recipe
written into it first, and the setup runs on the image kept for it (see
[Habitat needs](../habitats/needs.md#a-recipe-proven-for-the-coder)). The record of the last
setup (`set_up_tree`) then holds that image too (`SetupRunners.mark`, `find_setup_mark`), so the
setup runs again on it even when no watched file changed; on the workspace's own image the
record is the command and watched files alone, as it always was. A coder whose held `needs_habitat` call is answered with a
recipe mid-run has its tree set up again the same way (`CoderTree.set_up`). It holds its container's
memory and then a check slot of the open session, and runs again if the system kills it. The copy a paired task's integration checks is set
up the same way, under the slot that check already holds, and is dropped after the check; one
left in `.git/orbit/copies` by an orbit that stopped meanwhile is dropped as the orbit owning the
repository next starts (`drop_left_copies`), and one that can't be listed or dropped is said
(`Couldn't list the copies: …`, `The copy at … couldn't be removed and is left over: …`) while
orbit starts all the same. The checkout's git config is checked
again after it, before git runs there. A setup that fails fails the task, with `Setting up the
coder's tree failed:` and the end of what it printed, and runs again for the next one.

The sets' runs are set up with the same command first (see
[Check sets](../verification/check-sets.md)). A landing that changes `[setup]` sets up the checkout
with the new command from the next task on (see
[Checks reloaded on landing](../verification/reloading-checks.md)).

## Outside a git repository

Orbit serves no workspace outside a git repository, as habitats work from a mirror of one:
adding a plain directory is refused with
`<path> isn't a git repository, and Orbit runs agents only in git repositories; run git init there.`,
by `orbit serve --add`, a frontend's `AddWorkspace` and an orbit run in-process alike, before
anything is written there (see
[Served workspaces](../workspaces/served-workspaces.md#adding-and-removing)); there's no
`--worktree` flag any more. A workspace an earlier server served that is no repository now, its
`.git` gone, is skipped with a warning as the server starts.

Behind that, a host built without a tree, as only tests build one, still refuses every agent
and check with `Orbit runs agents only in git repositories; run git init here.` The refusal is
made where a run's place is made (`place_for` and `enter_review_place` in
`orbit.agent.application.role_workspace`), so it holds for every turn, a task's, a review's and
the planner's own, those orbit starts itself included: one that carries on the planner's work,
delivers a consultation's answer or takes a pair's text ends the same way, in an error with
nothing launched. Orbit has no code that runs an agent's turn in a directory on the machine.

How a task's work leaves the checkout for your branch is in [How work lands](landing.md).

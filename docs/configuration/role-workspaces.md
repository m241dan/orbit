---
type: concept
title: Where a role works
description: A role's workspace, worktree, snapshot, checkout, none or copy, which sets the checkout of the workspace's mirror, or the empty workroom, its agents work in, whatever lane runs them.
covers:
  - src/orbit/agent/application/role_workspace.py
---

# Where a role works

A role's `workspace` is where its agent works, in whichever lane runs it (not to be confused with
the workspace level in its `tools.workspace`, which says what the agent may do there; see
[What a role's agents may use](../runtimes/role-tools.md)). Every agent runs in a container (see
[How a turn runs in a container](../habitats/runs.md)), and each kind is a checkout of the
workspace's mirror, or none, bound into the run's container as
[A run's mounts](../habitats/mounts.md) says:

- `worktree`: the coder's checkout, writable, readied for each task as
  [Where tasks run](../tasks/worktree.md) says.
- `snapshot`: a fresh checkout of the base commit, read-only, made for the run and dropped after
  it.
- `checkout`: a fresh checkout of the base commit, read-only, as for `snapshot`, so a `checkout`
  role reads a checkout of the base rather than your own checkout.
- `none`: no checkout, working in a new, empty workroom, `workroom-<n>` among the workspace's
  checkouts in orbit's state directory (under the runner's `--checkouts` root), bound writable at
  `/work` and dropped after the run, however it ends.
- `copy`: a fresh checkout of the base commit, writable, made for the run and dropped after it;
  never your checkout, and it never merges.

The planner's container also mounts the uploads at `/work/.orbit-uploads`, and the planner is told
of the files a message carries there. A `worktree` or `copy` run, a conversational role's
included, but the `prover`'s and the `experimenter`'s, also mounts Orbit's copy of the spec folder
read-only over the folder in its checkout, when there's one to mount (see [A run's mounts](../habitats/mounts.md#choosing-the-mounts)).

Only work done in the coder's checkout can land: a task in another workspace commits nothing, even
in the work lane. A workroom or checkout that can't be made ends the task in error before an agent
starts. A booked review runs at the last commit it reviews, not the base: in a read-only checkout
of it, unless its role's `workspace` is `copy`, when it gets a writable copy at that commit,
dropped after the run as any copy is (see [Booked reviews](../reviews/booked-reviews.md#the-review-lane));
a `reviewer` task you add works in its role's workspace at the base. Outside a git repository, where there's no mirror, orbit serves no workspace (see
[Where tasks run](../tasks/worktree.md#outside-a-git-repository)). Tasks in a role with
`workspace = "worktree"` count toward `max_coders` (see [Taking turns](../tasks/taking-turns.md)).

## Copies

A task in a `copy` role gets a fresh checkout for each run, dropped after it. A conversational
role's copy is a writable checkout of the mirror made at its conversation's first turn, reused by
the turns after it, which find it as the turn before left it, the role's own changes in it
included, never moved to a newer commit, and dropped when the conversation ends or is reset, as any other
conversation's directory is; it isn't recorded in the session. A session an older orbit saved
with a copy recorded, under `.git/orbit/copies` or `copies/<workspace id>` in orbit's state
directory, still opens, and is saved without it from then on; such a copy still on disk in the
state directory is yours to delete, and one in `.git/orbit/copies` is dropped as the orbit
owning the repository starts (see [Where tasks run](../tasks/worktree.md)). A role setting `copy_ttl_hours`, which timed those copies' removal, is refused as
removed: delete the setting.

## A conversation's directory

A conversational role's run, the planner's included, is its whole conversation: its checkout or
directory is made on its first turn and kept for the turns after, as Claude Code resumes a
conversation only from the directory it ran in, until the conversation ends with the session or a
reset; a turn whose directory can't be made ends in error, and the next tries again.

A conversation's read-only `checkout`, and only a conversation's, follows the coder's committed
work (a task run in a `checkout` role, such as a `reviewer` task you add, starts at the base,
with no waiting work named): the commit Orbit
vouches for in the coder's tree (`read_vouched_start` in `orbit.agent.application.run_mounts`,
as `find_vouched_start` finds it), the tip of the work waiting to merge when any waits, as behind
a merge hold or stacked beneath a task still landing, else the base's commit. Uncommitted changes
in the coder's checkout, commits an agent made itself above the waiting work, and work parked off
`orbit/coder` (a pair's parked work, work set aside) stay out. With work waiting and `orbit/coder`
behind the base, as after your own commit, the checkout is at the waiting work's tip as it stands,
without your commit, and nothing is merged into it; with nothing waiting, or no coder branch yet,
it's the base. When the waiting work's commits can't be found in the coder's tree, as mid-rebase,
it's the base, and the turn goes on. The mirror fetches `refs/orbit/coder*` (see
[Checkouts](../habitats/mirrors.md#checkouts)), so the checkout can be made or moved there.

The first turn makes the checkout at that commit, so a conversation opened during a merge hold
reads the held work too. Before each turn after the first, it's moved to that commit as it is
now, in place: the path, and so the resumed conversation, Claude's or Kiro's, stays the same, and
the place's other mounts (uploads, Orbit's copy of the spec folder, a pair's contract) are left as
they were (`catch_up_place` in `orbit.agent.application.role_workspace`, through `Checkouts.move`,
see [Checkouts](../habitats/mirrors.md#checkouts)). So the planner reviewing a phase reads what has
landed since its conversation began, a fix's landing included, and what waits to merge; once the
waiting work lands, its files are still there. Each turn whose checkout holds waiting work tells
the role which tasks those are, completed on the board but not landed (`Your checkout holds work
waiting to merge, completed on the board but not landed yet: task 3, Add the flag.`,
`word_waiting_work` in `orbit.agent.domain.autopilot`); a task removed from the board isn't named,
and no line comes when nothing waits. The move runs once, as the turn starts and before its agent
does: a landing or rebase of the coder's tree during a turn reaches the checkout at the next turn,
never mid-turn. When the move fails, as when git fails or the mirror lacks the commit, the turn
still runs, on the checkout as it was, after a notice (`The planner's files may be out of date:
its checkout couldn't be brought up to the latest commit, so this turn reads it as it was, and the
next tries again.` and git's reason), and the next turn tries again; a turn cancelled while moving
leaves the checkout at its old commit or the new one, and the next moves it. Only a
conversation's `checkout` follows (`is_following_coder` in `orbit.agent.domain.mounts`, told by
the run's `RunTask.shape` whether it's a conversation, as the planner and every other
conversational role say, or a task run, the default): a task run's `checkout` is made at the
base, a conversation's writable `copy`,
such as the experimenter's, is kept as it is between turns, so its experiments carry on (see
[Copies](#copies)); a `none` workspace has no checkout to move, and a restarted orbit makes a fresh
place on the first turn, as ever.

`workspace = "checkout"` can't go with a workspace level that edits files, and
`workspace = "worktree"` has rules of its own (see [Rules across a role's fields](role-rules.md)).
The [lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) records the requirements.

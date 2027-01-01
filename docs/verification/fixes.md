---
type: concept
title: Fixing failed checks
description: How a failed check goes back to the same agent, when a task falls back to a fix task for a fresh agent, and how far a chain of fixes goes.
covers:
  - src/orbit/agent/domain/verification.py
  - src/orbit/agent/domain/agent_task.py
  - src/orbit/agent/domain/board.py
  - src/orbit/agent/domain/fix_chains.py
  - src/orbit/agent/domain/endings.py
  - src/orbit/agent/domain/coder_tree.py
  - src/orbit/agent/domain/commits.py
  - src/orbit/agent/application/work_lane.py
  - src/orbit/agent/application/agent_run.py
---

# Fixing failed checks

Failures go back to the same agent, which keeps the context of what it just did: the reply to its
`complete_task` quotes the start and end of the failing step's output and asks it to fix the cause
without weakening the check (see [How an agent runs a task](../tasks/agents.md)), and its row shows
`fix 1/5`, `fix 2/5`, ….

A step the system killed, as the OOM killer does, isn't a failure of the code: it isn't sent to
the agent, but runs again, up to twice, once no other check runs; killed every time, the task
fails with `<step> was killed, likely out of memory` and no fix task is queued, nor does a
set's run raise its triggers for it (see
[Verification steps](steps.md#steps-the-system-killed)). The Domain's `end_unverified` decides
that ending once, for an agent's checks and for the recheck after a rebase alike.

A coder's check that failed for want of a program, exiting 127 or saying a
command wasn't found, isn't sent back as a fix either, nor does it fall back to a fix task: the
task waits for the habitat to gain the program, as if the coder had asked for it with
`needs_habitat` (see [Habitat needs](../habitats/needs.md#a-missing-program)).

## Falling back

After `fix_attempts` in-session fixes (default 5, set in `.orbit/config.toml`), or if the agent has
exited, the task **falls back**: it is marked ❗ and a fix task is inserted right after it, indented
under it with its own id (task 131 under task 128), with the same model, workspace level and web access, for a
fresh agent. An agent that stops after being asked for a fix without changing anything isn't
verified again; its task falls back straight away. A fix task carries the proofs of every task up
its chain, as the task it fixes did (see
[Finding proofs](../reviews/proofs.md#carried-by-the-fix-task)).

A task's chain of fallbacks gets up to `fallback_fixes` per step (default 3, also set in
`.orbit/config.toml`); once a step has used them, orbit reports the failure and moves on to the
next task. Once a fix passes, the task it fixed turns ✅, along with any earlier fixes in the chain.
Every walk up a chain of fixes is one, `list_fixed_chain` (`orbit.agent.domain.fix_chains`): the
task first, then each task it fixes toward the root, stopping before a task no longer on the board
or one already passed, so a cycle of fixes ends. `list_fixed_from` starts the same walk from a
task's own state, which heads the chain even once it's removed from the board; `list_fixed_chain`
starts from an id, and lists nothing for one no longer on the board. The board's `list_fixed` and
a merge hold's fix root (`find_root_on_board`, in `fix_chains` too: the deepest task up the chain
still on the board, or the task itself when it finds none) start from the state, so a fix removed after it completed still marks the findings filed
in it and in the tasks it fixes fixed when it lands, and a removed fix of a fix still finds the
root on the board. `mark_fixed`, a batch review's tasks and the proofs a task carries
(`list_fixed_chain` itself) start from an id. `find_root_id_even_removed` walks the same chain from an id but keeps
the first task it doesn't find (`MissingLink`, `kept` rather than `left_out`), naming the root even
once it's removed from the board: a fix finds its [pair](../habitats/pairs.md#paired-coders) by
it, since a pair names its sides by id. Removing a task makes its fixes fix what it fixed, each
recording the removed task, and those it recorded, in its `fixes_removed`; only the recipe images
a fix carries read it (`list_recipe_carriers`, see
[Recipe images](../habitats/records.md#recipe-images)).
The same setting caps the fixes a [merge hold](merge-holds.md) queues for its failing set, and
the fix tasks a failing hidden scenario gets before the owner is told it still fails (see
[The arbiter](scenarios.md#the-arbiter)).

## A fix carries on from the work it fixes

A fix carries on in the tree the task it fixes left. The fix's work is what that task left
there: changes not committed, or a commit beyond the base branch of a task in its chain of fixes,
the task it fixes or one that task fixes in turn, as when that work failed its recheck after a
rebase and a fix before this one changed nothing. The walk up the chain stops at a task no longer
on the board. Commits of other tasks aren't its work, whether they wait to
merge while [merges are held](merge-holds.md) or stayed on `orbit/coder` unmerged, as a landing
that conflicted leaves them. A commit is the task's own when its message is the one that task's
work is committed with, apart from the subject: the body quotes the task, which the board keeps,
so this holds in a reopened session, while the subject is the agent's summary, which isn't kept
and which other commits can share. A fix's body quotes only the step and the command that failed,
leaving out the output, followed by `Fixes task <id>.`, the id of the task it fixes, so another
task's fix of the same check isn't taken for its work. Trailers a `commit-msg` hook appends after the body, such as
Gerrit's `Change-Id:` or `Signed-off-by:`, don't hide it, even joined onto the task's last
paragraph without a blank line, as `git interpret-trailers` does when that paragraph is itself
trailer-shaped (`Fix: the login button`), and orbit commits with
`--cleanup=whitespace`, so `#` lines in the task, such as markdown headings, stay in the body
whatever `commit.cleanup` says. A commit an agent made itself with a message of its own isn't
found. If the work is gone from the tree, as when it was put aside, the fix gives up before an
agent starts (`Gave up: The work it fixes isn't in the coder's tree any more; look for it in git
stash list.`) and the task it fixes stays ❗. A fix task is always verified when it claims done, even if
it changed nothing, as its passing completes the task it fixes. A fix that ends in error stops the
run, so the work it fixes stays in the tree (see [Running the task list](../tasks/runs.md)), but
for a fix in error because Orbit couldn't check its rerun's claim either, which runs again only
once edited, so the run goes on (see [How work lands](../tasks/landing.md#work-orbit-couldnt-check)).

## Tool access

Fixes need to edit files, so give tasks the workspace level `write` or `shell` when you want them
fixed automatically; checks that run commands need `shell` to be run again by the agent. At `read`,
an agent can explain the failure but can't fix it.

The [fix chains and usage limits plan](../plans/00016-bugfix-fix-chains-and-usage-limits.md)
records why a fix is always verified and gives up when its work is gone.

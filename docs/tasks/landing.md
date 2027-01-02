---
type: concept
title: How work lands
description: How a verified task's work is committed and merged into your branch, why a merge can fail, and how work that didn't land is kept.
covers:
  - src/orbit/agent/application/landing.py
  - src/orbit/agent/domain/coder_tree.py
  - src/orbit/agent/external/git_tree.py
  - src/orbit/agent/external/checkout_tree.py
  - src/orbit/agent/domain/unchecked_work.py
---

# How work lands

When a task passes verification, orbit commits its work in the coder's checkout, the mirror
checkout `<state>/checkouts/<workspace-id>/coder` (see [Where tasks run](worktree.md)), the
agent's summary as the subject (its first line that isn't a `Concern:` line; concerns go to the
commit's review instead, see [Lens reviews](../reviews/lens-reviews.md#what-a-lens-reviewer-reads))
and the task as the body, and fast-forwards the base to it, so the
commit appears on your branch and in your checkout (`⇢ Merged into the base branch.`). If you committed to the base in the meantime, the work is
rebased onto your commits and, if its role is verified, verified again before merging, its step
containers binding a copy of Orbit's spec folder built afresh from the base it was rebased onto,
with the proofs the task carries, and dropped once the recheck ends, and running those proofs
again before the task checks (see [A run's mounts](../habitats/mounts.md#making-them) and
[Finding proofs](../reviews/proofs.md#verifying-a-claim)); work held back under a merge hold and a
paired side are rechecked the same way. If that fails, a fresh agent fixes it. If the copy can't
be made, its write or seat or git failing or the carried proofs unreadable, the recheck doesn't
run and the work doesn't land: it stays on `orbit/coder`, the task ends unverified with no fix
queued (`Orbit couldn't make its copy of the spec folder for the recheck after rebasing, so the
work didn't land; it is on orbit/coder: <error>`), held-back work is reported `rebased` with
that detail and no longer waits, and a paired side is parked again with a fix as for a failed
recheck. Git failing to tell what the work changed for the recheck, its base unfound or the
mirror's sync failing as the checks the work adds are read, ends the same way, worded `Orbit
couldn't tell from git what the work changed for the recheck after rebasing, so the work didn't
land; it is on orbit/coder: <error>`, rather than as a failed `.orbit/config.toml` step. Telling whether there's anything to commit runs no external diff
(`git diff --cached --quiet --no-ext-diff`), so a `diff.external` in your config can neither fail
the commit nor claim a change.

Landing first catches the mirror up with your repository and fetches it into the checkout, so
the checkout sees the current base; rebases `orbit/coder` onto a moved base there; then fetches
the checkout's `orbit/coder` into your repository and fast-forwards the base, and once merged the
mirror fetches the new base. Work that can't be merged stays on `orbit/coder` in the checkout, and
leftover changes in its stash.

## When it can't be merged

When it can't be merged, it stays committed on `orbit/coder` and the conversation says why
(`⚠ Not merged …`); orbit tries again after the next task:

- `conflict`: it conflicts with your commits. Merge `orbit/coder` yourself.
- `blocked`: uncommitted changes in your checkout are in the way. Commit or stash them.
- `detached`: you started orbit on a detached HEAD, so there's no branch to merge into.

A landing that changes the habitat's
Dockerfile, or chooses another, is refused before it merges: only the habitat builder changes it
(see [The habitat builder](../habitats/builder.md#the-role)). That's a landing whose changes
include the habitat's Dockerfile; whose own commits change which Dockerfile habitat detection
would pick, between the work's start and its head, such as a root `Containerfile` added beside a
root `Dockerfile` habitat, or a configured `[habitat] dockerfile` that wasn't tracked added (even
one only your checkout's config names); or that
changes `[habitat]`'s `dockerfile`, `target` or `allowed_hosts`
in `.orbit/config.toml`, refused `Only the habitat builder changes [habitat]'s dockerfile, target
and allowed_hosts in .orbit/config.toml; ask for what you need with needs_habitat.` Other config
changes, `[habitat] inputs` among them, land. A landing that changes the spec folder other than
to Orbit's copy, or the `[spec]` setting, is refused the same way, beside the habitat's refusals,
as the claim refuses it (see [Finding proofs](../reviews/proofs.md#at-the-landing)): `spec/bug-regression/test_x.py
is in the spec folder, which only Orbit changes; undo your change to it. If a spec test stands
in your way, appeal it with appeal_spec.` Orbit checks what would reach the base,
every commit from the base to the tree's head, so a change can't slip through with a later
landing. A task carrying proofs has Orbit's copy of them, and the folder's marker when it gains a
command, written into the folder just before it's committed, so they land in the same commit as
the fix; a landing that creates the marker, or adds a subfolder's command to it, publishes a
notice naming the commands it added for your CI (see [Finding proofs](../reviews/proofs.md#landing-with-the-fix)). The commits that made the change are set aside: taken off `orbit/coder` and kept under
`refs/orbit/set-aside/<commit>`, the tip they were taken from, in your repository and in the
checkout, so the work is never lost and the next task starts without it.

- When the task's own commits made the change, the task ends unverified, `Only the habitat builder
  changes the habitat Dockerfile; ask for what you need with needs_habitat.` (or the config's or
  the spec folder's refusal), with no fix queued,
  and its commits are set aside. Work waiting beneath it under a merge hold stays waiting.
- When the change is in the commits beneath the task's own, such as work that waited under a
  merge hold beneath a fix, those commits are set aside, each waiting piece told of as `blocked`
  with that reason, and the task's own commits are replayed onto the base and land alone. They
  were verified only on top of the work set aside, so they're verified again on the base first,
  as after a rebase, carrying only the task's own proofs, not those of the work set aside:
  failing, they don't merge, and the task falls back to a fix as rebased work
  that failed does. If they conflict without the work set aside, they're set aside with it, and
  the task's merge is `conflict`, naming the ref they're kept on.
- Work that waited under a merge hold is checked the same way as the hold lifts: refused, it's
  set aside, and each piece is told of as `blocked` with that reason.

In a workspace `[habitats] pod_commands` lists, a coder's work may change the recipe to exactly the
one Orbit proved for its task, or for a task up its chain of fixes, over the base's recipe as
it is (see [Landing the recipe](../habitats/needs.md#landing-the-recipe)): it lands, held, stacked or after a
restart alike, and the repository's habitat record takes the recipe's image once it has merged. If
the base's recipe moved since the proof, the work doesn't land: it stays in the checkout, and the
task waits for the forge smith to rebase the recipe, as a need does. Held work whose base's recipe
moved meanwhile asks the forge smith again the same way as the hold lifts, or as other work lands
on top of it: its task goes back to `pending`, its commits stay on `orbit/coder` and its image is
kept, and nothing of the work waiting lands until the task's rerun lands it, the work above it
included. While another task's habitat wait is kept, that ask waits, the work staying in the tree,
until the wait clears. A hold's fix landing over such work still lands alone, but the piece whose
recipe moved goes back to `pending` the same way, its image kept, rather than being told of as
`blocked`; its commits are set aside with the work beneath and brought back onto the tree once
the fix has landed, so its rerun lands them. While another task's habitat wait is kept, the
piece is left out of the fix's landing and brought back the same way, but stays waiting with its
image kept, and asks for its rebase once that wait clears, hold or no hold. A paired task's parked work whose base's recipe moved
is parked again as its pair lands it, and its task waits for the forge smith the same way; its
rerun starts with the parked work brought back onto the tree, and parks it again with its own
(see [Landing the recipe](../habitats/needs.md#landing-the-recipe)).

## Landing and review

A commit counts toward a super review only once it has merged into the base, and is reviewed then
unless it was reviewed as it waited behind a merge hold: work that stays on `orbit/coder`, whether
it couldn't be merged or its base kept moving, is reported to review as ended without landing a
commit. While a set holds merges (see [Merge holds](../verification/merge-holds.md)), verified work
waits on `orbit/coder`. Work of a task the planner or you added, in no batch, is reviewed as soon
as it's committed waiting, and its landing books no second review; batches of fixes, paired work,
and work with reviewing off or no lens trigger listening are reviewed once they land (see
[Work waits while merges are held](../verification/merge-holds.md#work-waits-while-merges-are-held)). A [paired task](../habitats/pairs.md#the-hold)'s verified work is held with the
reason `pair-integration`: parked off `orbit/coder` under a set-aside ref until its pair passes
its integration check, then brought back (`CoderTree.replay_aside`, a cherry-pick that leaves the
tree as it was when it conflicts) and landed; a fix of it brings it back with
`CoderTree.restore_aside`, which, where the cherry-pick conflicts, applies the work's changes by a
three-way merge instead, not committed, leaving the conflicts in the files for the fix, and leaves
the tree as it was only when git can't apply them either, provider first, and reviewed once it lands. A landing that changes `.orbit/config.toml` can change the checks (see
[Checks reloaded on landing](../verification/reloading-checks.md)), each check its work adds or
edits having passed on its claim and the recheck before it lands (see
[A check the work adds](../verification/steps.md#a-check-the-work-adds)), and one that changes the habitat's inputs marks it stale and rebuilds it in the background (see
[Rebuilds after a landing](../habitats/building.md#rebuilds-after-a-landing)).

## Work is never thrown away

When a new task starts, changes a failed task left in the checkout are stashed (`git stash list`
shows them as `orbit: unverified work …`); a fallback fix carries on from the work it fixes instead
(see [Fixing failed checks](../verification/fixes.md)), and so does the next run of a task whose
work Orbit couldn't check (below). At startup orbit mentions unmerged commits
on `orbit/coder` and stashes it left behind, in the checkout and in your repository, and the snapshot
worktrees in `.git/orbit` that an older orbit, which ran reviews and named sets there, left
behind. It leaves those for you to remove with `git worktree remove`; the only worktrees orbit
makes there now are the throwaway copies in `.git/orbit/copies` that a paired integration check
runs in, each a side's parked work copied out of its tree (see [Paired
tasks](../habitats/pairs.md)).

### Work Orbit couldn't check

Checking a claim can need a checkout of Orbit's own, made from the workspace's mirror: a
fails-before check's, a proof's (see [Mirrors and checkouts](../habitats/mirrors.md)). When that
make fails (`CheckoutFailed`), the work isn't at fault, so the claim doesn't fail. The agent is
told `Orbit couldn't make a checkout of its own to check your work: <why>`, that this is Orbit's
failure and not its work's, and that its work is kept for a new agent to check again; the run
ends with the task `pending`, its reason `Waiting: Orbit couldn't check the work, which is kept
to check again` and the failure in its detail, and the run of the lane stops there, so no other
task starts and stashes the work. The task is kept in the session's `unchecked`, so a restart
keeps it too, and the lane's next run starts with it, keeping its work: its agent's prompt opens
`Your earlier attempt's work is kept in the checkout: Orbit couldn't make a checkout of its own
to check it. Confirm the work is ready, then claim it again with complete_task.`, and its claim
is checked and lands as any other. When that rerun's claim can't be checked either
(`choose_unchecked_end`), the failure is taken to last, as a full disk or a mirror that can never
fetch the commit would, and the task ends in error rather than waiting again: its reason is
`Error: Orbit couldn't make a checkout of its own to check the work again: <why>`, its detail says
the work is put aside as unverified orbit work (see `git stash list`) when the next task starts
and that editing the task runs it again, and the lane goes on to the next task. Unlike other
tasks in error, later runs leave it alone (`is_left_unchecked`) until you edit it, which runs it
afresh, so a failure that never clears runs each task at most twice. A fix ending that way
doesn't stop the run as a fix in error otherwise does (`is_ended_unchecked_again`): no `fix_failed`
stop and no note to run it again, since only an edit runs it, and the lane goes on to the next
task. As it won't run again, the merge hold waiting on it hears it unlanded
(`is_fix_left_unlanded`) and no longer counts it as a fix still to run (`is_to_run_again`), so the
hold queues a fresh fix or steps in, as for any fix that didn't land.
The task leaves `unchecked` once that run ends any way but cancelled, or once it's removed; a
rerun stopped by the owner keeps it there, to check again. A check that fails on the work itself,
and git failing to read the coder's own work, fail as before.

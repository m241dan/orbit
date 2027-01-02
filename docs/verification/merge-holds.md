---
type: concept
title: Merge holds
description: How a failing set that holds merges stops work landing on your branch until a fix lands and it passes, a paired task's own pair-integration hold, and releasing a hold by hand.
covers:
  - src/orbit/agent/domain/merge_holds.py
  - src/orbit/agent/application/merge_holds.py
  - src/orbit/agent/application/landing.py
  - src/orbit/agent/application/work_lane.py
---

# Merge holds

A [set](check-sets.md) with `holds_merges = true` failing holds merges into your branch, with a
notice: `Merges held: benchmarks failed on 1a2b3c4. A fix is queued first.` A blocking finding a merge
pass files holds merges too, until its fix is reviewed, and a proven one until its lens verifies
the fix (see [Blocking findings](../reviews/blocking-findings.md)).
Task checks never hold merges, nor does a set that only reports.

## The fix

A coder's task titled `Fix the failing set: benchmarks` goes to the front of the queue, its origin
the trigger that ran the set, its prompt listing the subjects of the commits since the set last
passed (when orbit has seen it pass since it started) and the step's output. With the `coder`
missing or disabled, the hold is set and told all the same, but no fix is queued.

A [hidden set](check-sets.md#hidden-output) holds merges only with `holds_merges = true`. Its hold
keeps no output, and its fix's prompt keeps the title, commit and commits-since parts but, in
place of the command and its output, says `The hidden step <step> failed. Its command's output
isn't shown to you: fix the behaviour the step checks, without weakening any check.` A fix queued
while the set is hidden, as configured now, says so even for a hold recorded while the set was
shown. A hold remembers whether its run was hidden, so a fix queued for a hold recorded hidden says
so too after the set is shown again, rather than offering an output the hold never kept; a hold
saved before it remembered reads as shown.

## Work waits while merges are held

While any hold is on, coders keep working: each task is verified as usual, but its work is
committed in the coder's checkout and waits there instead of merging, in order; a task's commit
lands only once it does. Work of a task the planner or you added, in no batch, is reviewed as soon
as it's committed waiting: its commit review is booked then, at the held commit, with the concerns
its coder raised, queuing the lens reviews the `review-rounds` guard covers, and isn't booked again
when it lands, though its landing still marks its findings fixed, counts toward the commit-count
triggers and fires every other `task_landed` trigger, such as the `scenarios` set, once. The
waiting work is saved before its review is booked, and the booking is saved together with its mark
on the work, and finishes even when the coder's run is stopped or the session closes meanwhile, so
a crash or stop mid-booking neither loses the work nor has it reviewed twice. A lens
review of held work reads the held commit through the workspace's mirror; one that starts after the
work landed reads the commit it landed as, rebased or not, as does one whose held commit is gone from
the mirror by then, and its merge pass, proof reruns and blocking fixes use that commit too. A
review already running keeps its checkout; held work isn't reviewed again after a rebase. Held
work that leaves the waiting list to run again, as its recipe's base moved (see
[Landing the recipe](../habitats/needs.md#landing-the-recipe)), loses its booking: the rerun's commit
is reviewed once as new work, booked as it's committed waiting again or at its landing, while the
first review stays at the commit it read and its tasks, findings and fixes run their course, a fix
finding nothing left to fix giving up as any does; work that only waits its turn to ask stays
listed and keeps its booking. Held work that doesn't land, as its merge conflicts, its recheck
fails, its changes are refused or its task is removed, leaves no review open: its booked review
closes once its own tasks end, and nothing waits on, or holds merges for, a landing that won't
come. Batches
of fixes, work with reviewing off or no lens trigger listening, and
[paired work](#paired-tasks-holds) are still reviewed when they land. A blocking finding on held
work holds merges as one on landed work does, its fix placed first and its coder starting on top of
the held work, and the fix lands together with it (see
[Blocking findings](../reviews/blocking-findings.md)). Frontends see
the holds and the waiting tasks in the session's state (`merge_holds` and `waiting_to_merge`; see
[Session state](../protocol/session-state.md)): the task list's title reads `Task list · merges held:
benchmarks failed` (several sets joined with `, `, and `· held` after it while the list is held), and
a waiting task's row ends its details line with ` · waiting to merge`.

The fix lands despite the hold, together with the work stacked beneath it, the tasks that finished
before it started; work that finishes after it keeps waiting. A fix stacked on waiting work checks that its own new
tests fail before it from the tip of that work, where its own work starts, not from the branch's
merge base, which predates the waiting work: the test files the waiting work added aren't counted
as the fix's, and its tests run with the waiting work in place. When the fix's landing rebases
the stack onto a moved base, that start moves to the rebased tip of the waiting work, just beneath
the fix's own commits; when the waiting work is refused and set aside, and the fix's own work is
replayed alone onto the base, it moves to that base (see
[Finding proofs](../reviews/proofs.md#new-tests-fail-before-the-fix)). A task stacked on waiting
work can carry a proof: the waiting work's commits are on no branch of your repository, but the
workspace's mirror fetches them from `refs/orbit/coder` and `refs/orbit/coder-head`, so the fresh
checkouts its proof and fails-before check run in are made at them (see
[Mirrors and checkouts](../habitats/mirrors.md#the-mirror)). Once the fix lands, the set runs again
on the new commit: passing lifts its hold (`Merges resumed: benchmarks passed.`), and once no hold is
left the waiting work lands, in order, a conflict handled as any merge's (see
[How work lands](../tasks/landing.md)), unless a piece carries the recipe Orbit proved for its task
over a base recipe that has moved since: then that task asks the forge smith again and nothing
lands until its rerun does (see [Landing the recipe](../habitats/needs.md#landing-the-recipe)).
Each piece that lands, beneath a fix or on its own, is told of with a `TaskMerged` naming its own
last commit, taken by the commit counts Orbit recorded for the pieces within the earliest run of
that many commits whose subjects match theirs in order, so a commit above that run reusing a
piece's subject is never named as the piece's. When no such run is found, as when a rebase dropped
a commit whose patch was already upstream or a fix's own commit became empty, each piece is matched
within the longest, then earliest, stretch of commits whose subjects are the pieces' in order, some
missing: a piece is told of as merged naming its last commit still there, a piece that lost only
some of its commits included, and only a piece none of whose commits is there isn't; the landing's
own piece stays last, so a commit above it is never named as a waiting piece's.
Waiting work that doesn't land stays in the tree, and each
piece is told of with a `TaskMerged` before the session's state stops listing it in
`waiting_to_merge`; if the work, rebased onto your commits, fails its recheck, each piece's
`TaskMerged` is `rebased`, its detail naming the step that failed (`⚠ Not merged (rebased): Lint
failed after rebasing`), or, when Orbit's copy of the spec folder for the recheck can't be made,
naming the copy and the error. Waiting work that changed the habitat's Dockerfile, but to the
recipe Orbit proved for one of the waiting tasks over the base's recipe as it is (see
[Landing the recipe](../habitats/needs.md#landing-the-recipe)), or the spec
folder other than to a proof one of the waiting tasks carries, or `[spec]`,
is refused instead: each piece's `TaskMerged` is `blocked`, `Only the habitat builder changes the
habitat Dockerfile; ask for what you need with needs_habitat.` (or the spec folder's refusal, see
[Finding proofs](../reviews/proofs.md#at-the-landing)), and the work is set aside, off
`orbit/coder`, so it never lands with later work. A fix landing on such waiting work isn't refused
for it: the waiting work is set aside and told of as `blocked` the same way, but for a piece
whose recipe was proven over a base recipe that moved since, whose task goes back to `pending`
and asks the forge smith again, its commits brought back onto the tree for its rerun once the
fix's landing settles; while another task's habitat wait is kept, that piece is left out of the
landing and stays waiting, its commits brought back the same way, and asks once the wait clears,
hold or no hold (see
[Landing the recipe](../habitats/needs.md#landing-the-recipe)), and the fix lands
alone, replayed onto the base and verified again there first, with only its own proofs, so the hold can lift; a fix that
fails there doesn't merge, and falls back to a fix of its own; a fix that conflicts without the waiting work
is set aside with it, its merge `conflict`, and the next fix starts from the base (see
[How work lands](../tasks/landing.md#when-it-cant-be-merged)).

## Paired tasks' holds

A [paired task](../habitats/pairs.md#the-hold)'s verified work is held on its own, with the
reason `pair-integration`, until its pair passes its integration check: it's parked off the
coder's tree rather than waiting in it, so it holds only that task, and the workspace's other
work lands as usual. The session's `merge_holds` show it beside the sets' and findings' holds,
with the pair's id as its `set` and the parked commit as its `commit`. While a hold on merges is
on, a pair's landing in that workspace waits too, sending the pair back to working.

A frontend tells such a hold apart by its reason, `PAIR_INTEGRATION` from `orbit.protocol`: the
pair's integration check lifts it, and no release does.

## When the fix doesn't work

Failing again queues another fix, up to `fallback_fixes` fixes in all (the setting that caps a
task's [fallback fixes](fixes.md#falling-back)), and so does a fix that ends
without landing (it gives up, its merge conflicts, or it fails verification and the fixes carrying
on from it run out), the set's last failure handed on; past that the hold stays, with `benchmarks
still fails after 3 fixes; merges stay held. Release with ctrl+f or fix it yourself.` A fix that
ends in error, or that you stop or a crash cuts short, is left to run again, so it queues no other
fix, and none is queued for its set while it waits; but a fix in error because its rerun's claim
couldn't be checked either runs again only once edited, so it counts as ending without landing
(see [Work Orbit couldn't check](../tasks/landing.md#work-orbit-couldnt-check)). A blocking finding's hold whose fix ends in
error is left unchecked instead, and is checked again once that fix runs again and lands (see
[Blocking findings](../reviews/blocking-findings.md#a-fix-run-again)), the review that filed its
finding kept with it, so a proven finding can still be verified then. A commit of yours that makes the set pass lifts
its hold too, the next time its trigger runs it. Two sets holding at once each get their own fix,
and merges wait until both lift.

## Holds outlive restarts

Holds are kept per repository, beside the super review count, each with the commit it failed on and
the fixes tried, and a blocking finding's with whether its finding was proven, the ids of the blocking findings it holds and the batch whose review checks its fix, a fix run again included, so a hold outlives restarting orbit; a set removed from the configuration, or that
no longer holds merges, drops its hold as orbit opens, or as a landing changes the checks (see
[Checks reloaded on landing](reloading-checks.md)). The work waiting is saved with its session, so
it outlives a restart too: it still shows as waiting, and lands once no hold is left, as orbit
opens if none is left by then, with whether its review was booked as it waited and at which
commit, so a piece booked before the restart isn't reviewed again, its landing moving only the
review booked at that commit, and one saved before its booking is reviewed as it lands,
each piece's review given the concerns its coder raised (see [Lens reviews](../reviews/lens-reviews.md#what-a-lens-reviewer-reads)). Work that
doesn't merge, or leaves the waiting work to run again on a rebased recipe, forgets its concerns and
its `Interface changed:` lines; a rerun notes those its new summaries give. Switching sessions keeps the work waiting with the
session you leave: it lands once that session is open again and no hold is on, though a task of
another session landing first merges those commits with its own, and they're then told of as
landing nothing.

## Releasing a hold by hand

To release a hold by hand, say a set that's flaky, press `ctrl+f`, shown in the footer only while
a set or a blocking finding holds merges, a pair's hold not counting: it asks `Release the merge hold? benchmarks hasn't passed.` (or `the finding from
bugs-reviewer isn't fixed.` for a blocking finding's hold), `y` releases and `n`/`esc` cancels.
Releasing lifts every hold, with the notice `Merges resumed by hand; benchmarks hasn't passed.`, and
the waiting work lands, in order, as when a hold lifts by itself; the title goes back to `Task
list`. The set isn't fixed by it: the next time it runs and fails, a new hold starts, with its
notice and a fix of its own. Frontends send `ReleaseHold`, which is refused with `Merges aren't
held.` while no hold is on. A read-only orbit queues it, as the owner may start or lift holds
meanwhile, and on taking the repository over reads the holds the owner left before running it, so
the release lifts the holds on then, or is refused if none is (see
[Owning the repository](../workspaces/owning-the-repository.md)).

The [check sets and merge holds plan](../plans/00041-feature-check-sets-and-merge-holds.md) records
the requirements.

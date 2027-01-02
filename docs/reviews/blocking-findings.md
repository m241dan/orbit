---
type: concept
title: Blocking findings
description: How a blocking finding the merge pass files holds merges until a review shows it fixed, a proven one until its lens verifies it, where its fix goes, a drafting role's included, when the hold stays, and how a fix run again is checked.
covers:
  - src/orbit/agent/domain/merge_holds.py
  - src/orbit/agent/application/merge_holds.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/domain/suggestions.py
---

# Blocking findings

A task a [merge pass](merge-pass.md) files as `blocking` holds merges into your branch, as a
failing set that holds merges does (see [Merge holds](../verification/merge-holds.md)), with a
notice: `Merges held: a blocking finding from bugs-reviewer in 1a2b3c4: <title>. Its fix is queued
first.`, naming the lens that raised the first blocking finding it files and the commit reviewed.
A blocking finding on work still waiting behind a merge hold, reviewed as it was committed
waiting, holds merges the same way, its fix landing together with that work (see
[Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)).

## The fix

The task goes to the front of the queue, in a batch of its own at the review's next round, so the
work waiting to merge meanwhile can't keep that batch from closing, and it lands despite the hold,
with the work stacked beneath it, while work that finishes after it waits. Its tasks count toward
the review's cap all the same. Once it lands, its batch is reviewed as any batch is: by Bugs, Tests
and the lenses that raised its findings, or, at the last round, `review_rounds`, by the verdict-only
check of the lenses that raised them alone (see [Batches and rounds](batches.md#rounds)).

A merge pass whose role sets `suggestions = "draft"` (see
[A role's fields](../configuration/role-fields.md)) has its blocking task added as a draft at the
front of the task list, in that batch of its own, its findings filed into it; merges are held all
the same, and the notice says so: `Merges held: a blocking finding from bugs-reviewer in 1a2b3c4:
<title>. Its fix waits first as a draft for the user to accept.` Accepted, it stays first and runs
as the fix; its other suggestions are drafts at the end of the list.

## When the hold lifts

A hold remembers whether its filing named a proven finding of its lens (`proof = "proven"`) or
one proving didn't run for (`"none"`, as a hold saved before reads), and the ids of its lens's
blocking findings it was filed for (`findings`); filed again, it takes the new filing's for its
own lens, even when the filing names another lens's blocking finding first.

A proven finding's hold lifts when that review ends only if the lens verified every blocking
finding it holds there: each one's proof passed again at the batch's last commit and the lens gave
it `verify_finding(resolved)` (see [Finding proofs](proofs.md#after-the-batch-lands)), with the
same `Merges resumed` notice. Verdicts on the lens's normal findings filed into the same fix decide
nothing: a normal finding reopened beside a verified blocking one doesn't keep the hold, and a
normal one verified while the blocking one has no verdict doesn't lift it. A hold saved before it
recorded its findings lifts when the lens verified any finding filed into its fix and reopened
none. A blocking finding reopened, because its proof failed before the lens ran or the lens found it unresolved,
keeps the hold: the merge pass filing the `Reopened:` finding as `blocking` makes it the next fix,
as below, and otherwise the hold stays unchecked, as does one whose lens gave no verdict (it
didn't run, failed or was removed).

A proven finding whose proof's test an appeal removed while its fix ran keeps its hold the same
way: the appeal retires the proof but leaves the finding filed, so its lens is briefed on it at the
fix's batch review, the proof worded as retired, and its `verify_finding` decides the hold as for
any proven finding (see [Appeals](appeals.md#answering)).

For a hold proving didn't run for, when that review ends, the hold lifts (`Merges resumed: the finding from bugs-reviewer is fixed.`)
unless its merge pass files another blocking task from that lens's findings: a review that found
nothing, that lens finding nothing blocking, and a merge pass dismissing the finding or filing it
as `normal` all lift it, and the waiting work lands, in order.

Another blocking task from that lens keeps the hold and becomes the next fix, first in a batch of
its own, up to `fallback_fixes` fixes in all; past that it's filed as a normal suggestion, at the
end of the review's batch, and the hold stays: `The finding from bugs-reviewer still holds after 3
fixes; merges stay held. Release with ctrl+f or fix it yourself.`

If no review by that lens can check a hold proving didn't run for, as when its batch is past `review_rounds`, or at it and
that lens has no `verify_finding`, that lens's
triggers are disabled or don't fire on a batch, that lens's task in the review doesn't complete,
that lens finds something blocking and no merge pass completes to decide it (it fails, gives up or
is cancelled), or the fix ends without landing (it gives up, ends in error, or its chain of fixes
runs out), the hold stays too: `The finding from bugs-reviewer can't be checked by a review; merges stay held.
Release with ctrl+f or fix it yourself.`

A blocking finding the merge pass dismisses, or files as `normal`, holds nothing, and normal
findings never hold merges.

Only a blocking finding that is `proven`, or that has no proof state because proving didn't run
for it, can block (see [Provers](provers.md)): the merge pass can file an `unproven` or
not-applicable one only as `normal`, and a blocking task naming several blocking findings holds
merges only for the lenses of those that qualify, so a task naming a proven finding of Bugs and
an unproven one of Security holds for Bugs alone. A review proving didn't run for blocks exactly
as before.

## A fix run again

An unchecked hold is checked again when its fix, or a fix carrying on from it, runs again and
lands: as you edit it, requeue it or run a fix that ended in error again, orbit puts it in a fix
batch of its own, as a new fix (Domain's `decide_reopened_fix`), with the notice `The finding from
bugs-reviewer will be checked again by a review once its fix lands.` Once it lands, that batch's
review decides the hold on the same evidence as the first time: a hold proving didn't run for
lifts as its lens completes and either finds nothing blocking or a merge pass decides what it
found, and a proven one only once its lens verifies every blocking finding it holds, filed into
that fix. A fix that ends in error again leaves the hold unchecked again, with the same notice as
before, and a fix that's never edited, requeued or run again leaves it unchecked until you release
it. The hold and the batch are kept as a new fix's are, so a
restart between the two keeps the check. So is the review that filed the finding: its findings are
kept, though its batch and the fix's have closed, while a blocking finding's hold waits on a fix
they were filed into, or one up that fix's chain of fixes (`kept_groups`, over `MergeHolds.fixes`),
so the fix's review can brief its lens on its own finding and accept its verdict; while the holds
saved before a restart are still to be read, no review's findings are let go. Once the hold lifts
or is released, those findings go with their batches as any closed review's do.

## A fix whose proofs already pass

A blocking task whose carried proofs all pass at the base before its coder starts ends `completed`
without landing anything (see [Finding proofs](proofs.md#already-fixed)): its findings are `fixed`,
and the holds it is the fix for lift there and then (`Merges resumed: the finding from
bugs-reviewer is fixed.`, Domain's `decide_proven_fix`), as a review showing a landed fix worked
would lift them, since there's no commit for a review to check.

## Beside the sets' holds

Finding holds sit beside the sets': merges wait until every hold lifts, two blocking findings hold
separately, and `ctrl+f` releases them all, the notice naming what isn't done (`Merges resumed by
hand; stress hasn't passed and the finding from bugs-reviewer isn't fixed.`). They're kept per
repository with the sets' holds, so a restart restores them. The task list's title reads `Task list
· merges held: blocking finding`, or `merges held: stress failed, blocking finding` with a set
holding too; frontends see each as a `MergeHold` whose `set` is the lens and whose `finding` is the
task's title (see [Session state](../protocol/session-state.md)).

The [lens reviews and schedules plan](../plans/00042-feature-lens-reviews-and-schedules.md)
records why a hold lifts once a review shows the fix worked, and the
[proven findings plan](../plans/00106-feature-proven-findings.md) why a proven finding's hold
waits for its proof and its lens's verdict, and why it also lifts with no review when the fix's
proofs already pass at the base.

---
type: concept
title: Batches and rounds
description: How a review's suggestions form a batch that gets a narrow review, how rounds stop the loop with a verdict-only check at the last, and the caps and lists that keep reviews from repeating work.
covers:
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/domain/suggestions.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/external/triggers/triggers.toml
---

# Batches and rounds

Suggestions from one review form a **batch**. When every task in a batch has finished, the batch's
commits are reviewed together, which may suggest more.

## The narrow review

A batch of fixes gets a **narrow review**: the `bugs-review` and `tests-review` triggers review
every batch whose commits change code, as `code-changed` decides (see
[Guards](../triggers/guards.md)), so a batch whose fixes touched only docs gets no Bugs or Tests
review. `fit-review`, `logic-review`, `security-review` and `performance-review` are guarded by
`raised-finding`, so each reviews a batch only if its lens raised a finding the merge pass filed,
or merged, into one of the batch's tasks, leaving out a finding reopened because its proof failed
again before the review (see [Finding proofs](proofs.md#after-the-batch-lands)); Logic, Security and Performance are guarded by
`code-changed` too, so they also need the batch to change code, while Fit doesn't. A fix that
joined the batch because a task in it failed verification carries the findings of the task it
fixes. So a batch filed from a Fit and a Bugs finding is reviewed by Fit, Bugs and Tests if its
commits change code, and by Fit alone if they don't, then by the merge pass if they found
anything; one filed only from a Tests finding is reviewed by Bugs and Tests if its commits change
code, and by no lens if they don't.

A batch filed from a super review's findings is reviewed the same way: `super-fix-review` queues
the super review's lens reviewers that raised one of its findings (see
[Super reviews](super-reviews.md)), reading the batch's diff, so a batch filed from a Drift finding
is reviewed by the `drift-reviewer`, and by Bugs and Tests if it changes code, and not by the `style-reviewer` or
`scaling-reviewer`.

## Rounds

To keep this from going on forever, each batch is a round further from your own work, whichever
lenses reviewed the batch before it, and once the batches reach `review_rounds` (default 3) review
pauses, with a note in the conversation (given again when you open a session whose review is
paused); it resumes with the next commit from one of your tasks.

The batch at the last round, `review_rounds`, still gets its lenses' verdicts on the findings it
fixed, by a **verdict-only check**: the planner records the scope on the batch's review job as it
plans the round (`find_round_scope`), and both the lenses it queues and the refusal of their
`report_finding` read that recorded scope, so a later change of `review_rounds` doesn't move a
round already planned. Its landed proofs run first, as for any
batch review, then each lens that raised one of those findings, and holds `verify_finding`, gets
one task, from the trigger that queues it for batch reviews, briefed with its own findings alone
(`VERDICT_CHECK_TEMPLATE`): no diff, no other lens, no review of anything else (see
[Lens reviews](lens-reviews.md#verdicts-on-your-own-findings)). Its `report_finding` is refused
with `This is a verdict-only check of fixes at the last round: give verdicts, report nothing new.`
Findings it reopens, and those whose proofs failed, go to a merge pass as for any batch review,
briefed, as its provers are, from their own triggers' prompts: only the lens round reads the
scope to brief with the verdict check. The
tasks it files join a batch past the last round, which isn't reviewed. Review pauses as the check
is queued, with the same note. A batch at the last round with no such findings gets no tasks and
pauses as before.

## The cap and repeats

A review may suggest at most `review_suggestions` tasks (default 5), and a suggestion is refused
when any task on the board, whatever its status, or any of the session's last 500 accepted
suggestions (`MAX_ACCEPTED_TITLES`) has the same title (compared on one line, ignoring case and
spacing; a reworded repeat gets through). The board is checked first; a title accepted again
counts as the newest, and the oldest past the 500 is forgotten, so it may be suggested again. With
the defaults, one of your commits can lead to at most 15 suggested tasks.

Each reviewer is also told the titles of the tasks still queued or running, so it can steer clear
of them (other than the reviews orbit queues for itself), and the subjects of the commits that
merged into the base after the last one it reviews, as they stand when the review starts, or starts
again after a pause (the first 40, oldest first, the rest counted), so it can check its findings
against work that may already have dealt with them, even work that landed while the review waited
its turn; a super review is told what landed since the last super review instead, and a review
whose list git can't give goes ahead without it.

## Removing tasks

Removing a suggested task drops it from its batch, which is then reviewed without it (or closed, if
nothing in it landed). Removing a queued review depends on whether its review is still filling the
batch alongside other reviews: a lens review of a landing shares a group with the other lenses and
the merge pass, and while that group is still filling the batch, the removed review only counts as
ended, and the batch stays open for the rest of the group. Otherwise
removing the review closes the batch it would have suggested into, as if it had suggested nothing.

The [review loop repeats plan](../plans/00024-bugfix-review-loop-repeats.md) records why reviews
check every task on the board and are told what's queued and what landed.

---
type: plan
title: Fix work gone requirements
status: in-progress
date: 2026-12-07
---

# Fix work gone requirements

The requirements agreed for telling whether a fix task's coder tree still holds the work it fixes;
the tasks below build them.

## Goal

A fix task gives up before an agent starts when the work it fixes is gone from the coder's tree
(`Gave up: The work it fixes isn't in the coder's tree any more; look for it in git stash list.`),
so the task it fixes stays ❗ rather than being completed by a fix that ran on a tree without it.
`CoderTree.holds_work` decides that by "changes, or commits the base branch lacks". While merges
are held, other tasks' verified commits wait on `orbit/coder`, so the tree always has commits the
base lacks, and a fix whose work was stashed runs anyway. It changes nothing, passes, and completes
the task it fixes with its work still in a stash. That happened to a web-app task on 2026-12-06.
Done when a fix whose work was put aside gives up while other tasks' commits wait on `orbit/coder`.

## Behaviour

1. A fix holds its work when the coder's tree has uncommitted changes, or a commit the base lacks
   that isn't one of the commits of tasks waiting to merge (over "any commit the base lacks":
   commits other tasks left waiting under a merge hold, or unmerged, aren't the fix's work).
2. A fix of work that was committed and then failed its recheck after a rebase still holds its
   work: its own commit counts.
3. With no tree, the fix runs as before.
4. The give-up message and the ❗ left on the task it fixes are unchanged.

## How it will be built

1. This record.
2. The check: `CoderTree.holds_work` (or `WorkLane._holds_fixed_work`) leaves out the waiting
   tasks' commits; `GitTree`, the test fake and the contract tests follow; `docs/verification/fixes.md`
   says so; this record's `status: done`.

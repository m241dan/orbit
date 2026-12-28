---
type: concept
title: Lanes
description: A role's lane, which runs its agents one task at a time beside the other lanes, or as many as its slots allow, and when each lane starts its tasks.
covers:
  - src/orbit/agent/domain/role_lanes.py
  - src/orbit/agent/application/lanes.py
  - src/orbit/agent/application/lane_runner.py
  - src/orbit/agent/application/work_lane.py
---

# Lanes

A role's `lane` is the lane that runs its agents, a plain name of letters, digits, `-` and `_`.
Each lane of the enabled roles that aren't conversational runs the next task on the task list
whose role is in it, beside the others: one at a time, but for the review lane, which runs up to
`review_slots` at once (see [Lens reviews](../reviews/lens-reviews.md)), and the scenario writer's
lane, which runs up to `scenario_slots` at once, 1 by default. The built-in roles use `work`,
`review`, `planner`, `experimenter`, `habitat`, the habitat builder's (see
[The habitat builder](../habitats/builder.md)), and `scenario`, the scenario writer's (see
[Hidden scenarios](../verification/scenarios.md)), which the arbiter shares, so neither ever
takes a coder's slot.
`scenario_slots` follows the `scenario-writer` into whichever lane it's moved to; with the writer
disabled, no lane has them.

## When a lane starts its tasks

The lane whose roles merge (`work` for the built-in roles; `work` too if none does) runs its tasks
when you press `ctrl+r`, and `ctrl+s` holds it. Every other lane, such as `review`, starts a task
as soon as one is queued for it (added, accepted or edited), and `ctrl+r` runs what waits there
too; `c` on one of its agents in the agents pane stops just that agent's task, the protocol's
`CancelTurn` for the lane stops every task running in it, and either way the lane goes on with the
tasks still waiting.

While the work lane waits out a runtime's usage limit or outage, no lane starts a task whose role
runs on that runtime; each runs its tasks on other runtimes meanwhile, and the ones it skipped
once the pause ends or `ctrl+s` cancels its wait (see [Pauses](../tasks/pauses.md)).

## Where lanes show

Each lane shows in the Snapshot's `busy`, by name. On the web app's task list, each task is tagged with its
role, then its lane when that isn't `work`, and `L` narrows the list to each lane in turn (see
[The web app's task list](../web/task-list.md#rows)).

## The review lane

Orbit's reviews run in one lane, the one the enabled review roles (the lens reviewers, per-commit
and the super review's, the knowledge reviewers and the `reviewer`) share, so the config is
refused, naming them and their lanes, if they're in different lanes, the merging lane included; a
disabled one can be in any lane. With the `reviewer` disabled, reviews run in the first enabled
review role's lane: the per-commit lens reviewers first, then the super review's, then the
knowledge reviewers.

The `prover` is a review role too, but it follows the review lane rather than leading it: it
isn't counted by the one-lane rule, so a config moving the other review roles to another lane and
leaving the prover on `review` is valid, and it doesn't choose the review lane. Its tasks run in
the review lane, whatever its own `lane` says; only while no other review role is enabled, when
there's no review lane, do they run in its own lane. The rule that no enabled role that isn't
conversational may share an enabled conversational role's lane judges the prover by the lane its tasks run in, so a conversational
role may sit in the prover's own `lane` while the review lane is elsewhere, and clashes with the
prover in the review lane while the prover is enabled.
The Catalog lists the prover in the lane its tasks run in, the review lane, in its workspace's
`agents` and the merged list alike, so a frontend tags and narrows its tasks by the lane they run
in rather than by its own `lane` (`find_listed_lane`, which leaves a conversational role in its
own lane).

## Lanes and other roles

There's one worktree, so every enabled role with `workspace = "worktree"` must share one lane, and
no enabled role that isn't conversational may share an enabled conversational role's lane (see
[Rules across a role's fields](role-rules.md)). The built-in `coder` and `overview-writer` both
work in the worktree, in `work`, so a project moving the coder to another lane moves the overview
writer with it, or disables it. Conversational roles that share a lane take turns
in it (see [Conversational roles](conversational-roles.md)).

The [lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) records the requirements.

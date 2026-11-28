---
type: concept
title: The auto depth
description: The planner's auto depth, where you prompt once and steer after, it asks only for the goal's definition of done, and proposes its tasks in the same turn, in phases.
covers:
  - src/orbit/agent/external/instructions/planner-auto.md
---

# The auto depth

At the `auto` depth you prompt once, and your later messages steer. It's one of the planner's
depths (see [How deep the planner asks](depth.md)): set it as `[roles.planner] depth = "auto"`,
or pick it for the session with `ctrl+e`, whose picker offers it after `product`. Its text is
`planner-auto.md`, which the planner is told after its instructions as with every depth.

At `auto` the planner:

- asks no questions and waits for no confirmation, with one exception: when your first message
  for a goal doesn't say how you'll tell it's done, it asks exactly one question first, the
  definition of done, with its own proposed definition as the recommendation, worded so "yes"
  accepts it. Then it asks nothing more. A goal that states its definition of done is planned
  straight away;
- settles every question and edge case it would have asked with the option it would recommend,
  preferring the least destructive;
- posts no requirements or outline for confirmation: once it has nothing left to settle, it
  proposes the tasks in the same turn, and the plan's record lists every decision and the
  definition of done;
- plans a large goal in phases, proposing only the first phase's tasks, and plans the next phase,
  checks the goal against its definition of done, or handles the tasks that failed, as it hears
  what landed;
- ends each turn with one line listing the decisions it made, and names there what can't be done
  without you, as it never bypasses a refusal or a limit.

Its drafts are drafts as at any other depth (see [The planner's drafts](drafts.md)): you accept
and run them.

The [auto depth plan](../plans/00056-feature-auto-depth.md) records the requirements.

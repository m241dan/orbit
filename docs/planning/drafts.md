---
type: concept
title: The planner's drafts
description: How the planner proposes tasks as drafts, the skills a draft names, the tools it fixes its drafts with, finish_goal, and accepting them.
covers:
  - src/orbit/agent/application/planner.py
  - src/orbit/agent/domain/board.py
  - src/orbit/agent/domain/tools.py
  - src/orbit/agent/external/mcp_host.py
---

# The planner's drafts

The planner breaks the goal into small tasks, proposing each with `propose_task` (a title is
required, and kept to one line). Its optional `skills`, a list of skill names, gives the task the
skills its coder needs beyond its role's: the language and kind of the code it changes, and the
project's skills that bear on it, which the planner chooses from the catalogue under `## Skills
you can give tasks` in its instructions (see [Delivering skills](../skills/delivery.md)). The draft's
`skills` is that list, each name once, in the order given, and none without it; a name that isn't
a skill refuses the whole call, adding nothing (`Task skills names pyton, which isn't a skill; the
skills are application, code-style, …`).

While `orbit serve` serves other workspaces, the planner also has
`propose_paired_task`, which proposes two drafts at once, one here and one in another
workspace, landing together; its instructions say to pair only when one side's checks can't
pass without the other's change, and to split every other change into separate tasks (see
[Paired tasks](../habitats/pairs.md)).

## Fixing its drafts

Its drafts' tools come with `propose_task`: `list_drafts()` gives one `<id> · <title>` line for
each of its drafts you haven't accepted, in list order (`You have no drafts.` with none), and
`read_draft(task_id)` gives one's id and title, a blank line and the rest of its prompt. It's
refused a task that isn't there (`No task with id '99'.`), one it didn't propose (`Task 2 isn't
one of your drafts.`), and one of its own you accepted or edited (`Task 4 isn't a draft any more;
the user accepted or edited it.`).

`edit_draft(task_id, title, prompt)` replaces one's title and prompt, keeping it a draft in its
place (`Edited draft task 5.`; a blank title is refused with `A task needs a title.`), and its
row's details then show ` · edited by <role>` until you accept or edit it;
`remove_draft(task_id)` withdraws one (`Removed draft task 5.`), and a draft side of a
[pair](../habitats/pairs.md) takes the other side's draft and the pair with it, and `move_draft(task_id, before)`
puts one right before `before`, another of its drafts, or at the end of the list without `before`
(`Moved draft task 5 before 3.`, `Moved draft task 5 to the end.`), leaving it as it was
otherwise. All three are refused as `read_draft` is, for `before` too, and a move before itself is
refused (`A draft can't move before itself.`).

`finish_goal(summary)` comes with them, and marks the goal done at the `auto` depth (`Marked the
goal done.`), so orbit stops waking the planner for further phases and says the goal is done
once the session is idle and the goal's approved scenarios pass; the reply names those still to
pass, and the call is refused while one covers a task of the goal that didn't land (see [The auto
depth](auto-depth.md#holding-the-goal-open-on-its-scenarios)). It's refused for any other
role, and for the planner at any other depth (`finish_goal works only for the planner at the
auto depth.`). A role's `tools` naming a draft tool, or `finish_goal`, is refused (`read_draft
comes with propose_task; list that instead.`).

## Accepting drafts

Proposals appear in the task list as 📝 drafts, with the `coder` role's default settings, and,
but at the `auto` depth, never run on their own: on the task list, `a` accepts the highlighted
draft (or edit it with `enter` and save, which accepts it too), and `x` removes it. Accepted tasks
run with the rest when you press `ctrl+r` (see [Running the task list](../tasks/runs.md)). At the
`auto` depth orbit accepts and runs the drafts of each planner turn that completes (see
[The auto depth](auto-depth.md)). A draft that's a side of a
[paired task](../habitats/pairs.md#accepting-and-removing-a-pair) accepts the other side's with
it, and is refused, both left drafts, when the other workspace's coder is disabled or its habitat
isn't ready.

The [role fixes drafts plan](../plans/00034-feature-role-fixes-drafts.md) records the draft
tools' requirements, and the [skill delivery plan](../plans/00037-feature-skill-delivery.md) the
skills a task names.

---
type: concept
title: What a task's row shows
description: A task row's status icon, role and lane tags, details line of model, tools and skills, and narrowing the list to one lane.
covers:
  - src/orbit/tui/tasks.py
  - src/orbit/tui/view/tasks.py
  - src/orbit/tui/view/common.py
---

# What a task's row shows

The task list belongs to the open session, which orbit saves as you go (see
[Saving sessions](../sessions/saving.md)); how it keeps the running task in view, and is held and
let go, is in [The task list follows the running task](../tui/task-list.md).

## Status

Each row of the task list starts with its task's id, the number the planner's tools and orbit's
messages use for it (`128. ⏳ Add a flag  coder`), then its status: 📝 a draft the planner
proposed, ⏳ pending, ◜ running (spinning), 🔍 verifying, ✅ done, ❗ failed verification, 🏳 the
agent gave up, 🛑 cancelled, ❌ failed. A task that failed, gave up or stopped shows why on a line
under it (`↳ Unit tests failed`), cut to the list's width; `f` shows it in full (see
[Why a task ended](why-a-task-ended.md)). While its agent fixes a failed check, the row shows
`fix 1/5`, `fix 2/5`, … (see [How an agent runs a task](agents.md)). A fix task is indented under
the task it fixes, showing its own id (`   131 ⏳ Fix failing check: Unit tests`; see
[Fixing failed checks](../verification/fixes.md)). What a task has spent shows on its details line
(see [The details line](#the-details-line)).

## Role and lane

Each task shows its role as a dim tag after its title, then the lane the role runs in when that
isn't `work` (`128. ⏳ Review the change  bugs-reviewer · review`); a coder task shows `coder`, and a
task whose role is no longer in the workspace shows just the role's name (see
[Lanes](../configuration/lanes.md)). With the list active,
`L` narrows it to one lane: all tasks, then each lane its tasks run in, in the order the roles are
listed, then all again. While narrowed, only that lane's tasks show, by the same ids, and the title names the lane: `Task list · review`, or `Task list · held · review` while
held. Opening a session shows the whole list again.

## The details line

Under a task's title, its row's dim details line says what applies to the task, in this order,
each part after the first joined with ` · `, and leaves out any that doesn't apply:

1. Its settings: its model and workspace level, followed by ` + web` with web access.
2. The fix its agent is on (`fix 1/5`; see [Fixing failed checks](../verification/fixes.md)).
3. What it has spent (`1.2M tok · $0.84`), or `usage unknown` (see
   [What tasks spend](spending.md)).
4. That it's waiting for a coder, on the task about to run while the session's run waits for one
   (see [Taking turns](taking-turns.md)).
5. `edited by <role>`, on a draft the role that proposed it edited (see
   [Drafts](../planning/drafts.md)).
6. Every skill the task's agent gets, as it's given them at launch: its role's before a `+`, then
   the task's own and those the project's `[[skills]]` entries map, each once (`read · skills:
   code-style, review-bugs + python, application, layers, orbit`). With no role skills there's no
   `+` (`opus · shell + web · skills: python, application`), and with no skills at all the row
   says nothing of them. Drafts and pending tasks show them too. The skills follow the current
   configuration: a running or finished task shows what an agent started now would get, and a
   task whose role is gone shows just its own and the mapped ones.
7. `waiting to merge`, while a set holds merges and the task's verified work waits to merge (see
   [Merge holds](../verification/merge-holds.md)).

## Keys

With the list active, `j`/`k` move, `enter` edits a task or adds one on `+ new task` (see
[The task editor](task-editor.md)), `a` accepts a draft, `x` removes a task, `f` shows why a task
failed or stopped, `L` narrows it to each lane its tasks run in, in turn, then shows them all
again, and `esc` leaves, the list still held.

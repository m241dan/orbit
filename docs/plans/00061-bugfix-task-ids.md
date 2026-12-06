---
type: plan
title: Task ids requirements
status: in-progress
date: 2026-12-06
---

# Task ids requirements

The requirements agreed for numbering tasks by their ids in the TUI and the web app; the tasks
below build them.

## Goal

The user and the planner talk about tasks by number, but they see different numbers: the planner's
tools (`list_tasks`, `read_task`, drafts) and orbit's own messages (`Task 128 isn't one of your
drafts.`) use each task's id, while the TUI's task list numbers its rows by position (`182.`), and
its fix tasks by outline (`2.1`). After hundreds of review tasks the two drift far apart. Done when
the task list, the conversation's task headers and the "why it ended" view show each task's id,
so a number the planner names is the number the user sees, in the TUI and the web app alike.

## Behaviour

1. Each task-list row starts with the task's id: `128. ⏳ Add a flag  coder` (over positional
   numbers: they change as tasks are added and match nothing the planner or orbit says).
2. A fix task stays indented under the task it fixes, showing its own id (`   131 ⏳ Fix failing
   check: Unit tests`) (over an outline number such as `128.1`: a second numbering no tool or
   message uses).
3. The conversation's task header reads `Task <id>: <prompt>`, as it already does for a task not on
   the list.
4. `f`'s "why it ended" view names the task by its id.
5. Narrowing the list to a lane (`L`) shows the same ids.
6. The web app numbers its task headers, and later its task list, the same way.

## Out of scope

- Changing how ids are handed out, or the protocol: `TaskState.id` already carries the id.
- `docs/overview.html`, which the overview writer regenerates.

## How it will be built

1. This record.
2. The TUI: `orbit.tui.view.tasks` drops `task_numbers`, and rows, the why view and
   `orbit.tui.view.progress`'s task headers use `TaskState.id`; the docs follow.
3. The web app: `web/src/view/progress.ts` drops `taskNumbers`, and task headers use the id; the
   web plan's task list follows decision 1 and 2 of this record when it lands; this record's
   `status: done`.

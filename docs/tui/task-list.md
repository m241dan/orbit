---
type: concept
title: The task list follows the running task
description: How the task list keeps the running task in view, is held when you take it over, and lets go again.
covers:
  - src/orbit/tui/tasks.py
  - src/orbit/tui/view/tasks.py
---

# The task list follows the running task

A long task list doesn't hide the work in progress: the list keeps the running task in view by
itself, until you take it over, and lets go again when you're done looking. The task list belongs to
the open session (see [What a session holds](../sessions/what-a-session-holds.md)); what its rows
show is in [What a task's row shows](../tasks/task-rows.md).

## The active task

The active task is the topmost task on the list whose status is `running` or `verifying`: coder
tasks and reviews alike, in any role. If no task is running or verifying, there is no active task.

## Following

The list follows by default: at startup, and after switching sessions. While following, it scrolls
just enough to keep the active task in view, with the row above it where there's room, and only
when the active task would otherwise be out of view, so it doesn't jump on every change. With no
active task, a following list stays where it is.

## Activating and holding

`enter` with the Task list window selected activates the list and starts the highlight on the
active task if there is one, otherwise on the first row. Activating the list holds it, and so does
scrolling it with the mouse wheel; orbit's own follow scrolling never holds it. A held list doesn't
scroll by itself, and its title reads `Task list · held`. The first `esc` leaves the list still
held, with its highlight where it was.

## Letting go

`esc` again, with the Task list selected and nothing active, lets go: the list scrolls to the
active task at once and follows it again, and the title drops `· held`. Switching sessions lets go
too, leaving list mode first if the list was active. This "double escape" mirrors the
conversation's held entry and its second `esc` (see [The conversation](conversation.md)); the two
presses are separate steps, however far apart. Hiding the sidebar needs no special case: the list
just keeps following.

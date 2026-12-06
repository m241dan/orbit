---
type: concept
title: The web app's task list
description: The sidebar's task list in the web app, its rows by task id with fix tasks indented, the details line, following the running task, holding and letting go, narrowing to a lane, the "why it ended" modal, and hiding the sidebar with ctrl+b.
covers:
  - web/src/view/tasks.ts
  - web/src/state/taskList.ts
  - web/src/control/task-keys.ts
  - web/src/ui/TaskList.tsx
  - web/src/ui/WhyModal.tsx
  - web/src/ui/scrolling.ts
---

# The web app's task list

The web app shows the task list of the session it views in a sidebar on the right of the
conversation, its detail pane and the prompt, as the TUI lays them out (see
[The task list follows the running task](../tui/task-list.md)). The sidebar's agents pane and
panels come later.

## Rows

Each row reads as the TUI's does (see [What a task's row shows](../tasks/task-rows.md)), its rules
ported into `web/src/view/tasks.ts`:

- The task's id, its status icon, its title (the prompt's first line), and a dim tag naming its
  role, then its lane when that isn't `work` (`40. ❌ Review it  reviewer · review`). A running
  task's icon is the spinner, turned by CSS, so nothing redraws its row to animate it.
- A fix task is indented under the task it fixes, showing its own id (`13 ⏳ Fix failing check:
  Unit tests`).
- A dim details line under the title: the task's model and tools, `fix 1/5` while its agent
  fixes a failed check, what it spent or `usage unknown`, that it waits for a coder, for its
  checks' slot or for memory, as the session's activity says, `edited by <role>` on a draft a role
  edited, every skill its agent gets (its role's, a `+`, then its own and the project's mapped
  ones), and `waiting to merge` while merges are held and its verified work waits for them.
- Under a task that failed, gave up or stopped, why, in red (`↳ Unit tests failed`), cut to the
  list's width with an ellipsis.

The rows follow the session's `Snapshot`, then `TasksChanged` and `TaskChanged` (see
[Tasks](../protocol/tasks.md)); a `TaskChanged` redraws its task's row alone. The waits come from
the session's activity in the `Catalog` and `SessionStateChanged`, the tasks waiting to merge from
the `Snapshot` and `SessionStateChanged`, and the roles' lanes and skills and the mapped skills
from the `Catalog`. The rows update while the sidebar is hidden.

## Following and holding

The list follows the active task, the topmost running or verifying one: it scrolls as little as
brings that task's row into view, with the row above it where there's room, and only when it's out
of view. With the list selected, `enter` activates and holds it, the highlight on the active task,
or where it was, or on the first row; `j`/`k` (or the arrows) move the highlight, and `esc` leaves
the list still held, its title reading `Task list · held`. A held list doesn't scroll by itself,
however the tasks change. `esc` again, with nothing active, lets go: the list follows again,
scrolling to the active task at once. Scrolling the list with the mouse wheel holds it too, and
clicking a row selects the list, activates and holds it, and highlights that row; a double click
does nothing yet. A new `Snapshot` follows again, with all the lanes shown
(`web/src/state/taskList.ts`).

## On the active list

- `f` on a task that failed, gave up or stopped opens a modal titled by its id, `Why task 40
  failed` (`stopped` for a cancelled task), with its reason, a blank line and its details in full.
  It shows the task as it was when opened; `j`/`k` scroll it, and `esc` or its `Close` button
  closes it. While it shows, only its keys are bound.
- `L` narrows the list to each lane its tasks run in, in the order the catalog lists the roles,
  then shows them all again, the title naming the lane: `Task list · review`, or
  `Task list · held · review`.
- `a`, `x` and editing a task come later and do nothing yet.

## Hiding the sidebar

`ctrl+b` hides the sidebar, so the conversation takes the full width, and again shows it as it was
(see [Hiding the sidebar](../tui/sidebar.md)); it doesn't work while typing, and the browser doesn't
act on it. While it's hidden, `h`/`j`/`k`/`l` skip the task list, and hiding it while the list is
selected selects the conversation.

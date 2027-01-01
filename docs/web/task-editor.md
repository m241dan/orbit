---
type: concept
title: The web app's task editor
description: The web app's modal for adding and editing a task, its seven fields, the defaults a new task and a picked role bring, its keys, and how saving sends AddTask or EditTask and shows a refusal.
covers:
  - web/src/view/taskEditor.ts
  - web/src/view/edits.ts
  - web/src/view/edits.cases.json
  - web/src/state/taskEditor.ts
  - web/src/control/task-editor.ts
  - web/src/ui/TaskEditor.tsx
---

# The web app's task editor

The web app adds and edits tasks in a modal, its rules in `web/src/view/taskEditor.ts`
and `web/src/state/taskEditor.ts`. `enter` on the highlighted `New task` row of a [task list](task-list.md) a click holds, or a
click on that row once a list a click holds highlights it, opens it on a new task, titled `New task`; on a task, or from its row's menu,
on that task, titled `Edit task <id>` (`Edit task 11`), with a line under the title giving its
status, capitalised, and, for a draft a role edited, who edited it by the task list's rule
(`Draft · edited by planner`, `wordEditorSubtitle`).

A finished task comes with its title alone (see [Tasks](../protocol/tasks.md)), so opening the
editor on one first asks for its whole prompt with `ShowTask`, saying `Loading task 11…` under the
task list, and opens once it comes (`loadForEditor` in `web/src/state/app.ts`); a refusal shows
there instead.

## Fields

The editor is a dialog, its title at its head, its fields in its body, and its hint and its
`Cancel` and primary `Save` buttons at its foot. The hint shows each key as a badge:
`tab`/`shift+tab` move · `arrows` pick · `enter`/`ctrl+s` save · `esc` cancel (`TASK_EDITOR_HINT`). The seven fields, in this order:

- **Title**: the prompt's first line, which takes the focus when the editor opens.
- **Prompt**: the rest of it, in a box where `enter` adds a line.
- **Role**: the roles of the workspace's `Catalog` entry that take tasks (those that aren't
  conversational), each shown with its lane (`Coder · work`) and `personal` for a personal role;
  a task's role that isn't one of them shows by its name after them.
- **Skills**: comma-separated names (`python, application`), read on save trimmed, each once,
  with the help line `Comma-separated. The role's own skills are added.` under it.
- **Model**: a select offering `default`, then the models the session's runtime takes, as the
  `Snapshot` and `SettingsChanged` list them, each listed with the id it resolves to
  (`opus  claude-opus-5-5`); a task's model that isn't one of them comes after them. The select
  shows the model picked as its alias with that id muted beside it.
- **Effort**, beside the model: `unset`, `low`, `medium`, `high`, `xhigh` or `max`, kept on
  one row, the model's select taking the rest of the width.
- **Tool access**: the workspace level, `none`, `read`, `write` or `shell`, and a `Web access`
  checkbox beside it; the help line under it describes the level picked (`none: orbit's tools
  only` … `shell: also run commands`, `LEVEL_DESCRIPTIONS`), and changes as another is picked.

Role, effort and tool access are segmented pickers: radio groups underneath, of which the task's
is checked and shows pressed. The fields' labels and the pickers' titles show at `orbit.css`'s
field weight.

## Defaults

A new task takes the `coder` role, an empty title, prompt and skills, and the model, workspace
level and web access of the conversational role whose tab is shown, else the planner's, as the
session last reported them, with effort unset. Picking a role sets the model, workspace level, web
access and effort to that role's defaults, as the `Catalog` lists them for the workspace, except
those picked in this edit, which keep their own (a web access ticked or unticked counts as picked
too). Editing a task starts from its prompt, role, skills and settings.

## Keys

`tab` and `shift+tab` move between the fields, wrapping round from `Save` to the title, and the
arrow keys pick within a picker, and within the model select. `enter` saves, but in the prompt, where it adds a line, and on a
button, which it presses; `ctrl+s` saves from anywhere, and `esc` or `Cancel`
closes the editor without sending anything. While it's open only its keys are bound, so `?`
doesn't open the shortcut sheet over it.

## Saving

Saving a task without a title says `A task needs a title.` in the editor and sends nothing. A task that can't be edited, as the backend would refuse it, sends nothing
either: `web/src/view/edits.ts` mirrors `orbit.protocol.edits`, so a running or verifying task
reads `Task '12' can't be edited while it runs.` and a review orbit queued `Reviews can't be
edited; remove it instead.`, the id quoted as Python's `repr` quotes it; both sides' tests run
over `web/src/view/edits.cases.json`, which also holds the active statuses, so the two can't
drift apart. `enter` on such a task opens no editor and says why under the task
list, and a task that starts running while its editor is open is refused on save, in the editor.

Otherwise saving sends `AddTask`, or `EditTask` for the task edited (see
[Tasks](../protocol/tasks.md)), and the editor stays open until the control plane answers: it
closes once the command is accepted, and on a refusal stays open with the reason under its
fields, such as a model the role's runtime doesn't take or a skill that isn't one, to fix and save
again, the fields picked still counting as picked. While it waits, its `Save` button is shown as
unavailable (`aria-disabled`, kept focusable so focus stays in the editor and `tab` still wraps
round to it), and pressing it, `enter` and `ctrl+s` send nothing, so a second save on a slow link
doesn't add the task twice; a refusal lets it save again. The task list changes when the control plane
sends the new list. A new `Snapshot` closes the editor. A refusal that comes after its editor has
closed, by `esc`, `Cancel` or a `Snapshot`, shows under the task list instead, and a newer editor open by then keeps its own note (`noteOpening` in
`web/src/state/app.ts`).

---
type: concept
title: The task editor
description: The task editor's seven fields, the defaults a new task and a picked role bring, and when saving a task is refused.
covers:
  - src/orbit/tui/task_editor.py
  - src/orbit/tui/view/task_editor.py
  - src/orbit/tui/settings_pickers.py
---

# The task editor

The task list queues prompts to run later. Each task has its own prompt, role, skills, model, tool
access and effort, set in the task editor's seven fields:

- **Title**: the prompt's first line, which is what the task list shows.
- **Prompt**: the rest of it, in a box that scrolls.
- **Role**: the role whose agent takes the task, picked among the roles enabled in the session's
  workspace that take tasks (those that aren't conversational), each shown with its lane
  (`Coder · work`) and a personal role marked so (`helper · helper · personal`; see
  [Your personal roles](../../README.md#your-personal-roles)), and `coder` for a new task.
- **Skills**: the skills the task's agent gets beyond its role's (see
  [Skills](../../README.md#skills)), typed on one line as comma-separated names
  (`python, application`), where the spaces around a name are ignored, a name typed twice counts
  once and an empty field names none, as a new task starts.
- **Model**: picked as `ctrl+o` picks one (see
  [Models and their aliases](../../README.md#models-and-their-aliases)).
- **Tool access**: the workspace level, as `ctrl+l` picks it, keeping the task's web access.
- **Effort**: unset, `low`, `medium`, `high`, `xhigh` or `max`, where unset leaves it to the
  role's (see `effort` under [Roles and `.orbit/config.toml`](../../README.md#roles-and-orbitconfigtoml)).

## Defaults

A new task starts with the model, workspace level and web access of the conversational role whose
tab is shown (or the planner's), but effort unset, whatever that role's effort. Picking a role sets
the model, workspace level, web access and effort to that role's defaults, as the session's
workspace configures it, except those you've already picked in this edit.

## Keys

`j`/`k` pick a field, `J`/`K` scroll the prompt box one line at a time (whichever field is
selected), `i` types in the title, prompt or skills (`esc` stops; `enter` stops in the title or
skills and adds a line in the prompt), `enter` on role, model, tools or effort opens a picker,
`ctrl+s` saves (from anywhere, even while typing) and `esc` discards. `enter` on the task list's
`+ new task` opens the editor on a new task, and on a task, on that task.

## Saving

A task needs a title; the prompt may be empty. Its model must be one its role's runtime takes, or
saving it is refused, naming the runtime's aliases, and each of its skills must be a skill, or
saving it is refused, naming the first that isn't and listing the skills (`Task skills names pyton,
which isn't a skill; the skills are application, code-style, …`). A refused save changes nothing:
the conversation says why, and the editor opens again on what you saved, to fix and save again,
with the model, workspace level and effort you'd picked still counting as picked in this edit,
unless the task has since left the list or can no longer be edited. `enter` on a running or
verifying task, or on a review orbit queued, only shows why it can't be edited. Editing a task
makes it pending again (see [Running the task list](runs.md)).

---
type: concept
title: The conversation's tabs
description: The one timeline every agent writes into, and which tab shows each role's, trigger's and agent's work.
covers:
  - src/orbit/tui/tabs.py
  - src/orbit/tui/view/tabs.py
  - src/orbit/tui/view/tab_strip.py
  - src/orbit/tui/view/progress.py
---

# The conversation's tabs

The conversation shows everything in one timeline: each agent's own messages, headed by the
agent's id in a muted row whenever the speaker changes, its tool calls, prefixed with its id, and
its requests to orbit and orbit's replies (`agent-1 → orbit complete_task … ✓ …`) in their own
colour. Each entry is coloured by what it is: your prompts, agents' messages, tool calls and their
output, verification and notices, and errors. How entries render, and moving through them, is in
[The conversation](../tui/conversation.md).

## The tabs

The tabs above it narrow it: **All** shows everything, then come a pinned tab for each built-in
role, labelled by its name: **planner**, **experimenter**, **coder** and **reviewer**, but that of
a role whose agents start only from triggers with a `tab` (see
[A trigger's fields](../triggers/fields.md)), which with the shipped triggers leaves out **reviewer**, as
only `merge-pass` and `super-merge-pass` queue its tasks; then one for each tab the triggers name,
labelled by it, with the shipped ones **review**, which the lens reviews, their merge passes and
the fix reviews share, **super-review**, which the super review's lenses and its merge pass
share, **knowledge-review**, which the knowledge review's and the knowledge sweep's
`knowledge-reviewer` agents share, and **overview**, which the overview's `overview-writer` agents
share (see [The project overview](project-overview.md)); then one for each other conversational role the workspace you're on configures (see
[Conversational roles](../configuration/conversational-roles.md)),
such as **architect**, pinned again as you move to another workspace; the task list tags each task
with the lane its role runs in there.

The pinned tabs are there from the start and keep the whole session's history; every agent in a
role shares its tab (two coders running at once both show under **coder**), each message headed and
every other entry prefixed with its agent's id, so you can tell them apart. Every agent of a
trigger with a `tab`, in one of the roles that trigger queues, writes into that tab instead, its
messages headed by its role rather than its id, under All too (`bugs-reviewer`, `tests-reviewer`,
…, two lenses running at once both show under **review**). A task in another role that carries the
trigger's name as its origin, such as a fix a merge pass files for the coder, stays with its role,
under **coder**. Agents of one role at work in the same trigger's tab at once, such as the bugs
lenses of two landed commits reviewed side by side, are numbered in the order they started:
`bugs-reviewer`, then `bugs-reviewer 2`, which heads its messages and prefixes its other entries;
once the first exits, the next takes the bare role.

Whether the speaker changed is judged within the tab: under All, where agents interleave, messages
are headed more often. The planner's messages are never headed. Agents in any other role, such as
the startup check (`checker`), a lens reviewer from a trigger with no `tab`, or a custom role from
`.orbit/config.toml`, get a temporary tab of their own after the pinned ones, labelled by role
(`checker`, `checker 2`, …), which closes when the agent exits; their entries stay under All. A
role's tab also shows its tasks' headers (`Task 128: …`, by the task's id), verification results and merge notes, so a
coder task's whole run reads under **coder**; those of a task in a role without a pinned tab, and
the startup check's, show only under All, as do notices.

## Moving between tabs

Click a tab to switch, cycle with `tab`/`shift+tab`, or jump to the planner tab with `ctrl+t`
(again goes to each other conversational role's tab in turn, then back). A role's or a trigger's
tab starts with `●` while one of its agents is running (a conversational role's while it's
answering), and a tab with output you haven't seen, a task note included, ends in `*`. The prompt
talks to the conversational role whose tab is shown, and to the planner on any other tab (see
[The prompt](../tui/prompt.md)): its placeholder names the role (`Press i to talk to Planner, esc
to stop typing`), its title reads `Prompt · <role>`, and the settings under it are that role's.

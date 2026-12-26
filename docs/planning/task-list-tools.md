---
type: concept
title: Reading the task list
description: The read-only list_tasks and read_task tools, which show an agent its session's whole task list, a page at a time, and one task's full prompt.
covers:
  - src/orbit/agent/application/task_list.py
  - src/orbit/agent/domain/board.py
  - src/orbit/agent/domain/paging.py
  - src/orbit/agent/domain/tools.py
  - src/orbit/agent/external/mcp_host.py
---

# Reading the task list

Two orbit tools read the task list of the agent's own session, the one the planner proposes
into, as it is at each call, and change nothing. They're granted through a role's `tools` like
any other orbit tool (see [What a role's agents may use](../runtimes/role-tools.md)); of the
built-in roles only the planner has them, and its instructions say to check the list before
planning, so it doesn't propose work that's already queued or landed, and when you ask where
things stand. A role without them is refused (`Your role (coder) can't use list_tasks.`).

Each task is one line, `<id> · <title> · <status> · <role> · <origin>`, the title being its
prompt's first line that isn't blank, stripped, followed by ` · <reason>` when it says how it last ended, and
`: <reason_detail>` when there's more (`3 · Add a flag · gave_up · coder · planner · Gave up: no
tests: No tests to run.`).

## list_tasks

`list_tasks(page)` gives page 1 unless asked for another. A task counts as finished once it's
`completed` or `unverified`; every other, drafts and failed, given-up and cancelled tasks
included, is unfinished.

- Page 1 lists every unfinished task, in run order, then the 20 most recently finished, newest
  first.
- Page N lists only the finished tasks 20·(N−1)+1 to 20·N, newest first.
- While any task has finished, a footer after a blank line names the page: `Finished tasks: page
  1 of 3; list_tasks(page=2) shows the next 20.`, without the clause after the semicolon on the
  last page.

An empty list gives `No tasks yet.`, and a page past the last says how many there are (`There are
only 3 pages of finished tasks.`, `There is only 1 page of finished tasks.`, `There are no
finished tasks yet.`). A page below 1 or that isn't a whole number is refused (`page must be a
whole number, 1 or more.`). The page number, page count, slice, footer and past-the-end wording
come from `orbit.agent.domain.paging`, which `list_findings` pages with too; the footer's call is
built from `LIST_TASKS`, and the tool's description from `FINISHED_PER_PAGE`.

## read_task

`read_task(task_id)` gives any task, a draft or not, whoever added it: its line, a blank line and
its full prompt. An id there's no task of is refused (`No task with id '99'.`).

Past review findings, from every session, are read with `list_findings` (see
[Reading past findings](../reviews/finding-list.md)).

The [planner task-list plan](../plans/00054-feature-planner-task-list.md) records the tools'
requirements.

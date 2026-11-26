---
type: plan
title: Planner task-list requirements
status: in-progress
date: 2026-11-26
---

# Planner task-list requirements

The decisions and plan for letting the planner read the session's whole task list, not just its
own drafts.

## Goal

The planner sees only its own unaccepted drafts. Once a draft is accepted it vanishes from the
planner's view, so it can't tell what's queued, running or landed, and may propose work that's
already on the board. Two read-only orbit tools, `list_tasks` and `read_task`, show it the task
list.

## Behaviour

1. They read this session's task list, the one the planner proposes into; over every session in
   the workspace (reaching across sessions) and counts per session (titles are what's needed).
2. Two tools: `list_tasks`, one line per task (id, title, status, role, origin, and how it last
   ended), and `read_task`, one task's full prompt and details; over the list alone (what an
   accepted task asks is unseen) and the list with full prompts (tens of KB).
3. Page 1 shows every unfinished task, in run order, then the 20 most recently finished, newest
   first; `page=N` shows only the Nth slice of 20 finished tasks; a footer names the page, the
   count of pages and how to get the next. Over everything (grows without limit) and unfinished
   only (what just landed is unseen).
4. They're orbit tools any role may be granted, granted by default to the shipped planner only;
   over planner-only (projects can't extend it) and the planner and every reviewer (reviewers'
   prompts already list the queue).
5. Strictly read-only; the planner instructions say to check the task list before planning and
   when asked where things stand. Over proposals to move or remove tasks (new protocol) and no
   instruction change (the tools go unused).

## Edge cases

6. 1. The board is empty: `No tasks yet.`
   2. No task has finished: page 1 shows the unfinished ones, with no footer.
   3. `page` beyond the last: `There are only 3 pages of finished tasks.`
   4. `page` below 1 or not a whole number: an error, `page must be a whole number, 1 or more.`
   5. `read_task` with an unknown id: an error, `No task with id '99'.`
   6. `read_task` on any task, drafts included, the planner's or not: works, read-only.
   7. Order: unfinished tasks in run order, as the TUI shows them; finished newest first.
   8. Finished means status completed; failed, held, stopped and given-up tasks are unfinished
      and always on page 1.
   9. A task changes between calls: each call shows the board as it is then; pages are counted
      afresh.
   10. A role not granted the tools calls one: refused, as any ungranted orbit tool is.
   11. Removed tasks: not shown.

## Decided for the user

7. Finished means status `completed` or `unverified`, how roles without verification complete;
   every other status shows on page 1.
8. A task's title is its prompt's first line, as `draft_line` uses; how it last ended is its
   `reason`, with `reason_detail` when there is one. `read_task` gives the list line's header,
   then the prompt.
9. The text is made in Domain beside `draft_line` (`task_list_page`, `task_text`); the tools are
   wired as the report tools are (`Reports.tools`, gathered in `Desk.tools`), so any granted
   role reaches its own session's board.

## How it will be built

1. Write this record.
2. Add read-only task-list tools: `LIST_TASKS` and `READ_TASK` in `domain/tools.py`,
   `task_list_page` and `task_text` in `domain/board.py`, the handlers through `Desk.tools`, the
   MCP tools in `mcp_host.py`, the planner's grant in `roles.toml`, the planner instructions, the
   docs concepts, and this record's `status: done`.

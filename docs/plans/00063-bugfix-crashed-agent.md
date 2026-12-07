---
type: plan
title: Crashed agent requirements
status: in-progress
date: 2026-12-07
---

# Crashed agent requirements

The requirements agreed for what becomes of a task whose agent crashes; the tasks below build
them.

## Goal

When a task's agent process ends in an error (`AgentExited` reason `crashed`), such as at Claude's
session limit, `AgentTask.exited()` treats it like a normal exit: its work is verified, and with
no changes verification is skipped (`no_changes`), so the task reads ✅ completed and "merged" with
no commit. That is how two web-app tasks (the agents pane, and activating a viewed session) were
marked done with nothing done, and the run never paused for the limit, since the limit is noticed
only when a task ends in error. `docs/tasks/usage-limits.md` says the task that hit the limit runs
again first. Done when a crashed agent's task is never completed by that exit.

## Behaviour

1. An agent whose turn ends at its runtime's usage limit (as its launcher tells) doesn't finish its
   task: the task ends in error, so the run stops for the limit and the task runs again first,
   afresh, when it starts again, as `docs/tasks/usage-limits.md` says (over verifying it: a limit
   isn't a claim of done, and with no changes it completed the task with nothing done).
2. An agent that crashes otherwise, ending in an error before claiming done, fails its task with
   the crash's error (❌, the reason under it), its changes left in the tree to be put aside as a
   failed task's are (over verifying and completing it: a crash isn't a claim of done; over
   rerunning it: an error that recurs would loop).
3. An API outage's error keeps the behaviour `docs/tasks/api-outages.md` describes, through the
   same error ending.
4. An agent that ends its turn normally without calling `complete_task` is still taken to have
   finished, and its work verified, as `docs/tasks/agents.md` says.
5. A crash after verification passed, while the agent was told to stop, changes nothing: the task
   stays completed.

## How it will be built

1. This record.
2. The ending: `AgentTask.exited()` and `AgentRun._exited`/`_stream` tell a crash from a normal
   exit, so a crash ends the task in error with its error rather than verifying it; `WorkLane`'s
   `_end_at`/`_stop_at` then stop for a usage limit or outage as they do for any error;
   `docs/tasks/agents.md` and `docs/tasks/usage-limits.md` say so; this record's `status: done`.

---
type: concept
title: What tasks spend
description: The tokens, dollars and credits each task, role and session has spent, how they're worded, and the breakdown by role.
covers:
  - src/orbit/agent/domain/role_spend.py
---

# What tasks spend

## What is counted

Every turn an agent ends reports what it spent, and orbit adds it to its task, its role and the
session. A turn that ends without its runtime's own reckoning, as when its process is killed for
memory, stopped by its role's time limit, cancelled, or stopped after lingering once its task was
done, reports what the runtime counted of it so far, where the runtime keeps such a count (see
[Running agents on Claude Code](../runtimes/claude.md)); so a run carried on in a new process
counts every process's spend, and its task's `orbit.task` span carries that sum too. The
session's total is everything its agents have spent, the planner's turns and tasks
since removed included. It's saved with the session, so a session opened again, or listed among
the sessions, shows the same total; a new session starts with none.

A runtime that charges in credits, such as Kiro, has them kept apart from dollars rather than
converted. A runtime may report no tokens, and a role may run on a runtime that doesn't report
what its agents spend at all (see [A role's runtime](../configuration/runtime.md)).

## By role

The backend's `role_spend` keeps what each role spent, and what each asking role caused each of
its consultants to spend: a consultation's turn counts for the consultant and, beside, for the
role that asked, so the session's total counts it once. The session's state carries both, as
`role_spent` and `caused_spent` (see [Session state](../protocol/session-state.md)).

## Where it shows

A frontend words a usage as tokens and dollars (`1.2M tok · $0.84`), `0.62 credits` for credits
alone, `1.2M tok · $0.84 · 0.62 credits` for a total holding both, only its cost when it has no
tokens (`$0.22`, `0.62 credits`, or `$0.00` for none), and `usage unknown` for a task whose
role's runtime doesn't report it. In the web app:

- a task's row shows what the task spent on its details line, and the right panel's header the
  session's total (see [The web app's task list](../web/task-list.md#what-the-session-has-spent));
- the conversation's corner shows what the tab shown spent: a task role's total on its pinned tab,
  a task's on its agent's tab, and on a conversational role's tab what the role spent itself,
  then what its consultations caused each consultant to spend, and the sum, `planner $0.42 · via
  experimenter $1.10 · $1.52`, naming up to two consultants (`via 3 consultants $1.70` beyond)
  (see [The web app's panels](../web/panels.md#what-the-session-spent));
- `u` on a conversational role's tab opens the usage breakdown by role, each role's own spend and
  what it caused each consultant to spend (see [The web app's panels](../web/panels.md#usage));
- once an agent's first turn ends, its row in the agents pane ends with what it has cost so far
  (see [The web app's agents pane](../web/agents-pane.md)).

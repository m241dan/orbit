---
type: concept
title: What tasks spend
description: The tokens, dollars and credits each task, role and session has spent, where each window shows them, and the breakdown by role.
covers:
  - src/orbit/agent/domain/role_spend.py
  - src/orbit/tui/view/spend.py
  - src/orbit/tui/view/usage.py
  - src/orbit/tui/view/tasks.py
---

# What tasks spend

## On the task list

Once a task has spent anything, its row's details line shows the tokens and dollars it spent
(`1.2M tok · $0.84`), after its settings and the fix it's on (see
[What a task's row shows](task-rows.md#the-details-line)), or `usage unknown` when its role runs on a runtime that doesn't report what
its agents spend (see
[A role's runtime](../configuration/runtime.md)), and the task list's
subtitle shows the open session's total (`session: 1.2M tok · $0.84`). A runtime that charges in
credits, such as Kiro, has them shown apart from dollars rather than converted: `0.62 credits`
for credits alone, and `1.2M tok · $0.84 · 0.62 credits` for a total holding both. A usage with
no tokens shows only its cost, with no token count (`$0.22`, `0.62 credits`, or `$0.00` for
none), since a runtime may not report tokens. The total is everything the session's
agents have spent, the planner's turns and tasks since removed included. It's saved with the
session, so a session opened again (or listed with `ctrl+p`) shows the same total; a new session
starts with none, and shows no total. Token counts are rounded as in a turn's rule (see
[The working row and turn rules](../tui/turn-endings.md)).

## In every window

Every window shows its usage, in the same wording (dollars, credits, or both). The conversation's
corner shows the shown tab's: on All, the session's total (`session $2.12`); on a task role's
pinned tab (coder, reviewer, …), what that role spent in total; on a task agent's own tab, its
task's; on a conversational role's tab, what the role spent itself, then what its consultations
caused each consultant to spend, and the sum: `planner $0.42 · via experimenter $1.10 · $1.52`,
naming up to two consultants (`via 3 consultants $1.70` beyond), or just its own figure when it
caused nothing. A consultation's cost counts for the consultant, so the session's total counts it
once.

## The breakdown by role

`u` on a conversational role's tab opens the usage breakdown by role: each role's own spend and
what it caused each consultant to spend. `esc` closes it.

Once an agent's first turn ends, its row in the agents pane ends with what it has cost so far (see
[The agents pane](agents-pane.md)).

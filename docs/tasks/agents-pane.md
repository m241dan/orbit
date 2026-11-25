---
type: concept
title: The agents pane
description: The pane listing the agents running now, what each is doing and has cost, and cancelling one's work.
covers:
  - src/orbit/tui/agents.py
  - src/orbit/tui/view/agents.py
---

# The agents pane

The **agents pane** (bottom right) lists the agents running now: each one's role, its task, and
whether it's working or waiting on orbit (say, `waiting on complete_task` while its work is
verified). Its subtitle says whether review is active or paused. Activate it with `enter` and press
`c` on an agent to cancel its work: for a reviewer, or any agent in a lane that starts by itself
(see `lane` under [Roles](../../README.md#roles-and-orbitconfigtoml)), just its task (the lane's
next one starts); for the planner, just its turn; for the coder, the same as `ctrl+s`. `j`/`k`
move and `esc` leaves. Once an agent's first turn ends, its row ends with what it has cost so far
(`agent-3 coder · task 1 · working · $0.40`).

The startup check is listed too, as `startup-check`, and a named set's run as `checker`, its agent
`set-<name>`; `c` cancels either (see [The startup check](../verification/startup-check.md) and
[Check sets](../verification/check-sets.md)).

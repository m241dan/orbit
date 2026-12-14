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
(see [Lanes](../configuration/lanes.md)), just its task (the lane's
next one starts); for the planner, just its turn; for the coder, the same as `ctrl+s`. `j`/`k`
move and `esc` leaves. Once an agent's first turn ends, its row ends with what it has cost so far
(`agent-3 coder · task 1 · working · $0.40`).

While a turn runs in a container, which it does only with habitats enabled, the row names the
container after what the agent is doing, before its cost: the container's short id and the digest
of the image it started from, each cut to its first 12 characters, the digest after its algorithm
(`agent-1 coder · task 4 · working · container 0123456789ab from sha256:5a1ce0123456 · $0.40`).
`TurnStarted` and the Snapshot's `RunningAgent` carry it, and it goes when the turn finishes (see
[How a turn runs in a container](../habitats/runs.md)).

The startup check is listed too, as `startup-check`, and a named set's run as `checker`, its agent
`set-<name>`; `c` cancels either (see [The startup check](../verification/startup-check.md) and
[Check sets](../verification/check-sets.md)).

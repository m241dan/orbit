---
type: concept
title: The web app's agents pane
description: The pane in the web app's sidebar listing the agents running now, what each is doing and has cost, kept current by the Snapshot and the agent events, whether review is paused at its foot, reached with h/j/k/l, and cancelling an agent's work with c or its row's cancel button.
covers:
  - web/src/view/agents.ts
  - web/src/state/agents.ts
  - web/src/control/agent-keys.ts
  - web/src/ui/AgentsPane.tsx
---

# The web app's agents pane

The **agents pane**, in the sidebar under the usage limits, as the TUI puts it (see
[The agents pane](../tasks/agents-pane.md)), lists the agents running in the session viewed, a
row each: its id and role, its task by id (`base commit` for the startup check, `planning` for
the planner), whether it's working or waiting on orbit (`waiting on complete_task` while its work
is verified), and, once its first turn ends, what it has cost so far:
`agent-2 reviewer · task 8 · waiting on complete_task · $0.40`. With none running it says
`No agents running`.

Each `Snapshot` lists the agents afresh from its `agents`, with their open calls to orbit and
what each has spent; then `AgentStarted` adds a row, `AgentExited` removes it, `AgentRequest` and
`AgentReply` open and close its calls, and `TurnFinished` adds the turn's cost. Events of other
sessions leave it as it is. The rows are `web/src/view/agents.ts`, ported from
`orbit.tui.view.agents`; the pane as the user has it `web/src/state/agents.ts`.

Whether review is paused shows at the pane's foot, as the TUI's subtitle does (see
[Review status](panels.md#review-status)).

## Moving and cancelling

The pane is a window: `j` from the [verification steps](panels.md#verification-steps) selects it,
`k` goes back to them, and `h` selects the prompt, as in the TUI (see [Moving between windows](keys.md#moving-between-windows)); a click on
it selects it. `enter` activates it, highlighting the agent highlighted before, else the first;
`j`/`k` move the highlight, and `c` cancels the highlighted agent's work, sending `CancelAgent`
without asking, as the TUI does (see [Tasks](../protocol/tasks.md)); `esc` leaves it. The
highlight stays on its agent as others come and go, and moves to the nearest row when its own
agent exits. A click on a row activates the pane on it, and each row's `✕` button cancels its
agent's work for the mouse. The row stays until `AgentExited` says the agent has gone.

A refused `CancelAgent` shows its reason in the conversation, where the TUI shows a refusal
nothing else takes. The footer lists `enter Activate` while the pane is selected, and
`c Cancel agent` and `esc Leave` while it's active. The keys are `web/src/control/agent-keys.ts`,
and the pane `web/src/ui/AgentsPane.tsx`.

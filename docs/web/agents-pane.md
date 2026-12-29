---
type: concept
title: The web app's agents pane
description: The card in the web app's sidebar listing the agents running now, each with its role's avatar, what it is doing and has cost, kept current by the Snapshot and the agent events, whether review is paused in its head, reached with a click, and cancelling an agent's work with c or its row's cancel button.
covers:
  - web/src/view/agents.ts
  - web/src/state/agents.ts
  - web/src/control/agent-keys.ts
  - web/src/ui/AgentsPane.tsx
  - web/src/view/roles.ts
---

# The web app's agents pane

The **agents pane**, in the sidebar under the verification steps and above the usage limits, lists the agents running in the session viewed, a
card (`.card`) with a row each (`.agent-row`): an avatar showing its role's initial in its role's
hue, its id over what it's doing, its role, its task by id (`base commit` for a named set's run or a background round,
`planning` for the planner) and whether it's working or waiting on orbit (`waiting on
complete_task` while its work is verified), as `agent-2` over `reviewer · task 8 · waiting on
complete_task`, then, once its first turn ends, what it has cost so far (`$0.40`), and its cancel
button. Every turn runs in a container, and while it runs what the agent is doing ends with the
container: its short id and the digest of the image it started from, each cut to its first 12 characters, the digest after its algorithm, as `coder · task 4 · working ·
container 0123456789ab from sha256:5a1ce0123456` (see [How a turn runs in a
container](../habitats/runs.md)). The avatar, the cost and the cancel button sit on the row's first line, and what the agent
is doing takes at most two lines, cut with an ellipsis. The card takes at most 30% of the panel,
its rows scrolling in it past that, and shows whole near the panel's foot, the usage card following
it, as the task list above it takes the spare height (see [Rows](task-list.md#rows)). With none running it says `No agents running`.

The hue is one of `orbit.css`'s `--role-1` to `--role-6`, from `pickRoleHue` in
`web/src/view/roles.ts`, a stable hash of the role's name, so a role has the same hue wherever it
shows; the initial is `findRoleInitial`'s, the name's first letter.

Each `Snapshot` lists the agents afresh from its `agents`, with their open calls to orbit, the container each one's turn runs in, and
what each has spent; then `AgentStarted` adds a row, `AgentExited` removes it, `AgentRequest` and
`AgentReply` open and close its calls, `TurnStarted` sets the container its turn runs in, and `TurnFinished` clears it and adds the turn's cost. Events of other
sessions leave it as it is. The rows are `web/src/view/agents.ts`; the pane as the user has it `web/src/state/agents.ts`.

Whether review is paused shows at the right of the card's head (see
[Review status](panels.md#review-status)).

## Moving and cancelling

A click on a row highlights it, letting go of a held task list, and gives the pane its keys (see
[Which pane takes a key](keys.md#which-pane-takes-a-key)): while an agent is highlighted, `j`/`k`
move the highlight, before the conversation's keys, and `c` cancels the highlighted agent's work,
sending `CancelAgent` without asking (see [Stopping work](../protocol/stopping-work.md)); `esc`
clears the highlight, and a click on a conversation entry does too. The highlight stays on its
agent as others come and go, and moves to the nearest row when its own agent exits. Each row's
cancel button, titled `Cancel (c)`,
cancels its agent's work for the mouse, sending `CancelAgent` as `c` does. The row stays until `AgentExited` says the agent has gone.

A set's run shows as a `checker` named `set-<set>`, and a background test's round as a `checker`
named `background-<set>` while it runs; cancelling it stops the round, and the test waits until
the branch moves (see [The round's agent](../verification/background-sets.md#the-rounds-agent)).

A refused `CancelAgent` shows its reason in the conversation. The keys are `web/src/control/agent-keys.ts`,
and the pane `web/src/ui/AgentsPane.tsx`.

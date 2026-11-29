---
type: concept
title: Conversations
description: SendMessage, the MessageSent echo of what the user said, ResetConversation, for the planner and the other conversational roles, ReasoningMessage, an agent's reasoning kept but not shown, and AutoEnded, the auto depth's goal ending or auto stopping.
covers:
  - src/orbit/agent/application/work_commands.py
  - src/orbit/protocol/commands.py
  - src/orbit/protocol/events.py
---

# Conversations

`SendMessage(agent, text)` starts a turn of the conversational agent `agent`: the planner, or
any other enabled role with `conversation = true`. Each has a seat of its own: its own
conversation, saved with the session and carried on when it's opened again, its own settings
(see [Settings](settings.md)), and its turns in its role's lane, so roles in different lanes
answer at once. A lane runs one turn at a time: a message to a role while it, or another
conversational role in its lane, is still answering is refused with `busy`, naming the role
answering (`The planner is already answering.`), and the lane's `BusyChanged(busy=false)` comes
once no turn in it runs. It's refused with `unknown` for an agent that isn't conversational,
naming those that are (`Agent 'coder' can't be messaged; the agents you can message are planner
and architect.`), with `not_configured` for a disabled conversational role (`architect is
disabled in this project's configuration.`), for the planner, without agents and a planner role
(`Planning needs agents and a planner role.`), and with `invalid` for a role whose saved
conversation is from another runtime than the one it now runs on, until it's reset (`The
architect's saved conversation is from claude, and it now runs on kiro; reset it (ctrl+n on its
tab) to start one on kiro.`). A message to a role busy with a consultation joins its line instead
(see [Consultations](consultations.md)).

## The user's messages

When the backend accepts a `SendMessage`, it publishes `MessageSent(command_id, agent, text)`
before the agent's turn on it, before the command's `CommandAccepted`. It's logged, so a
Snapshot's transcript and `HistoryPage`s hold what the user said along with what was answered. A
refused message publishes none.

It carries the `command_id` of the command it accepts, so a frontend can tell its own from
another frontend's. The TUI shows its user's prompt as soon as it's sent, and skips the echo of a
command it sent itself; it shows every other `MessageSent`, live or in a transcript, as it shows
its own: as a prompt under the agent's tab.

## Resetting a conversation

`ResetConversation(agent)` ends the conversation of the conversational agent `agent`, the
planner or another, so its next message starts a fresh one, leaving the others' as they are; a
saved conversation from another runtime than the agent's is dropped, so its next message starts
one on its runtime.
Resetting the planner also re-reads its role from the project's config, keeping the role it
has, with a `Notice` saying why, when the config is invalid. It publishes
`ConversationReset(agent)` and saves the session; with no conversation yet, a `Notice` says
there's nothing to reset (`The planner has no conversation to reset.`). It's refused as
`SendMessage` to it is, and with `busy` while the agent answers: `The planner is answering;
press ctrl+x to stop it first.`

## The agent's reasoning

An agent's reasoning during a turn is published as `ReasoningMessage(turn_id, agent_id, text)`,
among the turn's other events in the order the agent produced them, such as before the
`AssistantMessage` and `ToolCallStarted` it led to. Like any agent event, it's stored in the
session log, its text cut by `tool_output_kb`, and sent to telemetry as an `orbit.event` record
(see [Content logs](../telemetry/content-logs.md)). It isn't shown: the TUI adds no entry for it,
live, on opening a session or paging its history, and it leaves the turn's state and the busy
state as they are; `orbit overview` ignores it too. Claude Code's thinking becomes these events
(see [Running agents on Claude Code](../runtimes/claude.md)), and so do Kiro's thought chunks (see
[Kiro's ACP updates](../runtimes/kiro-acp-updates.md)).

## The auto depth's goal ending or stopping

At the `auto` depth (see [The auto depth](../planning/auto-depth.md)), when the planner has
marked the goal done with `finish_goal`, in a turn that completed, and the session is idle, the backend publishes `Notice`
(`Auto: the goal is done after 2 phases.`, then the planner's summary) and
`AutoEnded(outcome, phases, summary)` to the connections viewing the session: `outcome`, an
`AutoOutcome`, is `done`, `phases` how many phases ran, and `summary` what the planner said of
the goal. It's published once per goal, and never in a session at another depth.

When auto stops a runaway run instead, after 10 phases in a row with no message, after a phase
that landed nothing, or after a wake-up turn that planned nothing without saying the goal is
done, the backend publishes the stop's `Notice` and `AutoEnded` with `outcome` `phase_cap`,
`nothing_landed` or `planned_nothing`, the phases so far, and an empty `summary`. The TUI shows
the notice and takes no other action on either yet.

`AutoOutcome` is an open set, a plain string: `orbit.protocol` names the known outcomes
`AUTO_DONE`, `AUTO_PHASE_CAP`, `AUTO_NOTHING_LANDED` and `AUTO_PLANNED_NOTHING`, and a newer
peer may send others, which an older one decodes as they are rather than refusing the event.

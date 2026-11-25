---
type: concept
title: Conversations
description: SendMessage, the MessageSent echo of what the user said, and ResetConversation, for the planner and the other conversational roles.
covers:
  - src/orbit/agent/application/work_commands.py
  - src/orbit/protocol/commands.py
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

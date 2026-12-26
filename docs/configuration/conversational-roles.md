---
type: concept
title: Conversational roles
description: Roles you talk to, as you do the planner, each with its own seat, conversation, settings, lane and tab.
covers:
  - src/orbit/agent/application/conversation_seats.py
  - src/orbit/agent/domain/role_lanes.py
  - src/orbit/agent/domain/catalog.py
---

# Conversational roles

A role's `conversation` says whether you talk to it, as you do the planner, rather than it taking
tasks. Each enabled conversational role has a seat of its own: its own conversation, which the
session saves and carries on when you open it again, unless the role now runs on another runtime
(see [Resetting the planner](../planning/resetting.md)), and which resetting it ends alone; its own
model, workspace level, web access and effort, saved with the session; and its turns in its own
lane, so it answers while the planner does.

Conversational roles that share a lane take turns in it: a message to one while another there
answers is refused, naming the one answering (`The planner is already answering.`), and the lane
shows busy until no turn in it runs; on its tab, `enter` then says the one answering is busy
(`Architect is busy`), or the role shown is, when the frontend doesn't know who answers, as when it
opens a session mid-turn. It's listed as conversational in the Catalog, and its lane in the
Catalog's lanes and the Snapshot's `busy`.

## Its tab

Each other conversational role has a pinned tab after the built-in roles': in the web app,
`alt+t` goes to the
planner's tab, then each other conversational role's in turn, then back to the tab you were on. On
a conversational role's tab, the prompt talks to that role, `ctrl+x` stops its turn, `alt+n`
resets it (its role isn't read again, unlike the planner's), and `ctrl+o`, `ctrl+l` and `ctrl+y`
pick its settings. The protocol's `SendMessage`, `ResetConversation`, `CancelTurn` and
`UpdateSettings` reach it too (see [Conversations](../protocol/conversations.md)).

## What it needs

`conversation = true` needs `get_task` left out of its `tools.orbit`, `merge = false`,
`verify = false` and a workspace other than `worktree`, and while it's enabled no enabled role
that isn't conversational may share its lane (see [Rules across a role's fields](role-rules.md)). A conversational role may
consult others its `consults` names (see [Consultants](../planning/consultants.md)), and one that
works in a `copy` keeps it across turns (see [Where a role works](role-workspaces.md)).

The [lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) records the requirements.

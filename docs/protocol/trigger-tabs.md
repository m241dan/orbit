---
type: concept
title: Trigger tabs
description: The triggers the Catalog lists, which a frontend can fire, and the conversation tab each trigger's agents share.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/agent/domain/catalog.py
---

# Trigger tabs

The Catalog's `triggers` (see [The handshake](handshake.md)) list each workspace's enabled
triggers that queue a task for an enabled role, in their order, named once across the workspaces
served as the first workspace has each, then the built-in triggers the user can fire there that
aren't among them. Each `TriggerEntry` has its `name` and `label`; `manual`, true only for a
built-in trigger the user can fire with `FireTrigger`; `tab`, the conversation tab its agents
share, a plain name, or null for none; and `roles`, the roles of the tasks it queues.
`AgentStarted` and `RunningAgent` carry `tab` too: the `tab` of the trigger the agent's task's
`origin` names, when there's such a trigger and it has one, else null. A frontend can pin a tab
for each `tab` of the Catalog's triggers, keyed apart from roles and agents, and place each agent
whose `tab` the Catalog lists there, leaving out the tab of a role only tabbed triggers queue.
`tab` and `roles` were added to version 2, defaulting to null and none, so an older frontend
ignores them and an older backend's agents show as before.

---
type: concept
title: The TUI's spans
description: The orbit.tui.action span of each thing the user does in the TUI that sends commands, and the telemetry a chat traces it with.
covers:
  - src/orbit/tui/view/actions.py
  - src/orbit/cli/chat.py
---

# The TUI's spans

## `orbit.tui.action`

One span for each thing the user does in the TUI that sends commands, from when it sends the
first until it has sent the last; every command it sends carries its trace context, so their
`orbit.command` spans are its children. An action sending several commands, such as picking a
session (`Attach`, then `ActivateSession`), is one span; an action sending nothing, such as
hiding the sidebar or escaping a picker, has none. What the TUI sends on its own, such as its
`Hello` or the `Attach` opening it on a workspace, carries no trace context.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.action` | string | What the user did, by the TUI's own name for it: `run_tasks`, `cancel_turn`, `stop_planner`, `reset_planner`, `super_review`, `knowledge_review`, `knowledge_sweep`, `update_overview`, `release_hold`, `pick_model`, `pick_tool_access`, `pick_effort`, `pick_depth`, `cancel_agent`, `submit_prompt`, `add_task`, `edit_task`, `accept_task`, `remove_task`, `decide_approval`, `decide_tool_call`, `pick_session`, `rename_session`, `delete_session`, `activate_session`, `pick_workspace`, `add_workspace`, `remove_workspace`, `start_batch`, `stop_batch`, `resume_batch`, `delete_batch`, `browse`, `page_history`, `resume_storage` or `take_ownership`. |

An error escaping an action, a bug, gives its span the error status with the error's message, and
an `exception` event.

## The telemetry it's traced with

A chat running its own control plane traces its TUI with the control plane's telemetry. A chat
joining one (`--connect`, `--remote`, or an `orbit serve` found running here) starts its own from
the `[telemetry]` in the user config where it runs, the frontend user's, as the control plane's
collector may be out of its reach, and flushes and stops it as it closes; without one, its
commands carry no trace context, and their `orbit.command` spans start traces of their own.

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.

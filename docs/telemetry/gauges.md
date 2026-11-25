---
type: concept
title: Gauges
description: The live gauges orbit reads from the control plane as metrics are collected, of agents running, the coder queue, pending tasks, frontends connected and the event log's size.
covers:
  - src/orbit/telemetry/gauges.py
  - src/orbit/agent/application/plane_gauges.py
  - src/orbit/agent/domain/gauges.py
---

# Gauges

Orbit also reports live gauges, which no span can give: each is read from what the control plane
holds as the metrics are collected, every `metrics_interval_s` seconds and once more as it closes,
and exported with them. A gauge whose read fails reports nothing that time, and orbit logs a
warning, once until it reads again; the other gauges still report.

| Metric | Kind | Unit | Attributes | Source |
| --- | --- | --- | --- | --- |
| `orbit.agents.active` | gauge | `{agent}` | `orbit.role`, `orbit.workspace.id` | The agents running in each workspace served, by role, as their `AgentStarted` and `AgentExited` events tell it, as `AgentsChanged` does: a value for each role the workspace configures, 0 while none runs, and for any other role while one runs, such as the startup check's `checker`. |
| `orbit.queue.depth` | gauge | `{task}` | | How many tasks wait in line for a coder's slot (`max_coders`), across the workspaces served. |
| `orbit.tasks.pending` | gauge | `{task}` | `orbit.workspace.id` | How many tasks are `pending` in each workspace's open session. |
| `orbit.frontends.connected` | gauge | `{connection}` | | How many frontends are connected whose `Hello` was welcomed, attached to a workspace or not. |
| `orbit.event_log.size` | gauge | `By` | `orbit.workspace.id` | The bytes the logs of each workspace's sessions hold in the store, their events' JSON, as the store last knew them: as it opened, and after each write to them since, unless it couldn't read them again then; 0 for a workspace with no store. |

The [metrics and status plan](../plans/00025-feature-metrics-and-status.md) records the
requirements.

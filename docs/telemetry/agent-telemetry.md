---
type: concept
title: Agents' own telemetry
description: The Claude Code CLI's own metrics and logs, sent to orbit's collector with the OTLP exporter, the variables agents get and the attributes labelling them.
covers:
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/telemetry/settings.py
---

# Agents' own telemetry

With `exporter = "otlp"`, the agents orbit runs send the Claude Code CLI's own telemetry, its
metrics and logs, as Claude Code's monitoring documentation describes them, to the same collector
as orbit's spans, over the same protocol, so they land beside orbit's. Each agent's environment
gets `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_METRICS_EXPORTER=otlp`, `OTEL_LOGS_EXPORTER=otlp`,
`OTEL_EXPORTER_OTLP_PROTOCOL` (the `protocol`), `OTEL_EXPORTER_OTLP_ENDPOINT` (the collector's base
URL: `OTEL_EXPORTER_OTLP_ENDPOINT` in orbit's environment, else `endpoint`, else OTLP's default,
`http://localhost:4318`, or `http://localhost:4317` over gRPC) and `OTEL_RESOURCE_ATTRIBUTES`,
labelling what it sends. Its resource carries these attributes beside the CLI's own:

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.task.id` | string | The id of the task the agent works on, as on its task's `orbit.task` span; absent for the planner, which has none. |
| `orbit.agent.id` | string | The agent's id, as on its `orbit.agent.process` span. |
| `orbit.role` | string | The agent's role, such as `coder`, `planner` or `reviewer`. |
| `orbit.workspace.id` | string | The id of the workspace it works in. |

The headers are never passed, from the headers file or the environment: an agent can run any
command, so it could leak the collector's key. Agents don't inherit `OTEL_EXPORTER_OTLP_HEADERS`,
nor the traces', metrics' or logs' own headers variables, so a collector that needs headers won't
receive agents' telemetry. With `"console"`, `"file"` or `"none"`, orbit passes agents none of these
variables. Kiro's agents get none of orbit's OTLP headers either (see
[Running agents on Kiro](../runtimes/kiro.md)).

The [metrics and status plan](../plans/00025-feature-metrics-and-status.md) records the
requirements.

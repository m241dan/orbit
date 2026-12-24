---
type: concept
title: Agents' own telemetry
description: The Claude Code CLI's own metrics, logs and beta traces, sent to orbit's collector with the OTLP exporter, the variables agents get and the attributes labelling them.
covers:
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/agent/domain/inherited_env.py
  - src/orbit/telemetry/settings.py
---

# Agents' own telemetry

With `exporter = "otlp"`, the agents orbit runs send the Claude Code CLI's own telemetry, its
metrics, logs and beta traces, as Claude Code's monitoring documentation describes them, to the
same collector as orbit's spans, over the same protocol, so they land beside orbit's. Each agent's
environment gets `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`,
`OTEL_METRICS_EXPORTER=otlp`, `OTEL_LOGS_EXPORTER=otlp`, `OTEL_TRACES_EXPORTER=otlp`,
`OTEL_EXPORTER_OTLP_PROTOCOL` (the `protocol`), `OTEL_EXPORTER_OTLP_ENDPOINT` (the collector's base
URL: `OTEL_EXPORTER_OTLP_ENDPOINT` in orbit's environment, else `endpoint`, else OTLP's default,
`http://localhost:4318`, or `http://localhost:4317` over gRPC), `OTEL_RESOURCE_ATTRIBUTES`,
labelling what it sends, and `TRACEPARENT` (with `TRACESTATE`, when there's one): the trace
context of the agent's `orbit.agent.process` span. The CLI's own spans, `claude_code.interaction`,
`claude_code.llm_request` and `claude_code.tool`, so become children of that span, in orbit's
trace (see [How traces connect](traces.md)); a CLI too old for beta traces just sends none. Its
resource carries these attributes beside the CLI's own:

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.task.id` | string | The id of the task the agent works on, as on its task's `orbit.task` span; absent for the planner, which has none. |
| `orbit.agent.id` | string | The agent's id, as on its `orbit.agent.process` span. |
| `orbit.role` | string | The agent's role, such as `coder`, `planner` or `reviewer`. |
| `orbit.workspace.id` | string | The id of the workspace it works in. |

The headers are never passed, from the headers file or the environment: an agent can run any
command, so it could leak the collector's key. Agents don't inherit `OTEL_EXPORTER_OTLP_HEADERS`,
nor the traces', metrics' or logs' own headers variables, so a collector that needs headers won't
receive agents' telemetry. Nor do they get Claude Code's content opt-ins, `OTEL_LOG_USER_PROMPTS`,
`OTEL_LOG_TOOL_DETAILS` and `OTEL_LOG_TOOL_CONTENT`, even from orbit's own environment: prompts and
tools' inputs and outputs would bypass orbit's redaction and duplicate what orbit records itself.
Nor do they get `OTEL_LOG_RAW_API_BODIES`, which sends whole Messages API requests and responses
as log events, past the redaction too, or `ENABLE_BETA_TRACING_DETAILED` and
`BETA_TRACING_ENDPOINT`, which put tools' inputs and model output on spans and send the CLI's logs
and traces to that other endpoint instead of orbit's collector. Agents inherit nothing from orbit's
environment: `build_agent_env` gives them only the variables orbit sets itself, its token, the
CLI's settings and, with an OTLP exporter, the telemetry variables above, plus `HOME`, so no
header, opt-in or trace context of orbit's own reaches them, whatever the exporter, and their
`TRACEPARENT` and `TRACESTATE` are always the process span's. With `"console"`, `"file"` or
`"none"`, agents get none of the telemetry variables at all. Kiro's agents, given none of orbit's own variables, get only `HOME` (see
[Running agents on Kiro](../runtimes/kiro.md)).

The [metrics and status plan](../plans/00025-feature-metrics-and-status.md) records the
requirements, and the
[agent-analysis telemetry plan](../plans/00058-feature-agent-analysis-telemetry.md) (decisions 18
and 19) those of the traces and content opt-ins.

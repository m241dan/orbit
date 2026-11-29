---
type: concept
title: Metrics
description: The counters and histograms orbit records from its spans as each ends, with their kinds, units, attributes and sources.
covers:
  - src/orbit/telemetry/metrics.py
---

# Metrics

Orbit records metrics from its spans as each ends, and exports them where the spans go every
`metrics_interval_s` seconds, and once more as it closes. Counters and histograms are cumulative
over each run of orbit, its `service.instance.id`. Each takes its attributes from its span: a span
lacking one records without it, as a planner turn, which has no `orbit.role`, does. A count of 0,
or none, isn't recorded. Each point carries exemplars naming the span it was recorded from, by its
trace and span id, so a point leads to its span; the live gauges, read outside any span, carry
none.

| Metric | Kind | Unit | Attributes | Source |
| --- | --- | --- | --- | --- |
| `orbit.tasks` | counter | `{task}` | `orbit.task.status`, `orbit.role`, `orbit.workspace.id` | 1 for each `orbit.task` span. |
| `orbit.verify.step.duration` | histogram | `s` | `orbit.verify.step.name`, `orbit.verify.step.result` | The duration of each `orbit.verify.step` span. |
| `orbit.agent.duration` | histogram | `s` | `orbit.role`, `orbit.runtime` | The duration of each `orbit.agent.process` span. |
| `orbit.tool.calls` | counter | `{call}` | `gen_ai.tool.name`, `orbit.tool.outcome`, `orbit.role`, `orbit.runtime` | 1 for each `orbit.tool.call` span, an `unfinished` call included. |
| `orbit.tool.call.duration` | histogram | `s` | `gen_ai.tool.name`, `orbit.tool.outcome`, `orbit.role`, `orbit.runtime` | The duration of each `orbit.tool.call` span. |
| `gen_ai.client.token.usage` | histogram | `{token}` | `gen_ai.request.model`, `gen_ai.token.type`, `orbit.role` | One record for each kind of token an `orbit.task`, `orbit.planner.turn` or `orbit.review` span counts, `gen_ai.token.type` naming it: `input` (`gen_ai.usage.input_tokens`), `output` (`gen_ai.usage.output_tokens`), `cache_creation` (`gen_ai.usage.cache_creation.input_tokens`) or `cache_read` (`gen_ai.usage.cache_read.input_tokens`). |
| `orbit.cost` | counter | `USD` | `gen_ai.request.model`, `orbit.role` | The `orbit.cost.usd` of those spans. |
| `orbit.credits` | counter | `{credit}` | `gen_ai.request.model`, `orbit.role` | The `orbit.cost.credits` of those spans. |
| `orbit.review.suggestions` | counter | `{suggestion}` | `orbit.review.outcome`, `orbit.role` | The `orbit.review.suggestions` of each `orbit.review` span, with `orbit.review.outcome` `made`, and its `orbit.review.refused`, with `refused`. |
| `orbit.decisions` | counter | `{decision}` | `orbit.command.type`, `orbit.decision` | 1 for each `orbit.command` span with `orbit.command.outcome` `accepted` and an `orbit.decision`; a refused command, or one deciding nothing, counts none. |

`gen_ai.client.token.usage` has the buckets the GenAI conventions give it, 1, 4, 16 and so on, each
4 times the last, to 67108864; `orbit.tool.call.duration` has buckets of 0.05, 0.1, 0.25, 0.5, 1,
2.5, 5, 10, 30, 60, 120, 300 and 600 seconds; the other durations have the SDK's default buckets,
0 to 10000 seconds. A shell call's `orbit.tool.program` stays on its span and is never a metric's
attribute.

In Prometheus, `orbit.tool.calls` is `orbit_tool_calls_total`, `orbit.tool.call.duration` is
`orbit_tool_call_duration_seconds` and `orbit.decisions` is `orbit_decisions_total`, as
[the observability stack](observability-stack.md) explains.

With `exporter = "none"`, orbit records none. The live gauges it reports beside them are in
[Gauges](gauges.md).

The [metrics and status plan](../plans/00025-feature-metrics-and-status.md) records the
requirements.

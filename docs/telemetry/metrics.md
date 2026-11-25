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
or none, isn't recorded. Metrics carry no exemplars.

| Metric | Kind | Unit | Attributes | Source |
| --- | --- | --- | --- | --- |
| `orbit.tasks` | counter | `{task}` | `orbit.task.status`, `orbit.role`, `orbit.workspace.id` | 1 for each `orbit.task` span. |
| `orbit.verify.step.duration` | histogram | `s` | `orbit.verify.step.name`, `orbit.verify.step.result` | The duration of each `orbit.verify.step` span. |
| `orbit.agent.duration` | histogram | `s` | `orbit.role`, `orbit.runtime` | The duration of each `orbit.agent.process` span. |
| `gen_ai.client.token.usage` | histogram | `{token}` | `gen_ai.request.model`, `gen_ai.token.type`, `orbit.role` | One record for each kind of token an `orbit.task`, `orbit.planner.turn` or `orbit.review` span counts, `gen_ai.token.type` naming it: `input` (`gen_ai.usage.input_tokens`), `output` (`gen_ai.usage.output_tokens`), `cache_creation` (`gen_ai.usage.cache_creation.input_tokens`) or `cache_read` (`gen_ai.usage.cache_read.input_tokens`). |
| `orbit.cost` | counter | `USD` | `gen_ai.request.model`, `orbit.role` | The `orbit.cost.usd` of those spans. |
| `orbit.credits` | counter | `{credit}` | `gen_ai.request.model`, `orbit.role` | The `orbit.cost.credits` of those spans. |
| `orbit.review.suggestions` | counter | `{suggestion}` | `orbit.review.outcome`, `orbit.role` | The `orbit.review.suggestions` of each `orbit.review` span, with `orbit.review.outcome` `made`, and its `orbit.review.refused`, with `refused`. |

`gen_ai.client.token.usage` has the buckets the GenAI conventions give it, 1, 4, 16 and so on, each
4 times the last, to 67108864; the durations have the SDK's default buckets, 0 to 10000 seconds.

With `exporter = "none"`, orbit records none. The live gauges it reports beside them are in
[Gauges](gauges.md).

The [metrics and status plan](../plans/00025-feature-metrics-and-status.md) records the
requirements.

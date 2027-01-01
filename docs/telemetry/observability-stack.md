---
type: concept
title: The observability stack
description: The collector, Tempo, Prometheus, Loki and Grafana deploy/compose.yaml runs beside orbit serve, what reaches each, the Orbit dashboard, the metric names Prometheus gives, retention, and who can reach it through nginx.
covers:
  - deploy/compose.yaml
  - deploy/.env.example
  - deploy/observability/otel-collector.yaml
  - deploy/observability/tempo.yaml
  - deploy/observability/prometheus.yml
  - deploy/observability/loki.yaml
  - deploy/observability/grafana/provisioning/datasources/datasources.yaml
  - deploy/observability/grafana/provisioning/dashboards/dashboards.yaml
  - deploy/observability/grafana/dashboards/orbit.json
---

# The observability stack

`deploy/compose.yaml` runs a whole telemetry backend beside `orbit serve` (see
[Hosting in a container](../serving/container.md)), configured by the files in
`deploy/observability/`, each image pinned to a release but the collector's, Chainguard's latest:

| Service | Image | What it does |
| --- | --- | --- |
| `otel-collector` | `cgr.dev/chainguard/opentelemetry-collector-contrib`, run with `--config` | receives OTLP on 4317 (gRPC) and 4318 (HTTP), and sends spans to Tempo, metrics to Prometheus and logs to Loki |
| `tempo` | `grafana/tempo` | keeps the spans, and writes span metrics and service graphs to Prometheus |
| `prometheus` | `prom/prometheus` | takes metrics over OTLP and Tempo's by remote write, and scrapes the stack's own |
| `loki` | `grafana/loki` | keeps the logs, over OTLP |
| `grafana` | `grafana/grafana` | shows all three, with the data sources and the Orbit dashboard provisioned |

`deploy/setup.sh` writes `deploy/orbit-config/config.toml` with `[telemetry]` sending OTLP over
HTTP to `http://otel-collector:4318` every 15 seconds (see [Turning telemetry on](turning-on.md)),
and the image has the extras that needs. So once the stack is up, `orbit serve` sends its spans and
metrics (see [Spans](spans.md), [Metrics](metrics.md) and [Gauges](gauges.md)), and the agents orbit runs send the Claude Code CLI's own metrics and
logs (see [Agents' own telemetry](agent-telemetry.md)), all to the collector by its service name.
`orbit serve` also sends an `orbit.event` log record for every event it publishes, so Loki holds
orbit's records, under `service_name="orbit"`, beside the CLI's (see
[Content logs](content-logs.md)). The collector's metrics pipeline turns delta sums cumulative, as
Prometheus takes no deltas over OTLP. `orbit serve`'s own log lines go to stderr, as before:
`podman-compose logs orbit` shows them, not Loki.

Loki takes lines up to 1 MB (`max_line_size: 1MB`), as orbit's records run up to that once their
text fields are cut by `log_field_kb`, and its ingestion limits are raised with it:
`ingestion_rate_mb: 16`, `ingestion_burst_size_mb: 32`, `per_stream_rate_limit: 16MB` and
`per_stream_rate_limit_burst: 32MB`.

No chat runs in the orbit container: the TUI is orbit-tui's, joining from outside (see
`deploy/compose.yaml`). An `orbit-tui chat` on another machine can send its telemetry to the stack too, through nginx, which passes
OTLP over HTTP on the server's loopback port 4318 to the collector: forward it with
`ssh -L 4318:127.0.0.1:4318`, install orbit, which orbit-tui runs on, with the `orbit[telemetry]` extra and set, in that
machine's own `config.toml`:

```toml
[telemetry]
exporter = "otlp"
endpoint = "http://localhost:4318"
```

## Grafana

Grafana is at `http://localhost:3000` through nginx, on the server or through an SSH tunnel
(`ssh -L 3000:127.0.0.1:3000 server`), signing in as `admin` with the password in
`deploy/grafana.env`, which `setup.sh` made at random. Grafana takes that password as it first
starts, into its `grafana-data` volume, so a new one in `grafana.env` changes nothing afterwards:
change it in Grafana, or with `podman-compose exec grafana grafana cli admin reset-admin-password
<password>`. Sign-up and Grafana's own reporting are off, and as
Grafana has no way out of the stack, it fetches no plugins.

Its data sources are `Prometheus` (the default), `Tempo` and `Loki`. Tempo's service map and span
metrics come from Prometheus, and a span's logs link finds orbit's records in Loki by the span's
trace id, and, from a task's span, its agents' events by `orbit.task.id`, as the agents' logs carry
the task's id rather than a trace id; a span without a task's id finds no agents' events.

Prometheus stores exemplars (`--enable-feature=exemplar-storage`): the metrics orbit records from
spans carry, on each point, the trace and span id of the span it comes from, which the collector
passes through untouched (see [Metrics](metrics.md)). Grafana's Prometheus data source links an
exemplar's `trace_id` to Tempo, so turning on Exemplars in a panel's query options, or in Explore,
shows them as points on the graph, each opening its trace.

The Orbit dashboard, in the `Orbit` folder, shows:

- the control plane: agents running, by role, the tasks waiting for a coder, pending tasks,
  frontends connected, and each workspace's event log;
- tasks and verification: tasks finished by status, verification steps' 95th-percentile duration
  by step, agents' run time by role, and review suggestions made and refused;
- usage: cost, tokens and credits over the time range, cost by role and model, and tokens by kind;
- the agents' own telemetry: cost by role, tokens by type, and their log events;
- the recent traces of `orbit` (`{resource.service.name="orbit"}`), each opening in full;
- agent analysis: the share of tool calls that failed over the time range by tool, role and
  runtime, the ten tools with the most failed calls, each tool's 95th-percentile call duration
  with its exemplars on, the user's decisions by command and decision (`orbit_decisions_total`),
  and orbit's own recent warnings and errors (its `orbit.log` records, see
  [Content logs](content-logs.md)).

Explore queries any of them, such as `{service_name="claude-code"} | orbit_role="coder"` or
`{service_name="orbit"} | orbit_event_type="tool_call_finished"` in Loki,
or `{name="orbit.task"}` in Tempo.

To ask why agents' tool calls fail, start from the failed calls' spans in Tempo, such as the
failed `git` calls:

```traceql
{status = error && name = "orbit.tool.call" && span.orbit.tool.program = "git"}
```

then read what those calls were given and returned, and what orbit itself logged, in Loki:

```logql
{service_name="orbit"} | orbit_event_type="tool_call_finished"
{service_name="orbit"} | orbit_event_type="tool_call_finished" | trace_id="4bf92f3577b34da6a3ce929d0e0e4736"
{service_name="orbit"} | orbit_logger=~"orbit.*" | severity_text=~"WARN|ERROR"
```

## Metric names in Prometheus

Prometheus names OTLP metrics its own way: dots become underscores, a unit is added (seconds, or
bytes for `By`, and a unit in braces, such as `{task}`, is dropped), and counters end in `_total`.
So `orbit.tasks` is `orbit_tasks_total`, `orbit.verify.step.duration` is
`orbit_verify_step_duration_seconds` (with `_bucket`, `_sum` and `_count`), `orbit.tool.calls` is
`orbit_tool_calls_total`, `orbit.tool.call.duration` is `orbit_tool_call_duration_seconds`,
`orbit.decisions` is `orbit_decisions_total`, `orbit.agents.active` is `orbit_agents_active`, `orbit.event_log.size` is `orbit_event_log_size_bytes` and
`gen_ai.client.token.usage` is `gen_ai_client_token_usage`; attributes are labels the same way,
`orbit.role` becoming `orbit_role`. `job` is the resource's `service.namespace/service.name`, such
as `orbit-serve/orbit`, and `instance` its `service.instance.id`. The agents' metrics also get
labels from their resource's `orbit.role`, `orbit.workspace.id` and `orbit.task.id`, so the
CLI's cost and tokens (`claude_code.cost.usage`, `claude_code.token.usage`) split by role and task.

## Data and retention

The stack keeps everything: Loki logs forever, Tempo spans and Prometheus metrics for 100 years, each in a named
volume of its own (`loki-data`, `tempo-data`, `prometheus-data`), with Grafana's in
`grafana-data`. Each period is a setting in `deploy/.env`, read as the stack starts:

| Setting | Default | Format |
| --- | --- | --- |
| `LOKI_RETENTION` | `0s`, forever | a duration such as `720h`; `0s` turns deletion off |
| `TEMPO_RETENTION` | `876000h`, 100 years | a duration in hours |
| `PROMETHEUS_RETENTION` | `100y` | a duration such as `15d` or `1y` |

Loki and Tempo read theirs from their environment, with `-config.expand-env=true`, as
`RETENTION_PERIOD` and `BLOCK_RETENTION`: variables named apart from the settings, as
podman-compose 1.3 can't default a variable from a setting of its own name. Prometheus takes
its as a flag.

The collector also writes every log record to an archive outside the volumes, as plain JSON lines,
one OTLP batch to a line, in `logs.jsonl` and the files it rotates out at 100 MB, which it never
deletes, whatever Loki keeps. It's left uncompressed, as the collector frames each compressed record
its own way, which no common tool reads. The archive is the folder `ORBIT_TELEMETRY_ARCHIVE` in
`deploy/.env` names, `deploy/telemetry-archive/` by default, which `setup.sh` makes readable by you
alone, and the collector runs as your user to write it, so its files are yours. Copy it as you
would any folder; [Backing up the stack](../serving/container.md#backing-up-the-stack) covers the
volumes.

To start one store afresh, stop the stack and remove its volume alone, such as
`podman-compose down && podman volume rm deploy_loki-data`: `podman-compose down -v` removes every volume, orbit's store (`orbit-state`) and
Claude's login (`claude-login`) too.

To run orbit without the stack, set `exporter = "none"` under `[telemetry]` in
`deploy/orbit-config/config.toml` and start orbit and nginx alone with `podman-compose up -d orbit
nginx`, which starts the runner orbit depends on too, then `deploy/limit-processes.sh` for the
runner's process limit.

## Who can reach it

nginx is the stack's one way in, publishing Grafana (3000), OTLP over HTTP (4318) and the web
app, `orbit-web` (8433), beside orbit's 7433, on the server's loopback alone; the collector and
the stores publish nothing. Neither Grafana nor OTLP is encrypted here, and OTLP asks for no credential, so reach them from another
machine through an SSH tunnel, as above. The collector's gRPC port, 4317, is for the stack alone.

The stores sit on the internal `stores` network with the collector and Grafana, and orbit on
`control` with the collector and nginx, so orbit and the agents it runs send telemetry but can't
query, change or delete what Prometheus, Loki and Tempo hold; nor can the stores reach beyond the
stack (see [Hosting in a container](../serving/container.md#services-and-networks)).

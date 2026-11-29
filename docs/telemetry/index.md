# Telemetry

- [Turning telemetry on](turning-on.md): the extras, the user config's `[telemetry]`, the headers
  file and the variables that override it.
- [Exporters](exporters.md): a collector over OTLP, stderr for `orbit serve`, or rotated files.
- [Exporting and warnings](exporting.md): the resource, no sampling, the flush on closing, and
  where warnings show.
- [Spans](spans.md): what orbit records as spans, how they're named and what they never hold.
- [Task spans](task-spans.md): `orbit.task`, with its wait and run.
- [The TUI's spans](tui-spans.md): `orbit.tui.action`, and the telemetry a chat traces it with.
- [Command spans](command-spans.md): `orbit.command` for each command a frontend sends.
- [Connection spans](connection-spans.md): `orbit.connection` for each WebSocket to
  `orbit serve`.
- [Planner and consultation spans](planner-spans.md): `orbit.planner.turn` and
  `orbit.consultation`.
- [Review spans](review-spans.md): `orbit.review` for each review the review lane runs.
- [Agent spans](agent-spans.md): `orbit.agent.process` and its requests, proxied calls and
  verification steps.
- [Check spans](check-spans.md): `orbit.startup_check` and `orbit.check_set`.
- [How traces connect](traces.md): parents, links, and the trace context events carry.
- [Redacting and cutting telemetry text](redaction.md): `[redacted:<kind>]` for secrets, and the
  head-and-tail cut of long text.
- [Content logs](content-logs.md): the `orbit.event` log record of every event orbit publishes,
  its attributes and severity, and LogQL to find it.
- [Metrics](metrics.md): the counters and histograms recorded from spans.
- [Gauges](gauges.md): the live gauges read from the control plane.
- [Agents' own telemetry](agent-telemetry.md): the Claude Code CLI's metrics and logs, beside
  orbit's.
- [The observability stack](observability-stack.md): the collector, Tempo, Prometheus, Loki and
  Grafana `deploy/compose.yaml` runs beside `orbit serve`, and the Orbit dashboard.

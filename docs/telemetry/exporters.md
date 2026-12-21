---
type: concept
title: Exporters
description: Where spans and metrics go, a collector over OTLP, stderr as JSON for orbit serve alone, or rotated OTLP JSON files in the state directory; and log records, over OTLP or to files, never to stderr.
covers:
  - src/orbit/telemetry/exporters.py
  - src/orbit/telemetry/file_exporter.py
  - src/orbit/cli/telemetry.py
---

# Exporters

`[telemetry] exporter` says where spans and metrics go (see [Turning telemetry on](turning-on.md)):
nowhere with `"none"`, the default; to a collector over OTLP with `"otlp"`, over HTTP or gRPC as
`protocol` says; to stderr with `"console"`; or to files with `"file"`. Metrics go where the spans
go, every `metrics_interval_s` seconds.

Log records go with `"otlp"`, to the same collector with the same protocol, headers and timeout
as spans, and with `"file"`, to `telemetry/logs-*.jsonl`, while `content_logs` is true; they
never go to the console, where their bodies would flood stderr and the TUI. With `"console"` or
`content_logs = false`, orbit builds no log pipeline and records nothing.

`"console"` writes each span, and the metrics each `metrics_interval_s`, to stderr as JSON, and is
for `orbit serve` alone: as the TUI uses the terminal, `orbit-tui chat`, running its own control plane
or joining one, stops with status 2 before the TUI starts, suggesting `"file"` or `"otlp"`
instead.

`"file"` writes OTLP JSON, as the Collector's `otlpjsonfile` receiver reads it, to the
state directory, readable by you alone: spans, one `ExportTraceServiceRequest` per line, to
`telemetry/spans-*.jsonl`; metrics, one `ExportMetricsServiceRequest` per line, to
`telemetry/metrics-*.jsonl`; and log records, one `ExportLogsServiceRequest` per line, to
`telemetry/logs-*.jsonl`, cut, redacted and replaced when oversize as over OTLP. Each starts a
new file before one would grow past `file_max_mb`, deleting its oldest so `file_keep` of each
remain.

The [telemetry pipeline plan](../plans/00021-feature-telemetry-pipeline.md), the
[metrics and status plan](../plans/00025-feature-metrics-and-status.md) and the
[agent-analysis telemetry plan](../plans/00058-feature-agent-analysis-telemetry.md) record the
requirements.

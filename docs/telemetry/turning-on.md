---
type: concept
title: Turning telemetry on
description: The extras that install the OpenTelemetry SDK, the user config's [telemetry] table with its log-record switch and field limit, the headers file and the OTEL_EXPORTER_OTLP_* variables that override it.
covers:
  - pyproject.toml
  - src/orbit/telemetry/settings.py
  - src/orbit/telemetry/headers.py
  - src/orbit/telemetry/startup.py
  - src/orbit/cli/telemetry.py
---

# Turning telemetry on

Orbit can export what it does as OpenTelemetry spans and metrics, to a collector over OTLP, to
stderr, or to files. It's off unless the user config turns it on, and then needs an extra that
installs the OpenTelemetry SDK: `orbit[telemetry]` for OTLP over HTTP, the console and the files,
or `orbit[telemetry-grpc]` for OTLP over gRPC.

```sh
uv tool install '/path/to/orbit[telemetry]'    # or: pip install 'orbit[telemetry]'
```

Telemetry configured without its extra stops `orbit-tui chat` and `orbit serve` with status 2:
`Telemetry is configured but not installed: pip install 'orbit[telemetry]'`. With it off, orbit
imports nothing of the SDK.

## `[telemetry]`

`[telemetry]` in the user config sets it up:

```toml
[telemetry]
exporter = "otlp"                 # "none" (the default), "otlp", "console" or "file"
endpoint = "http://localhost:4318"  # the collector's base URL; the exporter's default if unset
protocol = "http/protobuf"        # or "grpc"
headers_file = "otel-headers"     # headers sent to the collector; chmod 600
file_max_mb = 50                  # the file exporter's files grow to this size each
file_keep = 5                     # and this many are kept
metrics_interval_s = 60           # metrics are exported this often, in seconds
service_name = "orbit"            # the service.name spans and metrics are sent under
content_logs = true               # whether log records are sent over OTLP or to files
log_field_kb = 128                # each text field in a log record is cut past this; 0 for none
```

`content_logs` turns orbit's log records on or off: the conversation, agents' work and commands,
and orbit's own warnings, each tied to the span it happened in; spans and metrics go as they would
either way. Log records go over OTLP or to files, never to the console (see
[Exporters](exporters.md)). Each text field in a record longer than `log_field_kb` KB is cut to
its first and last halves around `… N KB cut by orbit's log_field_kb …`, and secrets in it, the headers' values among them, are redacted (see
[Redacting and cutting telemetry text](redaction.md)).

Over HTTP, orbit adds `/v1/traces` to `endpoint` for spans, `/v1/metrics` for metrics and
`/v1/logs` for log records; over gRPC it's used as it is, such as `collector:4317`. An unknown key
in `[telemetry]`, or a value it doesn't take, stops orbit with status 2 and a message naming the
file and the key; a `metrics_interval_s` that isn't a whole number of seconds, at least 1, is one,
as is a negative `log_field_kb`. The `"console"` and
`"file"` exporters are in [Exporters](exporters.md).

## The headers file

`headers_file` is taken from the config directory if relative, with `~` expanded, and holds one
`Name: value` per line, such as `Authorization: Bearer …`; blank lines and lines starting with `#`
are ignored. As it holds secrets, it must be readable by you alone: one others can read stops orbit
with status 2 and `run chmod 600 <path>`. The headers are never passed to agents (see
[Agents' own telemetry](agent-telemetry.md)).

## The environment

The standard variables override the configuration: `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` for spans,
`OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` for metrics and `OTEL_EXPORTER_OTLP_LOGS_ENDPOINT` for log
records, each used as it is, or else `OTEL_EXPORTER_OTLP_ENDPOINT`, a base URL, for `endpoint`;
and `OTEL_EXPORTER_OTLP_HEADERS` and then `OTEL_EXPORTER_OTLP_TRACES_HEADERS` for spans,
`OTEL_EXPORTER_OTLP_METRICS_HEADERS` for metrics or `OTEL_EXPORTER_OTLP_LOGS_HEADERS` for log
records (`name=value` pairs separated by commas) over the headers file's, header by header.

The [telemetry pipeline plan](../plans/00021-feature-telemetry-pipeline.md) and the
[agent-analysis telemetry plan](../plans/00058-feature-agent-analysis-telemetry.md) record the
requirements.

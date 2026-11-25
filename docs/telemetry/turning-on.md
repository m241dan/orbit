---
type: concept
title: Turning telemetry on
description: The extras that install the OpenTelemetry SDK, the user config's [telemetry] table, the headers file and the OTEL_EXPORTER_OTLP_* variables that override it.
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

Telemetry configured without its extra stops `orbit chat` and `orbit serve` with status 2:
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
```

Over HTTP, orbit adds `/v1/traces` to `endpoint` for spans and `/v1/metrics` for metrics; over
gRPC it's used as it is, such as `collector:4317`. An unknown key in `[telemetry]`, or a value it
doesn't take, stops orbit with status 2 and a message naming the file and the key; a
`metrics_interval_s` that isn't a whole number of seconds, at least 1, is one. The `"console"` and
`"file"` exporters are in [Exporters](exporters.md).

## The headers file

`headers_file` is taken from the config directory if relative, with `~` expanded, and holds one
`Name: value` per line, such as `Authorization: Bearer …`; blank lines and lines starting with `#`
are ignored. As it holds secrets, it must be readable by you alone: one others can read stops orbit
with status 2 and `run chmod 600 <path>`. The headers are never passed to agents (see
[Agents' own telemetry](agent-telemetry.md)).

## The environment

The standard variables override the configuration: `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` for spans
and `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` for metrics, each used as it is, or else
`OTEL_EXPORTER_OTLP_ENDPOINT`, a base URL, for `endpoint`; and `OTEL_EXPORTER_OTLP_HEADERS` and
then `OTEL_EXPORTER_OTLP_TRACES_HEADERS` for spans or `OTEL_EXPORTER_OTLP_METRICS_HEADERS` for
metrics (`name=value` pairs separated by commas) over the headers file's, header by header.

The [telemetry pipeline plan](../plans/00021-feature-telemetry-pipeline.md) records the
requirements.

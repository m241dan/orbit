---
type: concept
title: Exporting and warnings
description: The resource spans, metrics and log records describe orbit with, no sampling, log records' bodies and oversize records, batching and the flush on closing, and where telemetry's warnings show.
covers:
  - src/orbit/telemetry/otel.py
  - src/orbit/telemetry/exporters.py
  - src/orbit/telemetry/run.py
  - src/orbit/tui/warning_capture.py
  - src/orbit/cli/telemetry.py
---

# Exporting and warnings

Every span is kept: there's no sampling. Spans describe the orbit that made them with
`service.name`, `service.version`, `service.namespace` (`orbit-serve`, or `orbit-chat` for a chat,
running its own control plane or joining one), `service.instance.id`, new each start, and
`host.name`, as do metrics and log records.

## Log records

`Telemetry.record(name, body, attributes, severity, parent)` emits one log record: its event name
is `name`, its body `body` as a JSON string, redacted and cut as `log_field_kb` says (see
[Redacting and cutting telemetry text](redaction.md)), with every OTLP header value orbit sends,
from the headers file and the environment, redacted as `otlp-header`, and every running agent's
token redacted as `orbit-token`: the agent desk hides a token with `Telemetry.hide(value, kind)`
when it opens the agent and forgets it with `Telemetry.forget(value)` when it closes it, however
the agent's run ends, so only live agents' tokens are held. Its severity is INFO, WARN or ERROR,
and it carries the trace and span id of `parent`, or of orbit's current span, so a record ties to
the span it happened in; outside any span it carries none. A record whose body and
attributes still take over 1 MB serialized (exactly 1 MB is sent whole) is sent instead as
`orbit.log.oversize`, as Loki would refuse the whole push. It has an empty body, and keeps only
the attributes that are ids, bools and numbers, and strings of at most 256 bytes in UTF-8, leaving
out longer strings and sequences, plus `orbit.log.name`, the original name, and `orbit.log.size`,
its size in bytes; so it stays well under 1 MB even when its attributes were what made it too
large. `prepare_record` in `orbit.tracing.redaction` decides this (see
[Redacting and cutting telemetry text](redaction.md)).

## Sending and flushing

Spans and log records are batched and sent in the background, and metrics every
`metrics_interval_s`; when `orbit-tui chat` closes, or `orbit serve` stops gracefully, orbit waits at
most 5 seconds for the spans, metrics and log records not yet sent, side by side, then logs one
warning naming how many spans it dropped, such as `Telemetry dropped 3 spans it couldn't export.`,
and one naming how many log records, such as `Telemetry dropped 2 log records it couldn't
export.`, each only when some were dropped. Both are counted the same way, by one `ExportCounts`
each: produced, less successfully exported. A failing log export leaves spans and metrics as
they'd be.

## Warnings

`orbit serve` logs warnings, from orbit and OpenTelemetry alike (an unreachable collector, say, or
a span file that can't be written), to stderr. `orbit-tui chat` keeps them off the screen while the TUI
runs, showing each kind (the same logger and message) once per run as a transcript note (`⚠
Telemetry: …` for telemetry's), and prints every one to stderr, in order, after it closes, followed
by the dropped spans' warning. Orbit's unexpected errors are printed after it closes with their
tracebacks; those the conversation already shows aren't noted again, while the rest, such as a
failure flagging a workspace served or not as orbit cleans up after another, are noted like any
warning.

With a log pipeline (`otlp` or `file`, and `content_logs` on), orbit's own warnings and errors are
also sent as `orbit.log` log records, by `orbit serve` and `orbit-tui chat` alike, while still showing
where they do above; OpenTelemetry's never are (see [Content logs](content-logs.md)).

The [telemetry pipeline plan](../plans/00021-feature-telemetry-pipeline.md) and the
[agent-analysis telemetry plan](../plans/00058-feature-agent-analysis-telemetry.md) record the
requirements.

---
type: concept
title: Exporting and warnings
description: The resource spans and metrics describe orbit with, no sampling, batching and the flush on closing, and where telemetry's warnings show.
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
`host.name`, as do metrics.

## Sending and flushing

Spans are batched and sent in the background, and metrics every `metrics_interval_s`; when `orbit
chat` closes, or `orbit serve` stops gracefully, orbit waits at most 5 seconds for the spans and
metrics not yet sent, then logs one warning naming how many spans it dropped, such as `Telemetry
dropped 3 spans it couldn't export.`

## Warnings

`orbit serve` logs warnings, from orbit and OpenTelemetry alike (an unreachable collector, say, or
a span file that can't be written), to stderr. `orbit chat` keeps them off the screen while the TUI
runs, showing each kind (the same logger and message) once per run as a transcript note (`⚠
Telemetry: …` for telemetry's), and prints every one to stderr, in order, after it closes, followed
by the dropped spans' warning. Orbit's unexpected errors are printed after it closes with their
tracebacks; those the conversation already shows aren't noted again, while the rest, such as a
failure flagging a workspace served or not as orbit cleans up after another, are noted like any
warning.

The [telemetry pipeline plan](../plans/00021-feature-telemetry-pipeline.md) records the
requirements.

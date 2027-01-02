---
type: concept
title: Check spans
description: The orbit.check_set span of each run of a named set and of each background round; the startup check's orbit.startup_check span is gone with it.
covers:
  - src/orbit/agent/application/set_trace.py
  - src/orbit/agent/application/background_runs.py
  - src/orbit/agent/application/background_findings_reads.py
  - src/orbit/agent/application/scenario_runs.py
---

# Check spans

The `orbit.startup_check` span is no longer recorded: the startup check is gone, replaced by the
habitat's proof, traced in its `orbit.habitat.build` span (see
[The startup check](../verification/startup-check.md)).

## `orbit.check_set`

One span for each run of a named set of verification steps, which a trigger with
`checks = "<set>"` asks for as it fires, from the run's start until it ends; a run queued behind
another has its own span once it starts. Each starts its own trace: it's a root span, though what
fires the trigger, such as a task's landing, may be in another's. The span is current while the
run goes, so the events it publishes carry its trace context, and each step it runs, the tree's
setup (`setup`) first if there is one, is an `orbit.verify.step` child, timed and with its result
and the CPU seconds its container used as for an agent's call (see
[Agent spans](agent-spans.md#orbitverifystep)).

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.workspace.id` | string | The workspace's id (`unregistered` for one no store registers). |
| `orbit.verify.set` | string | The set's name, such as `mutation`. |
| `orbit.verify.result` | string | How the run came out: `passed`, `failed`, `killed` (the system killed a step every time it ran), or `cancelled`, as when the user cancels its agent, a storage halt stops it or orbit closes meanwhile; absent when it couldn't run or broke on a bug. |
| `orbit.verify.failed_step` | string | The step that failed or was killed, `setup` for the tree's setup; absent unless one did. |

The result and the failed step are recorded together once the run has added its notice of a
failure, so a run cancelled before then is just `cancelled`, with no failed step. A run that
couldn't run, as when git couldn't find the base's latest commit or make its checkout, has no
result, but the span's error status with the error's message, and an `exception` event.

## Background rounds

Each round of a [background set](../verification/background-sets.md) records an `orbit.check_set`
span too, started with no current span, so it's a root whatever kicked the runs, and covering the
round from its request, before its wait for memory, through its run to the end of the findings
report after it; a round whose report waits behind another read keeps its span open until then.
The span is current while the round goes, so each step it runs, the tree's setup first, is an
`orbit.verify.step` child, as for a set's run. It has the workspace and the set, as above, no
`orbit.verify.result` or `orbit.verify.failed_step`, and:

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.verify.background` | bool | Always true: the run was a background round. |
| `orbit.background.asked` | bool | Whether the round ran for a planner's ask (`run_background_tests`). |
| `orbit.background.wait_seconds` | double | From the round's request until it started, holding its memory; absent if it never started. |
| `orbit.background.run_seconds` | double | From the round's start until it ended; absent if it never started. |
| `orbit.background.ending` | string | Why it ended: `finished`, `more`, `broken`, `overtime` or `stopped` as the round said, `cancelled`, or `raised` when it failed on a bug. |
| `orbit.background.cancelled_by` | string | Who cancelled it: `user` from the agents pane, `orbit` otherwise (the set no longer due, a storage halt, a workspace dropped, closing); absent unless cancelled. |
| `orbit.background.new_findings` | int | How many new findings its report raised through a trigger that queued a task for them; 0 when there were none, the report was held back, the read failed or was cancelled, or a later round's report replaced its own before it ran. |

A broken round's reason, and a raised round's error, is the span's error, redacted and cut to
4 KB as `cut_span_text` says (see [Redacting and cutting telemetry text](redaction.md#cutting)).
The findings themselves never go on the span: their read and report have their own
`orbit.background.findings` span, starting its own trace.

A run of Orbit's own `scenarios` set adds an event for each scenario it couldn't record, and for
each whose confirming run passed (see
[Hidden scenarios](../verification/scenarios.md#running-them)), never a step's output:

| Event | Attributes | When |
| --- | --- | --- |
| `orbit.scenario.unrun` | `orbit.scenario.id`, `orbit.scenario.verdict` (`killed`, `unstarted` or `unprepared`) | The scenario's step was killed every time it ran, or couldn't start, or orbit couldn't prepare its files or workroom, so its status is left as it was. |
| `orbit.scenario.unsaved` | `orbit.scenario.id`, `error` | Saving the run's results and then counting its scenarios' runs as `unsaved` both failed, or saving its steps' outputs failed, so none of that save is kept; noted for each scenario it held. |
| `orbit.scenario.flaky` | `orbit.scenario.id` | The run confirming the scenario's first failure passed, so it's recorded `passing` and nothing is queued. |
| `orbit.scenario.unrecorded` | `orbit.scenario.id`, `orbit.scenario.reason` (`changed`, `unfired`, or `unknown` for a scenario gone from the store; always a code, never a sentence) | The scenario was rewritten or edited since its run fired, no fire holds the run, or the scenario has left the store, so its verdict is left unrecorded. |
| `orbit.scenario.unread` | `orbit.scenario.count`, `error` | Reading the ready scenarios' commands for a run failed, so no run starts and each is counted `unsent`, noted with their count on the span current where the set was fired. |

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.

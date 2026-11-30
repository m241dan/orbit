---
type: concept
title: Check spans
description: The orbit.startup_check span of each run of the startup check, and the orbit.check_set span of each run of a named set.
covers:
  - src/orbit/agent/application/startup_trace.py
  - src/orbit/agent/application/set_trace.py
---

# Check spans

## `orbit.startup_check`

One span for each run of the startup check, which runs the verification steps once on the base
commit as the `startup-check` trigger fires on `session_started`, as a workspace's background work
starts, from its start until it ends. Each starts its own trace: it's a root span, though what
starts the check, such as the first frontend's `Attach`, may be a command's. The span is current while the check runs, so the events it publishes carry its
trace context, and each step it runs, the tree's setup (`setup`) first if there is one, is an
`orbit.verify.step` child, timed and with its result as for an agent's call.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.workspace.id` | string | The workspace's id (`unregistered` for one no store registers). |
| `orbit.verify.result` | string | How the check came out: `passed`, `failed`, `killed` (the system killed a step every time it ran), or `cancelled`, as when the user cancels its agent or orbit closes meanwhile; absent when it couldn't run or broke on a bug. |
| `orbit.verify.failed_step` | string | The step that failed or was killed, `setup` for the tree's setup; absent unless one did. |
| `orbit.startup_check.fix_added` | boolean | Whether the `startup_check_failed` triggers, such as `startup-fix`, added a task to fix the step that failed. |

The result, the failed step and the fix are recorded together once the check has published its
result (`StartupChecked`), after adding its fix draft, so a check cancelled before then, even
while it adds the draft, is just `cancelled`, with no failed step and no fix added. A check that
couldn't run, as when git couldn't make its snapshot of the base, or that breaks on a bug before
then, as when its fix draft can't be saved, has no result, but the span's error status with the
error's message, and an `exception` event.

## `orbit.check_set`

One span for each run of a named set of verification steps, which a trigger with
`checks = "<set>"` asks for as it fires, from the run's start until it ends; a run queued behind
another has its own span once it starts. Each starts its own trace: it's a root span, though what
fires the trigger, such as a task's landing, may be in another's. The span is current while the
run goes, so the events it publishes carry its trace context, and each step it runs, the tree's
setup (`setup`) first if there is one, is an `orbit.verify.step` child, timed and with its result
as for an agent's call.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.workspace.id` | string | The workspace's id (`unregistered` for one no store registers). |
| `orbit.verify.set` | string | The set's name, such as `mutation`. |
| `orbit.verify.result` | string | How the run came out: `passed`, `failed`, `killed` (the system killed a step every time it ran), or `cancelled`, as when the user cancels its agent, a storage halt stops it or orbit closes meanwhile; absent when it couldn't run or broke on a bug. |
| `orbit.verify.failed_step` | string | The step that failed or was killed, `setup` for the tree's setup; absent unless one did. |

The result and the failed step are recorded together once the run has added its notice of a
failure, so a run cancelled before then is just `cancelled`, with no failed step. A run that
couldn't run, as when git couldn't find the base's latest commit or make its snapshot, has no
result, but the span's error status with the error's message, and an `exception` event.

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.

---
type: concept
title: Pauses
description: Which runtime a usage limit or an outage pauses, what each lane does while it's paused, and the line saying a run is paused.
covers:
  - src/orbit/agent/application/lane_runner.py
  - src/orbit/agent/application/limit_pause.py
  - src/orbit/agent/application/work_turns.py
  - src/orbit/tui/view/sessions.py
  - src/orbit/tui/view/place.py
---

# Pauses

A run stops and starts again by itself when an agent hits its runtime's
[usage limit](usage-limits.md) or finds its [API not answering](api-outages.md).

## Pauses per runtime

A pause belongs to the runtime whose agent hit the limit or the outage, the runtime of the task's
role (see `runtime` under [Roles and `.orbit/config.toml`](../../README.md#roles-and-orbitconfigtoml)),
and one runtime's pause never stops another's work but where order matters. The work lane keeps its
order, so it waits out the pause, starting with the task it stopped at, even if a later task's role
runs on another runtime. Every other lane, such as `review`, skips the tasks whose role runs on the
paused runtime and runs its next task on a runtime that isn't paused, then the tasks it skipped once
the pause ends or `ctrl+s` cancels it.

A task in any lane can start a pause: when a review, or any task in a lane other than `work`, has
its agent hit its runtime's usage limit or find its API down, that runtime pauses just as it would
for the work lane, timed by the same rules, on the same backoff, and shown by the same line, and the
task is left pending to run again once the pause ends, `ctrl+s` cancels it or you run the tasks.

One pause shows at a time: while a runtime is paused, another runtime hitting its limit leaves the
first pause in force, and its tasks are skipped too until that pause ends, when they run again (and
pause their runtime then, if its limit still holds); the work lane hitting a limit of its own
replaces a pause another lane started, as it must wait anyway. During a pause another lane started,
the work lane runs its queued tasks in order up to the first one whose role runs on the paused
runtime, then waits for that pause to end and goes on from there. With every role on Claude, the
work lane and every lane's tasks wait out Claude's pause. What Kiro's limits and outages look like
is under [Running agents on Kiro](../../README.md#running-agents-on-kiro).

## The paused line

While a run waits to start again, after a usage limit or an outage, a line by the prompt says so,
with the runtime it's paused on and the time it starts again in local time: `run paused: claude's
API isn't answering; trying again at 14:20` for an outage, or `run paused: usage limit on claude;
starts again at 18:01` for the usage limit (`run paused; starts again at 14:20` for a reason this
orbit doesn't know, from a newer server; a pause from a server that doesn't name its runtime is
Claude's). The session's row in the picker says the same (see
[The session picker](../sessions/session-picker.md)). The line goes once the run starts again,
`ctrl+s` cancels the wait, switching sessions drops it, or a run you start replaces it. Frontends
get it as the session's `paused_until`, `paused_for` and `paused_runtime` (see
[the orbit protocol](../protocol.md)).

The [runtime port plan](../plans/00031-feature-runtime-port.md) records the requirements.

---
type: concept
title: Pauses
description: Which runtime a usage limit or an outage pauses, what each lane does while it's paused, the work lane's wait for the habitat, and the line saying a run is paused.
covers:
  - src/orbit/agent/application/lane_runner.py
  - src/orbit/agent/application/limit_pause.py
  - src/orbit/agent/application/work_turns.py
  - src/orbit/agent/application/session_state.py
---

# Pauses

A run stops and starts again by itself when an agent hits its runtime's
[usage limit](usage-limits.md) or finds its [API not answering](api-outages.md), or when a coder asks for what the habitat lacks.

## Pauses per runtime

A pause belongs to the runtime whose agent hit the limit or the outage, the runtime of the task's
role (see [A role's runtime](../configuration/runtime.md)),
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
is under [Kiro's limits and errors](../runtimes/kiro-errors.md).

## Waiting for the habitat

A coder's `needs_habitat` (in a workspace `[habitats] pod_commands` lists, once its held call
ends paused, see [Habitat needs](../habitats/needs.md#asking-without-ending-the-run)) ends the
work lane's run at its task, which goes back to pending, and
pauses the work lane with the reason `habitat`, with no time to start again and no runtime
paused: the lanes that start by themselves run on. The run starts again by itself once the
habitat is proven with a new slice, or, after the task's second ask, proven again with the same
slice (see [A second ask](../habitats/needs.md#a-second-ask)), or the waiting task is removed, once a halt then in force
lifts or the turn then running ends; meanwhile the user's run is
refused, `ctrl+s` leaves the wait as it is, and a restart is paused again (see
[Habitat needs](../habitats/needs.md)). A runtime's pause in force at the same time shows first.

## Waiting for an appeal

A coder's `appeal_spec` ends the work lane's run at its task, which goes back to pending with the
reason `Waiting for the planner's answer to appeal <id>.`, or, for a `repair` appeal, `Waiting for
a prover's repair of the test appeal <id> names.`; while it waits, for the planner's answer or a
prover's repair, the work lane's run ends at it and the user's run is refused with `The run waits
for the planner's answer to appeal <id>; remove the task that appealed to run the others.`, or,
while a prover repairs the test, `The run waits for a prover's repair on appeal <id>; remove the
task that appealed to run the others.`. The run starts again by itself once the appeal is
answered, or the waiting task is removed (see [Appeals](../reviews/appeals.md)). It sets no paused
line.

## The paused line

While a run waits to start again, after a usage limit or an outage, a frontend says so by its
prompt, as the web app's banner over the composer does (see
[The web app's panels](../web/panels.md#pauses-and-waits)),
with the runtime it's paused on and the time it starts again in local time: `run paused: claude's
API isn't answering; trying again at 14:20` for an outage, or `run paused: usage limit on claude;
starts again at 18:01` for the usage limit (`run paused; starts again at 14:20` for a reason this
orbit doesn't know, from a newer server; a pause from a server that doesn't name its runtime is
Claude's). While it waits for the habitat, the line says what for: `Run paused: waiting for the
habitat to gain protoc and postgres`, as `orbit status` and `orbit overview` do too. The session's row in the web app's session picker says the same (see
[The web app's pickers](../web/pickers.md#the-session-picker)). The line goes once the run starts again,
`ctrl+s` cancels the wait, switching sessions drops it, or a run you start replaces it. Frontends
get it as the session's `paused_until`, `paused_for`, `paused_runtime` and `paused_needs` (see
[Session state](../protocol/session-state.md)).

The [runtime port plan](../plans/00031-feature-runtime-port.md) records the requirements.

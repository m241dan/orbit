---
type: concept
title: Taking turns
description: The caps on coders and on check runs going at once across the workspaces a server serves, the lines they wait in, the gate on free memory, the gate on containers' memory limits that replaces it with habitats enabled, and how a wait shows.
covers:
  - src/orbit/agent/application/coder_slots.py
  - src/orbit/agent/application/check_slots.py
  - src/orbit/agent/application/memory_gate.py
  - src/orbit/agent/application/container_memory.py
  - src/orbit/agent/domain/memory.py
  - src/orbit/agent/external/meminfo.py
  - src/orbit/agent/domain/server.py
  - src/orbit/tui/view/common.py
---

# Taking turns

`max_coders` (4 unless set; 0 for no cap), in the `[server]` table of your `config.toml` (see
[The server settings](../serving/server-settings.md)), caps how many tasks whose
roles have `workspace = "worktree"`, the coder's among the built-in roles, run at once across every
workspace the server serves: tasks, fixes and startup-check fixes alike. Reviews, super reviews, the
planner and tasks of roles working elsewhere don't count and never wait, and a run stopped at the
usage limit or an API outage holds no slot until it starts again (see [Pauses](pauses.md)). A local
`orbit chat` serves one workspace and has no cap.

## The line

Each task takes a coder's slot as its agent starts and gives it back once it has ended, its
verification and merge included, however it ends. While every slot is taken, it waits in line
behind those that asked before it, and a workspace's next task joins the back, so workspaces take
turns.

A run waiting stays running. `ctrl+s` takes it out of line and holds it, as it stops any run, and
removing its workspace or switching its session drops its place. A run waiting follows its board:
it leaves the line as soon as its next task no longer takes a slot (removed, or one taking none put
ahead), running that task or finishing, and keeps its place, and then its slot, for a coder task
put ahead of the one it waited for.

## Showing the wait

The session's state says where a waiting run is in line (`waiting_for_coder`, see
[Session state](../protocol/session-state.md)), which the session picker, the line above the
prompt of a session viewed read-only, the task list and the workspace picker show (`waiting for a
coder: 2nd in line`, `⏳ waiting: 4 coders busy`, `waiting: 2nd`). On the task list, the task about
to run says so after its settings, with how many coders hold the slots: `⏳ waiting: 3 coders busy`,
or `⏳ waiting for a coder` if that isn't known; it goes once the task gets a coder.

## Check runs

`max_checks` (2 unless set; 0 for no cap), in the same `[server]` table, caps how many check runs
go at once across every workspace the server serves: a task's verification, an agent's
`run_check` call, a startup check and a check-set run each count as one, from its setup step, if
any, to its last step, and give the slot back however they end. Others wait in a line of their
own, first come, first served, across workspaces. A task keeps its coder's slot while its checks
wait for one. A local `orbit chat` has no cap.

Of a session's tasks, only a task's verification and a work-lane agent's `run_check` wait for a
check slot: lane and review agents have no steps to run, so their `run_check` is refused before
it reaches the line. While one waits, the session's state says so (`waiting_for_checks` for the
task whose checks wait, with its place in line and how many check runs hold the slots), and the
task list shows `⏳ waiting for checks: 2nd in line` (`next in line` at 1) on that task's own row
while it's running or verifying, and on no other: the task being verified, or the work-lane
agent's task. Several tasks waiting each say so. The session
picker `waiting for checks: 2nd in line` and the workspace picker `waiting: 2nd`. `ctrl+s`, or
cancelling the task, takes it out of line, running no step; removing its workspace or switching
its session drops its places. A startup check or a check-set run waiting shows as its agent, as it
does while it runs.

## Free memory

`min_free_memory_gb`, in the same `[server]` table, unset by default, gates coders and check runs
on free memory: while the memory Linux says is available (`MemAvailable` in `/proc/meminfo`) is
below it, no coder task's agent and no check run starts. Each takes its slot first, coder's or
check run's, keeps it while it waits, and passes the gate before it starts, waiting with no
timeout until there's enough. One reading every 5 seconds serves every run waiting, letting them
all through once it shows enough free. Unset, or where the free
memory can't be read, as off Linux, there's no gate. Planner turns and reviews don't pass it, as
they take neither slot, nor does a local `orbit chat`.

While a run waits, the session's state says so (`waiting_for_memory`, with its task, if a task
asked for it, and the bytes free and needed), the task list shows `⏳ waiting for memory: 1.2 GB
free, needs 2 GB` (one decimal, a GB being 10⁹ bytes; the state carries the free bytes rounded
to that tenth of a GB, so a reading that moves less tells no one) on that task's row while it's pending,
running or verifying, the session picker `waiting for memory: 1.2 GB free, needs 2 GB` and the
workspace picker `waiting: memory`. `ctrl+s`, cancelling the task, removing its workspace or
switching its session ends the wait, starting nothing and giving back the slot it holds.
`ctrl+s` and cancelling a task end only the stopped task's own wait: the session's other check
runs waiting for memory keep waiting, while removing the workspace or switching the session ends
all of its waits.

## Containers' memory limits

With [`[habitats] enabled`](../habitats/settings.md), every turn and check run starts a container
limited to `[habitats] memory_mb` MB, so the gate counts those limits rather than the host's free
memory: `min_free_memory_gb` is ignored, and `ContainerMemory` (in
`orbit.agent.application.container_memory`), one per control plane, gates them instead. A turn,
as [How a turn runs in a container](../habitats/runs.md) says, holds its container's limit from
just before the container starts until it's removed; a check run (a task's verification, an
agent's `run_check`, a named set's run, or the habitat builder's proof) holds one, once it holds
its check slot, for the rest of its run, as its steps' containers run one at a time.

A limit is held while what the runner can give containers (its `capacity`, read once, the first
time a limit is held, see [The runner](../habitats/runner.md#the-wire)) less the limits already
held is at least it; otherwise it waits in one line across every workspace served, first come,
first served, with no timeout, a later one never passing one waiting before it, however small.
`count_passing` (in `orbit.agent.domain.memory`) decides who passes. Each limit given back, as a
container is removed or a run ends however it does, cancellation included, lets the head of the
line try again. A limit above the whole capacity passes alone, once nothing else is held, rather
than waiting forever. With `memory_mb = 0` nothing waits; while the capacity can't be read, as
when the runner doesn't answer, nothing waits either, an `orbit.habitat.capacity_unread` event is
recorded on the span current, and the next hold reads it again. A wait cancelled, as when its
task is stopped, leaves the line holding nothing.

A wait shows as the free-memory gate's do, through the same `waiting_for_memory` activity: the
memory free is what the limits held leave of the capacity (`0` when they fill it) and the memory
needed the run's limit, a MB being 2²⁰ bytes, so with 8 GB of capacity and two 4096 MB turns
running, a third shows `⏳ waiting for memory: 0 GB free, needs 4.3 GB`.

Both gates count memory in one unit type, `Memory` (in `orbit.agent.domain.memory`): an amount in
bytes, ordered and added, made from MB by `convert_megabytes` and read back in whole MB, rounded
down, by its `megabytes`, the one place a MB's bytes are defined. The capacity, the limits held
and lent, the free memory read and what a wait shows are all `Memory`, so the gate's arithmetic
can't mix MB with bytes; MB as plain numbers stay only at the edges: `[habitats] memory_mb`,
`orbit runner --memory-mb`, the runner wire's `memory_mb` fields and Podman's `--memory <n>m`.

An agent's `run_check` and its `complete_task` verification run while its turn is still live,
the turn's container holding its limit, so a container asked for by a task whose containers in
that workspace already hold limits, as that check run's is, borrows them rather than waiting behind them, which would wait
forever: it holds only what they don't cover (`count_borrowed`), and lends what it holds on in
turn while it runs. One whose borrowing covers its limit, as with one `memory_mb` for every
container, holds nothing more and passes at once, ahead of the line; one that still needs some
waits in line for the rest. `is_passing_at_once` (in `orbit.agent.domain.memory`) decides, given
what the asker lends. So a turn and its own check need room for one limit beyond what others
hold: with capacity for four 4096 MB turns all running, each one's check still runs, while a
check of a task with no turn running waits. A borrowed limit is lent back as the check ends, and
the turn's own given back as its container is removed, so nothing stays held.

The [coder cap and control-plane stream plan](../plans/00018-feature-coder-cap-and-control-plane-stream.md)
records the requirements, and the [batches plan](../plans/00059-feature-batches.md) those of
the check cap and the memory gate.

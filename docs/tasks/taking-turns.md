---
type: concept
title: Taking turns
description: The caps on coders, on check runs and on background tests going at once across the workspaces a server serves, the lines they wait in, the gate on containers' memory limits, the room it keeps for a Forge pod and its local_pods cap on Forge pods, the forge smith a waiting coder starts at once, and how a wait shows.
covers:
  - src/orbit/agent/application/coder_slots.py
  - src/orbit/agent/application/check_slots.py
  - src/orbit/agent/application/container_memory.py
  - src/orbit/agent/domain/memory.py
  - src/orbit/agent/domain/server.py
---

# Taking turns

`max_coders` (4 unless set; 0 for no cap), in the `[server]` table of your `config.toml` (see
[The server settings](../serving/server-settings.md)), caps how many tasks whose
roles have `workspace = "worktree"`, the coder's among the built-in roles, run at once across every
workspace the server serves: tasks and fixes alike. Reviews, super reviews, the
planner and tasks of roles working elsewhere don't count and never wait, and a run stopped at the
usage limit or an API outage holds no slot until it starts again (see [Pauses](pauses.md)). An
orbit running its backend in-process, as `orbit overview` may, serves one workspace and has no cap.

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
[Session state](../protocol/session-state.md)), which a frontend shows: in the web app, the
session picker, the banner over the composer of a session viewed read-only, the task list and the
workspace picker (`waiting for a coder: 2nd in line`, `waiting: 4 coders busy`, `waiting: 2nd`;
see [The web app's pickers](../web/pickers.md) and
[The web app's panels](../web/panels.md#pauses-and-waits)). On its task list, the task about
to run says so after its settings, with how many coders hold the slots: `waiting: 3 coders busy`,
or `waiting for a coder` if that isn't known; it goes once the task gets a coder.

## Check runs

`max_checks` (2 unless set; 0 for no cap), in the same `[server]` table, caps how many check runs
go at once across every workspace the server serves: a task's verification, an agent's
`run_check` call and a check-set run each count as one, from its setup step, if
any, to its last step, and give the slot back however they end. Others wait in a line of their
own, first come, first served, across workspaces. A task keeps its coder's slot while its checks
wait for one. An orbit running its backend in-process has no cap.

Of a session's tasks, only a task's verification and a work-lane agent's `run_check` wait for a
check slot: lane and review agents have no steps to run, so their `run_check` is refused before
it reaches the line. While one waits, the session's state says so (`waiting_for_checks` for the
task whose checks wait, with its place in line and how many check runs hold the slots), and the
web app's task list shows `waiting for checks: 2nd in line` (`next in line` at 1) on that task's own row
while it's running or verifying, and on no other: the task being verified, or the work-lane
agent's task. Several tasks waiting each say so. Its session
picker shows `waiting for checks: 2nd in line` and its workspace picker `waiting: 2nd`. `ctrl+s`, or
cancelling the task, takes it out of line, running no step; removing its workspace or switching
its session drops its places. A check-set run waiting shows as its agent, as it
does while it runs.

## Containers' memory limits

Every check run starts a container limited to `[habitats] memory_mb` MB, and every turn one
limited to its role's workspace level's size, the task's `workspace_level`
(`choose_turn_memory`): `reader_memory_mb` at `none` or `read`, `agent_memory_mb` at `write`
and `memory_mb` at `shell` (see [Habitat settings](../habitats/settings.md)), so the gate counts
those limits rather than the
machine's free memory: `ContainerMemory` (in `orbit.agent.application.container_memory`), one per
control plane, gates them. `min_free_memory_gb`, in the `[server]` table, is accepted and
ignored: nothing gates runs on the machine's free memory. A turn,
as [How a turn runs in a container](../habitats/runs.md) says, holds its container's limit from
just before the container starts until it's removed; a check run (a task's verification, an
agent's `run_check`, a named set's run, a project's setup, a proof's, hidden variant's, appeal
repair's or landed proof's runs, proofs tried before a fix, or the habitat builder's proof) holds
one before it takes its check slot, for the rest of its run, as its steps' containers run one at a
time. A pair's integration check, whose two containers run at once, holds both sides' limits
summed as one hold, then one slot, through the provider's session's seat, before either side
enters its pod (see [The integration check](../habitats/pairs.md#the-integration-check)). `CheckSeat.hold` (in `orbit.agent.application.check_slots`) takes
the memory first and the slot inside it, so no run holds a slot while it waits for memory: a run
holding the only slot while waiting for memory that turns hold, while those turns' own checks wait
for the slot, would wait forever. A run waiting for memory holds no place in the slots' line, and
shows only as a memory wait; once it holds the memory, it waits for a slot as any check does,
giving the memory back if that wait ends.

A limit is held while what the runner can give containers (its `capacity`, read once, the first
time a limit is held, see [The runner](../habitats/runner.md#the-wire)) less the limits already
held is at least it; otherwise it waits in one line across every workspace served, with no
timeout of its own, at one of three ranks (`MemoryRank`, in `orbit.agent.domain.memory`, in order
`ahead`, `behind`, `last`), so coders go first when memory is short. Containers ranked `ahead`
pass first come, first served, before any ranked `behind` or `last`, whenever those arrived;
those ranked `behind` pass first come, first served among themselves, and only while no `ahead`
one waits; those ranked `last` pass first come, first served among themselves, and only while
no `ahead` or `behind` one waits. `last` is for background test rounds, which hold their memory
from `ContainerMemory.hold` directly, holding no check slot (see
[Background tests](#background-tests)). Within a rank a later one never passes one
waiting before it, however small, but for a container borrowing from its asker, as below. A
scenario writer's or an arbiter's turn (`choose_turn_rank`, from the roles in `BEHIND_ROLES`,
`scenario-writer` and `arbiter`) and a hidden named
set's run, a scenario run (`choose_set_rank`), wait `behind`; every other turn and check run,
task checks, proofs, setup, the habitat's proof, shown sets and a pair's integration check, waits
`ahead`; each work kind that isn't a turn or a set's run, task checks, a proof, a hidden proof
variant's run, the tree's setup, the habitat's proof, a pair's integration check and a running
agent's command, which waits `ahead` whatever the agent's own rank (`SeatedWork`),
gets its rank from `choose_work_rank`, as `CheckSeat.hold` requires a rank of its caller and
`ContainerMemory.hold` a `MemoryHolding`: the rank, the holder's kind and whether it lends (see
[Room kept for a Forge pod](#room-kept-for-a-forge-pod)). A
`behind` or `last` container already running is never stopped when one ranked before it starts waiting; it only
gives way to those waiting when its memory is next free. Each holds its own size, as above, and
the ranks need no setting of their own. `find_passing` (in `orbit.agent.domain.memory`) decides who
passes, taking the ranks in order with `count_passing` within each. Each limit given back, as a container is removed
or a run ends however it does, cancellation included, lets the line try again. A limit above the whole capacity passes alone, once nothing else is held, rather
than waiting forever. A container a size of `0` leaves unlimited, as `memory_mb = 0` leaves
every check's, never waits for memory and holds none; while the capacity can't be read, as
when the runner doesn't answer, nothing waits for memory either, an
`orbit.habitat.capacity_unread` event is recorded on the span current, and the next hold reads it
again. With `local_pods` set, a pod is still counted in both cases and waits for a place (see
[Forge pods on this machine](#forge-pods-on-this-machine)). A wait cancelled, as when its
task is stopped, leaves the line holding nothing. A turn's wait in the line doesn't use up its
role's `timeout_minutes`: the limit pauses while the turn's container waits for its memory and
counts on once it holds it (see [Roles](../configuration/roles.md)); cancelling the run, the run
ending or Orbit shutting down still ends the wait.

While a run waits, the session's state says so (`waiting_for_memory`, with its task, if a task
asked for it, and the bytes free and needed): the memory free is what the limits held leave of
the capacity (`0` when they fill it) and the memory needed the run's limit, a MB being 2²⁰ bytes.
The web app's task list shows `waiting for memory: 0 GB free, needs 4.3 GB` (one decimal, a GB being 10⁹
bytes; the state carries the free bytes rounded to that tenth of a GB, so a reading that moves
less tells no one) on that task's row while it's pending, running or verifying, as with 8 GB of
capacity and two 4096 MB turns running a third does; its session picker shows `waiting for
memory: 0 GB free, needs 4.3 GB` and its workspace picker `waiting: memory`. An agent's
`run_command` command waiting for memory shows the same way, its `MemoryWait`'s `work`,
`command`, carried from its `MemoryHolding` (`COMMAND_HOLDING`) into the `Activity`, so it reads
`command waiting for memory: 0 GB free, needs 4.3 GB` (see
[A command in a Forge pod](../habitats/runs.md#a-command-in-a-forge-pod)). A pod waiting for one of
the `local_pods` places rather than for memory (see
[Forge pods on this machine](#forge-pods-on-this-machine)) shows its own words instead:
`ContainerMemory.find_waits` gives its `MemoryWait` the `pod_places` it waits for, `local_pods`,
for each waiter `find_placed` leaves without a place (`find_places_waited_for`, in
`orbit.agent.domain.memory`), and none for a placed one, which waits for memory; the
`Activity`'s `pod_places` carries it, so the web app reads `waiting for a Forge pod place
(local_pods 1)` on its task's row and in the session picker, and `waiting: pod place` in the
workspace picker, a command's wait prefixed `command` as above. The bytes free and needed are
still sent, so an app that doesn't know `pod_places` shows a memory wait as before. `ctrl+s`, cancelling
the task, removing its workspace or switching its session ends the wait, starting nothing and
holding nothing: `ctrl+s` and cancelling cancel the run waiting, while removing the workspace and
switching the session drop its waits, `ContainerMemory.drop` ending them cancelled as `Slots.drop`
ends places in the slots' line (`CheckSeat.drop` drops both). `ctrl+s` and cancelling a task end only the stopped task's own
wait: the session's other check runs waiting for memory keep waiting, while removing the
workspace or switching the session ends all of its waits.

The gate counts memory in one unit type, `Memory` (in `orbit.agent.domain.memory`): an amount in
bytes, ordered and added, made from MB by `convert_megabytes` and read back in whole MB, rounded
down, by its `megabytes`, the one place a MB's bytes are defined. The capacity, the limits held
and lent and what a wait shows are all `Memory`, so the gate's arithmetic
can't mix MB with bytes; MB as plain numbers stay only at the edges: `[habitats] memory_mb`,
`agent_memory_mb` and `reader_memory_mb`, `orbit runner --memory-mb`, the runner wire's
`memory_mb` fields and Podman's `--memory <n>m` and `--memory-swap <2n>m`; the swap the latter
allows, as much again as the limit, isn't counted as held.

An agent's `run_check` and its `complete_task` verification run while its turn is still live,
the turn's container holding its limit, so a container asked for by a task whose containers in
that workspace already hold limits, as that check run's is, borrows them rather than waiting behind them, which would wait
forever: it holds only what they don't cover (`count_borrowed`), and lends what it holds on in
turn while it runs. A prover's proof, hidden variant and appeal repair runs borrow the same way,
asked for as the prover's task, the id its turn container holds its limit under. Proofs tried
before a fix ask as their task too, and a pair's integration check as its provider's task, so they
borrow whatever its containers hold and their memory waits show on its row (the provider's only,
for a pair), though ordinarily no turn of it runs then to borrow from;
landed proofs, setup, named sets and the habitat's proof ask as no task and borrow nothing. A container whose asker holds any memory through its containers in that
workspace, borrowing ones included, passes at once, ahead of the line, at either rank:
one whose borrowing covers its limit, as with one `memory_mb` for every container, holds nothing
more, and one that still needs some holds the rest at once too, even past the capacity, so later
arrivals wait until it's given back; waiting in line for the rest could wait forever, as two turns
each short of their checks' limits would wait on each other. Concurrent runs of one asker, as an agent's
parallel `run_check` and `complete_task` or a prover's two `attach_proof` calls, share its loan:
the first borrows what the asker lends, and a second, finding nothing left to borrow while the
asker still holds its turn's limit, holds its own limit at once rather than waiting in line for
memory its own turn holds while the turn waits for its result. One whose asker holds nothing
waits in line: an `ahead` one passes at once when it fits behind the `ahead` ones waiting, the
`behind` ones ignored, and a `behind` one only when it fits and no `ahead` one waits.
`is_gate_passing_at_once` (in `orbit.agent.domain.memory`) decides whether an arrival passes at
once, and `find_gate_passing` who of the line passes, both given the line's rules and the
`local_pods` cap (`GateRules`) and whether each waiting one borrows (`choose_borrowing`, from
what its asker holds). So a turn and its own check need room for one limit beyond what others
hold: with capacity for four 4096 MB turns all running, each one's check still runs, while a
check of a task with no turn running waits. A borrowed limit is lent back as the check ends, and
the turn's own given back as its container is removed, so nothing stays held.

### Room kept for a Forge pod

The line above is the line as long as `[habitats] pod_commands` lists no workspace
(`choose_memory_line` gives `shared`, `SharedLine`): one pool every container lends into, where
only the capacity is checked; it doesn't ask who holds what. Once it lists any
workspace, known or not, the line keeps room for a Forge pod (`pod_room`), `ContainerMemory`
being given the line and the memory sizes as the control plane builds it (`find_memory_gate`, in
`orbit.agent.domain.habitat_settings`, through `HabitatParts.memory_gate`). Each hold then names
its kind (`HolderKind`): a turn is an `agent`, a shell-level turn holding `memory_mb` too; a check
run, a habitat's proof and a pair's integration check, its one hold for both sides, are each a
`pod`; a background round is a `round`, the only work ranked `last`. `ContainerMemory` keeps what
each kind holds (`HeldMemory`), and `find_gate_passing` decides who passes, through
`find_room_passing` (in `orbit.agent.domain.memory`) on this line, still rank by rank, nothing passing while one of a higher rank waits, agent or pod:

- An agent starts only if `memory_mb` would still be free or held by pods afterwards, and fits;
  if no agent is running, one always starts, whatever the sizes.
- Within a rank, waiting agents go first, first come, first served, then waiting pods, first come,
  first served, which start when they fit; while an agent waits, only the first pod in line may
  start, and only if no pod is running. If no pod is running, one always starts, whatever the
  sizes, even while agents wait. A round doesn't count as a pod running.
- A round starts only once no agent or pod of its rank waits, when it fits and `memory_mb` would
  still be free or held by pods afterwards, so it never takes the room kept for a pod. On a runner
  too small for an agent (`agent_memory_mb`), a pod and a round together, one round may start
  whenever it fits, and a pod arriving meanwhile starts at once, as no pod is running, even past
  the capacity. A running round is never stopped to make room.

Only a turn at the `shell` level lends its memory to its own checks and proofs, which still pass
at once as above (`choose_turn_lending`); a turn at any other level lends nothing, so its checks
wait in line as pods, which can't wait forever, since one pod always starts while none runs. On
the `shared` line every turn lends, as before (`choose_lending`).

The forge smith's turn starts at once, even past the capacity, while a running coder's
`needs_habitat` call waits for it (see
[Habitat needs](../habitats/needs.md#asking-without-ending-the-run)): `choose_turn_start` (in
`orbit.agent.domain.habitat_waits`) gives its hold the start `at_once` (`MemoryHolding.start`),
and the gate lets a waiting need of that start pass as one borrowing does, its memory then held as
an agent's (`is_starting_at_once`, in `orbit.agent.domain.memory`). Every other turn, and the forge
smith's when no coder waits for it, starts `in_line` and waits as above.

### Forge pods on this machine

`[habitats] local_pods`, unset by default, is the most Forge pods that run at once on this
machine: a check run, a habitat's proof, a pair's integration check (its one hold for both sides,
so a pair counts once) and, once workspaces run them, commands, all holds of the kind `pod`. It
applies on both lines, `shared` and `pod_room`, and unset it changes nothing. `ContainerMemory`
counts the pods holding memory beside the memory they hold (`HeldMemory.pod_count`), and a pod
passes only while fewer than `local_pods` hold, counted as memory is, as it's let in. A free
place goes only to a pod that would pass on memory: `find_gate_passing` (in
`orbit.agent.domain.memory`) first decides memory over the whole line, places and all, then
`find_placed` gives the free places to the pods that passed, first come, first served within
their rank, ranks in order, and memory is decided again over the placed pods and everything
else. The pods left without a place wait out of the line, so they hold up no agent or round,
which are never counted. So a pod that can't fit, such as a check with no turn to borrow from
while the turns hold the memory, leaves the place to a check behind it that borrows its turn's
memory, which starts at once, rather than keeping it while that turn waits on its check and
never gives its memory back; on the `pod_room` line, a borrowing pod counted first leaves a
waiting pod no longer alone, so the borrower takes the place there too. A pod that can fit still
takes the place first by order. A pod waits for a place
whatever its memory: one that borrows its turn's memory, which would pass at once, still counts
and still waits for a free place (`find_gate_passing`, `is_gate_passing_at_once`), and one with
no memory limit, or while the runner's capacity is unknown, is counted too. Memory, with this
count, still comes before the check slot, so nothing waits for a pod's place while it holds a
slot, and `max_checks` still caps check runs on its own: with `local_pods = 1` and
`max_checks = 2`, two workspaces' checks take turns, the second starting once the first's
container is removed, while a background round, never counted, may start beside the running
check.

The [coder cap and control-plane stream plan](../plans/00018-feature-coder-cap-and-control-plane-stream.md)
records the requirements, and the [batches plan](../plans/00059-feature-batches.md) those of
the check cap and the memory gate, the
[check slot and memory deadlock plan](../plans/00110-bugfix-check-slot-memory-deadlock.md) why
memory comes before the slot and proofs borrow from their prover, and the
[habitats update plan](../plans/00121-feature-habitats-update.md) the room kept for a Forge pod and `local_pods`.

## Background tests

Background test rounds have a cap of their own, `max_background_tests` (0 for any number), kept
by `BackgroundRuns` rather than the check slots: a round never takes a check slot, so task
checks, `run_check` calls and set runs never wait for one, and `max_checks` doesn't count them.
A round holds its container memory at the `last` rank, so it waits behind every turn and check
run when memory is short, and one already running is never stopped for them. How rounds are
chosen and when they stop is in
[Background sets](../verification/background-sets.md#scheduling-rounds-across-workspaces).

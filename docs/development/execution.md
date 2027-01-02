---
type: concept
title: Execution
description: orbit.execution, the helpers that know how work runs and nothing of what it is, and the thin wrappers the backend keeps around them.
covers:
  - src/orbit/execution/*.py
  - src/orbit/agent/application/lanes.py
---

# Execution

`orbit.execution` holds the helpers that know how work runs and nothing of what the work is, so
the backend, the CLI and a frontend built on orbit can all use them. It imports no orbit package, and neither the
backend's domain nor the protocol imports it (see [Code types](code-types.md)).

The package itself exports `ignore_change`, which takes any arguments and does nothing: the one
default for a sync callback no one watches, whatever it's told, such as `Slots`' `changed`,
`Background.ended`, `TurnSlot.freed`, the backend's `ContainerMemory`, merge holds, lane runner,
verifier, `UsageRecorder.recorded`, `WorkspaceHost`'s `owned` and `usage_recorded`, pair
landings' `KeyedJobs`, a served workspace's clone progress, the outbox's `deliver` and
`reserve`, the planner seat's `placed` and `freed`, `TaskPairs.ask_planner`, `NewSessions.forget`,
the session state's `idle`, the lane runner's `check`, the review lane's carry of proofs without
a `ProofStore` and the bootstrap's build lines. Its async
twin, `ignore_awaited`, takes any arguments too and returns `None` at once: the one stand-in for
an awaited callback no one watches, such as the habitat builder's `on_broken`, the habitat
detection's `watch`, the habitat waits' `resume`, `WorkspaceHost.catalog_changed`, the planner
seat's `answered`, `Tasks`' `changed`, an outcome's `cleanup`, the keeper's `catch_up` and a task
pair's `write_contract`. Contracts in `tests/test_contracts.py`, over `src`, `tests` and
`benchmarks`, fail on any lambda, of any arity, whose body is `None`, wherever it's written: a
call's argument, a default, an assignment or a dict or tuple value; and on any function outside a
class, nested ones included, sync or async, returning `None` whose body is only `...`, `pass` or
`return None`, a private copy of a no-op. A lookup whose `None` means "absent" is a named function
typed with its optional answer, one per kind of lookup, such as `WorkspaceHost`'s
`_find_no_usage` and the tests' `refuse_nothing`, `find_no_pause`, `find_no_role_answer`,
`find_no_usage`, `find_no_uploads` and `find_no_side`, each written once in a fakes module;
`desk`'s `_refuse_nothing`, whose `None` answers "no refusal", and
`tests/test_profiling.py`'s `backend_work`, which a profile is read for by name, are listed as
allowed with their reasons.

- `cancelling`: `cancelling()`, whether the task running now is being cancelled; `stop(task)`,
  which cancels a task and waits for it to end, a cancellation meant for the caller going on;
  `stop_all(tasks)`, which cancels each and waits for all, raising none of their outcomes;
  `cancel_and_wait(task)`, which cancels it and waits until it's done, raising nothing of its
  own, so the caller reads its outcome after; `shielded(future)`, a future's result that
  cancelling the awaiter doesn't cancel; and `waited_out(work)`, work that is always waited out.
- `background`: `Background` runs work in the background, one piece at a time, passing on a
  failure that escapes it rather than losing it with its task, and starting nothing once closed.
- `turns`: `TurnSlot` runs one turn at a time, refusing a second with its own `SlotBusy` while
  one runs and showing the slot busy meanwhile.
- `side_by_side`: `SideBySide` runs the jobs a callback picks, up to a number at once, each a
  task of its own, as the review lane does up to `review_slots`.
- `keyed_jobs`: `KeyedJobs` runs at most one job per key, each a task of its own: a second
  start under a running key does nothing, a job is forgotten as it ends and its result passed to
  an on-ended callback unless it was cancelled, `cancel(key)` stops and forgets one at once, and
  `close` stops them all and starts nothing more. A job that raises is forgotten without the
  callback, its error going to the event loop's exception handler, since the job should guard
  its own failures. `BatchRunner` starts its repositories and `Hub` drives its hubs through it,
  keeping what a result means, logging and retrying in Application.
- `pending`: `PendingWrites` keeps the keys whose writes are under way: `open()` opens a write,
  handing it a callback that names each key it writes as it learns it, and `wait_for(keys)`
  returns once every open write naming one of them has closed, however it ended, cancellation
  included; keys no open write names don't wait. A merge pass's carry of proofs names the task it
  files, so the task's carried proofs are read only once they're written (see
  [Finding proofs](../reviews/proofs.md#carried-by-the-fix-task)).
- `crew`: `Crew` owns many tasks, each forgotten as it ends, a failure ending only itself:
  `start(work)` runs work as a task of its own, its error going to the event loop's exception
  handler, and `track()` owns the task running now, such as a server's handler for one client,
  its error left to the server, and `run(work)` runs work as a task of its own and returns its
  result, its error left to the caller. `close` stops and awaits them all, one joining meanwhile
  included, and any joining once closed is cancelled at once; `stop` does the same but leaves
  the crew open to new tasks. The egress proxy's and the runner's servers and the web relay own
  their clients through one, and the proxy's `RefusalReporter` its reports, and `AgentRun` runs
  its `run_check` calls and its claims' verification through one, stopped as a turn killed for
  memory restarts and closed as the run ends.
- `racing`: `read_next_before(items, pending)`, the next item of an async iterator, or `None` once
  the items end or `pending` settles first, an item already queued by then still coming through;
  the read that loses is stopped, as the Kiro ACP runner reads notifications until a request's
  response arrives. `run_unless(work, interrupt)` runs two coroutines as tasks of their own
  and gives `Finished(result)` when `work` ends first, or in the same step, and `Interrupted()`
  when `interrupt` does, stopping the other; cancelled, it stops both and is cancelled once they
  have ended. The egress proxy streams a response this way, racing the client's disconnect.
  `expire_when(interrupt)` is a block under an `asyncio.Timeout` that expires once `interrupt`
  ends, the block raising `TimeoutError` with the timeout `expired()` as `asyncio.timeout`'s
  does, and `interrupt` stopped however the block ends; a task run and a conversational turn end
  this way once their role's time limit (`TurnDeadline.wait_out`) is used up.
- `slots`: `Slots` hands out a capped number of slots (0 for no cap), first come, first served:
  one asked for while every slot is taken, or while others wait, waits in line, each place
  belonging to a group's member and naming who asked, if anyone. A place dropped ends its wait
  without a slot, a wait cancelled leaves the line, and `changed` is called whenever the line
  changes. A `Seat` takes slots for one member, the member asked afresh each call; its `hold`
  holds a slot for a block, giving it back however the block ends, a dropped wait ending
  cancelled and running nothing. A holder's `alone` runs a block once it's the only one holding
  a slot, keeping its own and granting none meanwhile, holders waiting for that going one at a
  time; a dropped wait ends cancelled. The backend's `CoderSlots` and `CheckSlots` are `Slots` keyed by
  workspace and session, `CoderSeat` is `Seat`, and `CheckSeat` adds the session's places in
  line with the task waiting in each.
- `binding`: `strip_bind_address` gives a failed bind's `OSError` the OS's bare reason for its
  errno, without the address `socket.create_server` and asyncio's `create_server` wrap it in,
  so the control plane and `orbit web` say `Address already in use`; one without a positive OS
  errno, such as a host lookup's `socket.gaierror`, is kept as it is, so it keeps the resolver's
  reason.
- `sleeping`: `sleep_for` waits out a length of time, through a port tests replace with a clock
  of their own, and `read_monotonic_time` reads the monotonic clock (`MonotonicClock`) as the
  time since its arbitrary origin, which a wall-clock step leaves be.
- `readiness`: `wait_until_ready(is_exited, is_ready, tries, interval, sleep)` waits for a
  started process to be ready: up to `tries` times it gives `Exited()` if `is_exited` says so,
  else probes `is_ready` and gives `Ready()` at the first success, else sleeps `interval`, a
  sleep following the last probe too, and then gives `TimedOut()`. The integration pod waits for
  its services and the Kiro runner for its forwarder this way, each wording the outcome itself.
- `threads`: `ThreadedSession` runs a session on its own thread and event loop, as `orbit
  overview` runs an in-process backend.

The classes are generic cores taking callbacks. `orbit.agent.application.lanes` keeps
`Background` and `TurnSlot` under their names as thin wrappers that add what only the backend
knows, the crash report, `BusyChanged`, `Refused(BUSY)` and starting with no current span, so
their importers needn't change. Its `SessionGate`, with `OPEN_GATE`, its open value, is the
backend's own and has no counterpart here. Code that cancels a task and waits for
it does so through these helpers, so a cancellation meant for the caller is never swallowed.

The [orbit.execution plan](../plans/00038-refactor-orbit-execution.md) records why the helpers
moved out of the backend, and the [cancel sweep plan](../plans/00039-refactor-cancel-sweep.md)
why `stop_all` and `cancel_and_wait` joined them.

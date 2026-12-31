---
type: concept
title: Session state
description: The state each session carries in the Catalog and SessionStateChanged, from whether it's active and running to its activity, pauses, spending and merge holds, and when it's re-sent.
covers:
  - src/orbit/protocol/models.py
  - src/orbit/agent/application/session_state.py
---

# Session state

Each session in a `Catalog` carries its state as it is when the Catalog is sent:

- `active`: whether it's the workspace's open session, the one that runs work.
- `state`: `running` while a task run, a task in a lane of its own, a review or a planner turn
  is in progress, otherwise `idle`. A named set's run is on the base commit, not in a session,
  so it leaves the state `idle`.
- `viewers`: how many welcomed connections view it: the open session's, and, for another
  session, those attached to it (see [Attaching](attaching.md)).
- `activity`: what's in progress in the open session, in this order, each an
  `Activity(kind, task_id, position, busy, free_bytes, needed_bytes, work, pod_places)`: a `task_run` of task
  `task_id`,
  `waiting_for_coder` while that task waits for a coder, `waiting_for_checks` of task `task_id`
  while that task's verification or the `run_check` of the agent working on it waits for a
  check run's slot, one per waiting task in line's order, `waiting_for_memory` for each coder's
  turn or check run whose container waits for room under the runner's memory capacity, of its
  task `task_id`, null for a check run no task asked for, with `free_bytes` and `needed_bytes`,
  the capacity not yet held and the container's limit in bytes, and for each agent's
  `run_command` command whose Forge pod waits so too, with `work` set to `command`
  (`COMMAND_WORK`; `work` is an open set a newer server may extend, null for a turn or a check
  run, and for every other kind); a Forge pod that waits for one of the `[habitats] local_pods`
  places rather than for memory also has `pod_places`, that count, null for a wait for memory and
  every other kind (`pod_places` came within version 7: an older app, which ignores it, shows the
  wait as a memory wait), a `task_run` of each
  task running in a
  lane of its own (a lane other than the work lane whose tasks start by themselves, such as a
  custom role's), a `review` of task `task_id`, the task whose work it reviews,
  and a `planner` turn. Version 7 removed the `startup_check` kind, as the
  [startup check](../verification/startup-check.md) is gone (see
  [Compatibility](compatibility.md#deprecated)). A server runs at most
  `max_coders` tasks whose roles work in the worktree, such as the coder's, at once across its workspaces (see
  [Taking turns](../tasks/taking-turns.md)); a task run whose next such task waits for one has
  `waiting_for_coder` with `position`, its place in line, 1 next, across every workspace, and
  `busy`, how many coders hold the slots meanwhile. Likewise, at most `max_checks` check runs go
  at once; a task whose verification or work-lane agent's `run_check` waits for one, the only
  check runs of a session's tasks that do, has `waiting_for_checks`, with its `task_id`, its
  first `position` and `busy`, how many check runs hold the slots. `position` and `busy` are null
  for every other kind, and `free_bytes` and `needed_bytes` for every kind but
  `waiting_for_memory`. The session is `running` while it waits. A review of several tasks' work, such as
  a batch's, is one `review` per task, in task order; a super review reviews no particular task,
  so it's one `review` whose `task_id` is null. It's empty for any other session.
- `paused_until`, `paused_for` and `paused_runtime`: while the open session's task run waits to
  start again by itself, because a runtime's usage limit or its API not answering stopped it,
  when it starts again (timezone-aware), why: `usage_limit` or `api_unavailable`, and on which
  runtime, such as `claude`: the runtime of the role whose agent hit it. `paused_for` is an open
  string, so later versions may add reasons; a frontend shows one it doesn't know as a pause
  without a reason. While the run waits for the habitat, `paused_for` is `habitat`,
  `paused_until` and `paused_runtime` are null, and `paused_needs` lists what the habitat is to
  gain, empty otherwise; it's set as a coder's `needs_habitat` pauses the run and cleared as the
  habitat is proven anew or the waiting task is removed (see
  [Habitat needs](../habitats/needs.md)). `paused_runtime` was added to version 2; a frontend takes a pause without
  one as on `DEFAULT_RUNTIME`, Claude, the only runtime before it. All three are set as the run
  stops and cleared once it starts again, once its wait is cancelled (`CancelTurn`), dropped (a
  switch to another session, or the server closing), or replaced by a run the user starts
  (`RunTasks`); a wait that ends while storage is halted keeps them until the halt lifts. All
  three are null for any other session. Meanwhile the work lane waits, keeping its order, and the
  lanes whose tasks start by themselves start none whose role runs on the paused runtime,
  running their tasks on other runtimes.
- `role_spent` and `caused_spent`, in `SessionStateChanged` only, not the Catalog: what the
  open session spent, as its `Snapshot` has them, updated as its turns end; null for any other
  session, whose spend a frontend keeps as that session's `Snapshot` said.
- `merge_holds` and `waiting_to_merge`, in `SessionStateChanged` and `Snapshot`, not the
  Catalog: the holds on merges into the user's branch, in the order they started, each a
  `MergeHold`, and the ids of the open session's tasks whose verified work waits in the coder's
  tree for the holds to lift, in the order it lands. A named set's hold has the `set`, the
  `commit` it failed on and its `reason`, such as `Stress tests failed`, and `finding` null. A
  blocking finding's hold, which a merge pass filing a task as `blocking` starts, has the lens
  role that raised it as `set` (`bugs-reviewer`), the `commit` reviewed, `reason` `blocking
  finding`, and `finding`, the title of the task it was filed as; `finding` is additive, absent
  from an older backend, which holds merges only for sets. Holds are kept per repository, so
  they outlive a restart; the waiting tasks aren't a task status, so an older frontend reads the
  task list as before. Both are additive, empty for an older peer and for any session that isn't
  open; they change as a hold starts, a hold's failure or fix changes, a hold lifts or is
  released (`ReleaseHold`; see [Stopping work](stopping-work.md)), or work starts or stops
  waiting.

Whenever one of them changes for a session, every welcomed connection gets
`SessionStateChanged(session, active, state, viewers, activity, paused_until, paused_for,
paused_runtime, paused_needs, role_spent, caused_spent, merge_holds, waiting_to_merge)` with
the new values: a turn ending with usage, a task run, review or planner turn
starting or ending, a run moving on to its next task, its place in line for a coder changing,
joining the line or leaving it as it gets one, a run pausing or its pause ending, a connection
joining, closing or attaching to another session, which sends one for the session it left and
one for the session it views, and another session activated, which sends one for the session
left (inactive, idle, no viewers unless connections attached to it) and one for the session
activated. A connection joins once everything that follows its `Welcome` is sent, so the change
counting it comes after those. The event belongs to no session and isn't logged, and the Catalog
isn't re-sent for it.

---
type: concept
title: Tasks
description: The session's task list, the events that publish it, and the commands that add, edit, accept and remove tasks, with the fields a task carries.
covers:
  - src/orbit/protocol/models.py
  - src/orbit/protocol/boards.py
  - src/orbit/protocol/edits.py
  - src/orbit/protocol/skills.py
  - src/orbit/agent/application/tasks.py
---

# Tasks

The task list is the session's. A change to which tasks it holds, or their order, or to several of
them at once publishes what changed in a `TaskListChanged(changed, removed, order)`: `changed` the
tasks added or changed since the last one, as they are now, in run order, `removed` the ids of
those taken off, and `order` every task's id in run order. The list becomes `order`'s tasks, each
the one in `changed` with its id or else the one the list held (`apply_list_change` in
`orbit.protocol`, which the backend's batch hub, `orbit overview` and the web app follow). So a
task's finish on a board of 1,500 tasks publishes that task and 1,500 ids, rather than every task
whole. The board keeps what changed since it last published, apart from what changed since the
session last saved (`TaskBoard.take_list_change` and `take_changes`), so neither takes the
other's changes; a task published alone in a `TaskChanged` since comes again in the next
`TaskListChanged`, and the first after a session opens lists every task.

A change to one task alone, such as to its status, prompt, attempt or what a turn cost, publishes
just that task in a `TaskChanged`, which takes the place of the task with its id, the rest of the
list staying as it is (`replace_task` in `orbit.protocol`, which both sides follow). Either comes
before the command's `CommandAccepted`. Both are logged, so a frontend catching up on what it
missed applies them in order to the list it had; the Snapshot carries the whole list. Version 7
of the protocol replaced `TasksChanged`, which carried the whole list after every such change; it's
deprecated, and a frontend reading a log that holds one replaces its list with it. A command
naming a task there's none of is refused with `unknown`: `No task with id 't9'.`

A frontend may ask for brief tasks with `brief_tasks` in its `Hello`, as the web app does: each task
that ended for good (`completed`, `unverified` or `gave_up`) then comes with its title for a
prompt and `brief` true, wherever a `Snapshot`, `TaskListChanged`, `TasksChanged` or `TaskChanged`
lists it
(`shorten_tasks` in `orbit.agent.domain.task_briefs`). A task that may still run always comes
whole, and so do the tasks a Snapshot's transcript starts, whose prompts its conversation shows.
A frontend that doesn't ask, such as one older than this, gets every prompt whole. The store and
the log always keep them whole. A session of 1,369 tasks opens with 1.1 MB of them rather than
12.9 MB.

`ShowTask(session, task)` asks for one task whole, answered to that connection alone with
`TaskShown(session, task)`, for the open session or a saved one. It's refused with `unknown` for a
session or a task there's none of, a session deleted since orbit started included, and accepted
with no `TaskShown` while the saved sessions can't be listed, the failure reported once as an
`internal` error. An `EditTask` replaces the whole prompt, so a frontend loads a
brief task before editing it.

A task's title is its prompt's first line that isn't blank, stripped, and empty for a blank
prompt: `extract_title` in `orbit.protocol`, which every place that names a task follows,
commit subjects, the task-list tools, duplicate checks and notes alike, so a
prompt such as `"\n  Fix the parser\nbody"` is titled `Fix the parser` everywhere.

- `AddTask(task)` appends `task`, a `TaskSpec` with its `prompt`, `settings`, `role` and
  `skills`, to the list as a pending task, with the next id. A `task` that leaves `settings` out
  takes its role's settings (its model, effort, workspace level and web access), as a trigger's
  tasks do; one that gives them, even the defaults, keeps them as given, and a task of a role
  the session has none of keeps the defaults. The role's settings are what the model check
  below sees. It's refused with `not_configured`
  for a disabled role: `coder is disabled in this project's configuration.`, with `invalid`
  for a model its role's runtime doesn't take, naming the runtime's aliases: `coder's model
  "sonet" doesn't resolve: the runtime claude takes the aliases fable, opus, sonnet, haiku or a
  full id starting with "claude-".`, and with `unknown` for a skill that isn't one, naming the
  first such and listing the skills in name order: `Task skills names pyton, which isn't a skill;
  the skills are application, code-style, cpp, python.` It's refused with
  `not_configured` for a task of any role but the planner and the habitat builder while the
  repository's habitat was never proven: `This repository has no proven habitat yet; build one
  first.` (see [Habitats on the wire](habitats.md#work-before-a-proven-habitat)).
- `EditTask(task_id, task)` replaces task `task_id`'s `TaskSpec` with `task` and makes it pending
  again, its attempts and the reason it last ended cleared; an edited task in a review batch has
  to finish again before the batch does. It's refused with `not_configured` for a disabled role,
  with `invalid` for a model its role's runtime doesn't take and with `unknown` for a skill that
  isn't one, as `AddTask` is, and, as `AddTask` is, with `not_configured` for a task of any
  role but the planner and the habitat builder while the repository's habitat was never proven,
  leaving the task as it was, and with `busy` while the task runs or is verified (`Task 't3'
  can't be edited while it runs.`), and with `invalid` for a review orbit queued itself, a task
  whose `queued_as` is `review`, whatever its role and its batch: `Reviews can't be
  edited; remove it instead.`
- A `TaskSpec`'s `skills` are the skills its agent gets beyond its role's, by name, such as
  `["python", "application"]`: the agent is given its role's skills, then these, then the
  project's mapped skills, each once, where first named (`given_skills` in `orbit.protocol`
  combines them). It was added to version 2; a task without it names none.
- A `TaskState`'s `proposed_by` names the conversational role that proposed a draft, such as
  `planner` or `architect`, and is `null` for every other task, a draft orbit added itself
  included. It was added to version 2; a task without it reads as `null`.
- A `TaskState`'s `edited` says that role edited the draft since proposing it; accepting or
  editing the task clears it. It was added to version 2; a task without it reads as `false`.
- A `TaskState`'s `queued_as` says what orbit queued the task as: `review` for a review it booked
  into its review lane, reviewing work it picked (the commits that landed, or the codebase at
  one) and suggesting into a batch of its own, whatever the task's role, as each task a `commits`
  trigger queues is; `task` for every other, a review the user or the planner added, or a
  `reviewer`'s task from a trigger that books no review, included. A frontend follows the same
  rule as `EditTask`'s refusal: a `review` can't be edited. It was added to version 2; a task
  without it reads as `task`.
- A `TaskState`'s `merge` is what came of merging the task's work into the base the last time it
  was merged, the `result` of its latest `TaskMerged` (`merged`, `rebased`, `conflict`, `blocked`
  or `detached`), so it's known after that event has left the transcript; `null` before its work
  was ever merged, or for a task whose role doesn't work in the coder's tree. Orbit publishes the
  task with it right after each `TaskMerged`. It was added to version 3; a task without it reads
  as `null`.
- A `TaskState`'s `reviewed` holds the ids of the tasks a review task reviews, those that landed
  the commits it reviews, in task order, set as orbit books it: one id for a single commit's
  review, the batch's landed tasks for a batch's; empty for every other task, a trigger's task
  orbit didn't book included, and for super, knowledge and set reviews, while a merge pass carries
  its review's. Its
  `findings` are those a lens review task reported, each a `FindingState`: its `id`, `title`,
  `lens` (the role that reported it), whether it's `blocking`, its `outcome`, the `task` filed
  for it, for a dismissed one, the `reason`, and its `kind`, the kind of mistake behind it (see
  [Findings](../reviews/findings.md)), left out for a finding reported before kinds were kept, so
  a version-7 app sees it as before. A `kind` is an open set whose known values are
  `FINDING_KINDS` in `orbit.protocol`. Its `proof` is the state of the proof of it (see
  [Findings](../reviews/findings.md#proof)), left out when proving didn't run for it, as for every
  finding of a review that queued no prover, so a version-7 app sees it as before; it's an open set whose known values are
  `PROOF_STATES` in `orbit.protocol`: `not_applicable`, `pending`, `proven` and `unproven`, and a
  newer peer may send others. A `proven` finding's `proof_kind` says what proved it, an open set
  whose known values are `TEST_PROOF` and `RULE_PROOF` in `orbit.protocol`, `test` and `rule`,
  and an `unproven` one's `proof_reason` why, its proof's note cut to 200 characters; each is
  left out when `null`, as for any other finding and one saved before they were kept (added to
  version 7). The rest of what a prover found is asked for with `ShowFinding` (below,
  [Showing a finding](#showing-a-finding)). An `outcome` is an open set whose known values
  are constants in `orbit.protocol`: `undecided` (none yet), `filed` as a task, `merged` into
  another finding's task, `dismissed`, `unanswered` (left undecided by a merge pass that ended),
  `fixed` by its task landing, `given_up` by its task, and `verified` or `reopened` by the
  verdict of the lens that raised it, once its fix is reviewed (`VERIFIED_OUTCOME`,
  `REOPENED_OUTCOME`); a newer peer may send others, which
  decode as they are. Its `commit` is the commit the task landed as, set with each `TaskMerged`
  that carries one (`merged` or `rebased`), so a task that lands again, through a fix or a retry,
  names its latest, and a task that never lands has `null`; its `landed_fix` is the id of the
  fix whose landed work completed it, an unverified task a fix landing completed, or a completed
  one up that fix's chain with no landed work of its own, and stays when that fix is removed, a
  task completed otherwise having `null` (added to version 7; a task without it reads as
  `null`); and `started_at`, `ended_at`,
  `verify_started_at` and `verify_ended_at` say when the task and its verification started and
  ended, in UTC, a review's times being its review tasks' own: `started_at` as it starts running,
  `verify_started_at` as it starts verifying, `verify_ended_at` as it leaves verifying and
  `ended_at` as it ends, however it ends, a task a crash cancelled ending when its session was
  last active; running afresh clears all but `started_at`, and
  pending after an ending clears `ended_at` (see
  [When a task ran](../tasks/runs.md#when-a-task-ran)). They were
  added to version 4; a task without them reads as `[]`, `[]`, `null` and four `null`s, as does
  a task from before orbit kept them: nothing fills them in afterwards. Orbit sets `reviewed`,
  `findings` and `commit` through the board, so the task's `TaskChanged` and the next `Snapshot`
  carry them, and they're saved with the task: a lens review task's `findings` as each is
  reported and whenever one's outcome changes, kept once its review has forgotten them (see
  [Findings](../reviews/findings.md#on-the-review-task-that-reported-them)).
- A `TaskState`'s `scenarios` holds the ids of the hidden scenarios the task works on, set as
  orbit queues it: the lines a scenario writer's task lists, with each scenario it proposes added
  as it's stored, or the one scenario a repair, an arbiter or a scenario's fix task works on; a
  writer started from a proof holds none until it proposes one (see
  [Hidden scenarios](../verification/scenarios.md#the-scenario-writer)). Its `proves`, on a
  prover's task, is a `ProvedFinding`: the lens review `task` that reported the finding and the
  `finding`'s id among that task's `findings` (see [Provers](../reviews/provers.md)). A frontend
  reads which scenarios or finding a task works on from these, never from its title. `scenarios`
  is left out while empty and `proves` while `null`, both empty for every other task and for a
  task saved before they were kept (added to version 7; a task without them reads as `[]` and
  `null`). Each change to them reaches frontends as the task's `TaskChanged`.
- `AcceptTask(task_id)` makes the draft task `task_id`, one the planner proposed, a pending
  task, to be run. It's refused with `not_configured` for a draft in a disabled role, as `AddTask`
  and `EditTask` are, or, as `AddTask` is, before a proven habitat, leaving it a draft, and with
  `invalid` for a task that isn't a draft: `Task
  't3' isn't a draft.`
- `RemoveTask(task_id)` takes task `task_id` off the list, and out of its review batch, if any;
  the tasks fixing it fix what it fixed instead, or become tasks of their own, each adding
  `task_id` to its `fixes_removed`, the ids of the removed tasks its chain of fixes ran through
  below its next task up, nearest first, followed by the removed task's own (left out while
  empty; added to version 7, a task without it reading as `[]`). It's refused with
  `busy` while the task runs: `Task 't3' can't be removed while it runs.`

Each task's settings are a `Settings` (see [Settings](settings.md)), and stopping the work they
start is told in [Stopping work](stopping-work.md).

## Showing a finding

`ShowFinding(task_id, finding)` asks for finding `finding` of the lens review task `task_id` of
the session the connection views, and is answered to that connection alone with
`FindingShown(task_id, finding, body, note, proof, hidden_variant)`: the finding's `body`, its
proof's `note`, `null` before proving decided it, and the newest `proof` of it, `null` when it has
none, a `FindingProofState(kind, files, command, output, state, path)`: its kind, its files by
their paths from the project's top level with their text, the command that runs it, the output it
failed with, its state (`confirmed`, `landed` or `retired`) and its `path`, its place in the spec
folder. `hidden_variant` says whether that proof has a hidden variant, whose files are never read
for it nor sent. They're read from the store, so a finding is shown after its review has forgotten
it, and in a read-only view of a saved session that session's, since `ShowFinding` is one of the
commands a view lets through (see [Read-only views](read-only-views.md)). `FindingShown` is one of
`CONNECTION_EVENTS`, so it reaches the asking connection alone and is never logged; the command's
span holds only `orbit.task.id`. It's refused coded `invalid`, sending nothing, for a finding the
store keeps nothing of (`No finding <id> of task <task_id>.`), and coded `internal` when the store
can't read it (`Orbit couldn't read finding <id> of task <task_id>: <why>`). See
[Finding proofs](../reviews/proofs.md#whats-kept-of-a-finding-and-shown) for what's kept. The web
app doesn't send it yet.

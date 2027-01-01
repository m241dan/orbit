---
type: concept
title: Hidden scenarios
description: What orbit stores of each hidden scenario, its last verdict and why Orbit stopped on it among them, the history of steps each transition records, its two-field state of approval and status, the transitions between states, how its states reach frontends, the scenario writer queued beside each phase, for a line approved after its needs were queued, from a confirmed test proof and to repair a scenario that couldn't run, the tools agents propose, save, list and read them with, the planner's scenario lines, what the coder is told and what a landed interface change sets off, how orbit's own scenarios set runs them, gives each step a fresh seed, confirms a failure with a second run at the same seed and records their results, the arbiter that judges a confirmed failure and the behaviour-worded fix, dispute or question for the owner it leads to, with their caps, the owner retiring a scenario and what that settles, and how its files and last output stay in the store.
covers:
  - src/orbit/agent/domain/scenarios.py
  - src/orbit/agent/domain/scenario_history.py
  - src/orbit/agent/application/scenarios.py
  - src/orbit/agent/external/sqlite_scenarios.py
  - src/orbit/agent/domain/scenario_tools.py
  - src/orbit/agent/application/scenario_tools.py
  - src/orbit/agent/domain/scenario_writing.py
  - src/orbit/agent/application/scenario_writing.py
  - src/orbit/agent/domain/scenario_runs.py
  - src/orbit/agent/application/scenario_runs.py
  - src/orbit/agent/domain/scenario_judging.py
  - src/orbit/agent/application/scenario_judging.py
  - src/orbit/agent/external/instructions/arbiter.md
  - src/orbit/agent/external/instructions/scenario-writer.md
  - src/orbit/agent/external/instructions/planner.md
---

# Hidden scenarios

A hidden scenario is a behaviour test a coder must pass without seeing it: the coder sees only
its one-line title and its Given/When/Then sentence. So far orbit stores scenarios, decides
their states, sends them to frontends, queues the scenario writer beside each phase, has the
planner propose their lines, tells coders they exist, offers agents the tools to propose and
write them, and runs the ready ones as its own `scenarios` set, each step with a fresh seed for
its example values, confirming each first failure with a second run at the same seed before
recording it, sending a scenario whose run couldn't start back to
its writer, and having the arbiter judge each confirmed failure of an approved scenario, which
files a fix worded by behaviour, sends the scenario back to its writer, or asks the owner when
the requirement is unclear, and lets the owner retire a scenario. The
[hidden scenarios plan](../plans/00112-feature-hidden-scenarios.md) records the rest of the
design.

## What's stored

Each workspace keeps its scenarios in the `scenarios` table of the
[SQLite store](../storage/sqlite-store.md), numbered per workspace from the `scenario_counters`
high-water mark, so an id is never given twice, even after its session is deleted. A scenario's
state (`Scenario`, in `orbit.agent.domain.scenarios`) holds:

- the session it belongs to, its `title`, its `sentence` and the `interface` it drives;
- `needs`, the ids of the tasks it needs before it can pass;
- its `author`, the planner (`planner`) or the scenario writer (`scenario-writer`), and when it
  was written (`at`);
- its state, as `approval` and `status`;
- `fix_attempts` and `write_attempts`, how many fixes and writes it has taken;
- `writing`, `unwritten` or `written`: whether its files and command are saved;
- `question`, the arbiter's question waiting for the owner's answer, none when none waits;
- `listing`: `listed` when a scenario writer's task has ever listed it, kept when that task is
  removed, and otherwise what was decided as it was approved: `late` when it was found late and
  waits for a writer's task of its own, `on_time` when it's left to its phase's writer, or
  `unlisted` while undecided (see [The scenario writer](#the-scenario-writer));
- `unrecorded`, an `UnrecordedRuns(count, since, reason)`: how many of its runs in a row gave no
  result, the time the first of them was heard, and why the last gave none (`unconfirmed`,
  `changed`, `unsaved`, `killed`, `unprepared`, `unstarted` or `unsent`, the `UnrecordedRunReason` codes,
  never a test's files, command, seed or output); none since its last result, rewrite or edit
  (see [Running them](#running-them)). It's kept in three nullable columns,
  `unrecorded_count`, `unrecorded_since` (ISO text in UTC, as `at`) and `unrecorded_reason`,
  which rows written before they were kept read as none;
- `without`, one line on what goes wrong if its behaviour doesn't hold, and `adds`, one line
  naming the rule it adds to the owner's design, none when it adds none, both as its proposer
  gave them (see [The scenario tools](#the-scenario-tools)). They're kept in two nullable
  columns of the same names, which rows written before they were kept read as none, so a
  scenario proposed before then goes out with neither;
- `verdict`, a `ScenarioVerdict(kind, words)`: the arbiter's latest verdict acted on, `code`,
  `scenario` or `unclear` (`ArbiterVerdict`), in its words, which already passed the check that
  they don't repeat the test's files or output (see [The arbiter](#the-arbiter)); and `stopped`,
  why Orbit stopped working on it, in a short sentence for people, set only where a cap's or
  missing role's notice is published. Both clear once it passes (`record_scenario_run`) or is
  edited (`edit_scenario`), and `stopped` also as an arbiter, a fix or a repair is queued for
  it. They're kept in three nullable columns, `verdict_kind`, `verdict_words` and `stopped`,
  which rows written before they were kept read as none;
- `approved_by`, who approved it, `owner` or `standing` (see
  [Approval and status](#approval-and-status)), none while it's a draft. It's kept in a nullable
  column of the same name, which rows written before it was kept read as none, so a scenario
  approved before then goes out approved by no one named.

Its files, each by path with its text, and the `command` that runs them are kept apart, as
`ScenarioFiles`, in the same row, with its `last_output`: the trimmed output (`trim_output`) of
its last failed or unstarted step, and its `last_seed`, the seed that step was given (see
[Seeds](#seeds)), both saved together as a `LastRun` and cleared when it passes. The seed is
kept as decimal text, as SQLite's integers stop short of 64 unsigned bits; rows written before
it was kept read none. A `LoadedScenario` is a scenario's state with them and its last output
and seed, its `repr` leaving out the output.

Since states and attempts are in the store, they survive a restart. The store's
`add_scenario`, `update_scenario`, `update_scenarios`, `save_scenario_files`, `save_scenario_outputs`, `load_scenario`,
`read_scenario_commands` and `list_scenarios` (oldest first), with `add_scenario_steps` and
`list_scenario_steps` for their [history](#history), are the only way in or out. The last output is written only by
id, a run's outputs with their seeds in one call with `save_scenario_outputs`, which updates only
the rows whose output or seed changes, and read only by id, with `load_scenario`;
`update_scenario` and `save_scenario_files` leave both as they were, and listing states or reading commands never reads it. `writing` is a state column like `approval` and
`status`: the store keeps the value Domain decided (`save_scenario_files` sets it to `written`)
and reads it back as written, never working it out from the files. `list_scenarios` selects only
the state's columns, so listing never reads or decodes a file; only `load_scenario` reads them,
by id, as a `LoadedScenario`. `update_scenarios` sets several scenarios' states in one
transaction, writing only the rows whose state changes and returning the ids of those the
workspace had, so one of another session or none is refused while the rest are saved.
`update_scenario` writes only the state's columns, so a status-only
transition never rewrites the files; `save_scenario_files` writes the state with the files and
command, in one write. Both keep the `question` the state holds, as its own column, nullable;
rows written before it was kept read none. Rows written before `writing` was kept were given it once, by the schema
migration that added the column: `written` when their `files` and `command` were both saved,
else `unwritten`, so they read as before. Deleting a
session deletes its scenarios with their histories, and purging a workspace deletes its rows from
all three tables. A row
that can't be decoded fails to read, naming the scenario (`S<id>`, from `orbit.protocol.scenarios`' `name_scenario`) and the
fields that failed, with none of the row's values; files or a command that can't be decoded fail
only `load_scenario`.

## History

Each scenario keeps a history of what happened to it, in the `scenario_history` table, a row per
step keyed by workspace, session and scenario. A step (`ScenarioStep`, in
`orbit.agent.domain.scenario_history`) holds when it was taken (`at`), its kind, the task behind
it if any (`task_id`), its words, a `count` and, for a run, its `result`. The kinds and results
are open sets whose values are constants in `orbit.protocol.scenarios` (`PROPOSED_STEP`,
`PASSED_RESULT` and the rest). Each is taken where its change happens:

| Kind | Taken when | Words | Task |
|---|---|---|---|
| `proposed` | `Scenarios.add` stores it, at the scenario's `at` | its author | |
| `approved` | `ApproveScenarios` approves it (`take_approved_step`) | `owner` or `standing` | |
| `written` | `save_scenario` saves its files | | the writer's task |
| `ran` | a run records `passed` or `failed`, or gives no result (`unrecorded`) | the `UnrecordedRunReason` code, for `unrecorded` | |
| `judged` | the arbiter's verdict is acted on | `<kind>: <the arbiter's words>` | |
| `asked` | an `unclear` verdict asks the owner, after its `judged` step | the question | |
| `answered` | `AnswerScenario` answers it (`take_answered_step`) | the owner's answer | |
| `fix_queued` | a fix task is queued for it | | the fix task |
| `rewrite_queued` | a writer's task is queued to repair it | | the writer's task |
| `stopped` | Orbit newly stops working on it (`take_stopped_step`) | the `stopped` reason | |
| `retired` | `RetireScenarios` retires it (`take_retired_step`) | | |
| `edited` | `take_edited_step` edits it | | |

A transition takes its steps by returning a `ChangedScenario`, a `StoredScenario` carrying the
steps (`take_step`, or `take_step_if_changed` for a step that counts only when the state
changes), and `Scenarios` saves them in the same store call, and so the same transaction, as the
state it changes: `add_scenario`, `update_scenario`, `update_scenarios` and
`save_scenario_files` take the steps a `ChangedScenario` carries, so a failed save writes neither
the change nor its steps. A change that takes steps but leaves the state as it was, as a second
pass in a row does, saves its steps alone and publishes nothing. A run's results, 300 scenarios'
at most, go in the one `update_scenarios` call the run already makes. Queueing a fix or a repair
changes no scenario, so `record_queued` adds its step with `add_scenario_steps` once the task is
on the board; a step that can't be saved is noted on the span current
(`orbit.scenario.unsaved`) and the task stays queued. `Scenarios` holds and hands out states
alone, never the steps.

A run repeating the last step's result, and for `unrecorded` its reason, updates that step's
time and adds one to its `count` rather than adding a step (`is_repeated_run`, `fold_step`); a
failure between passes starts a new step. After each write, the store keeps only the newest 100
steps of each scenario it wrote (`MAX_SCENARIO_STEPS`), in one statement per scenario. Words are
cut to 2,000 characters (`MAX_STEP_WORDS`). A step whose task was later removed keeps its
`task_id`. History never holds a test's files, command, seed or output: the arbiter's words have
already passed the check that they don't repeat them. `list_scenario_steps(session_id,
scenario_id)` reads a scenario's history, oldest first, and `ShowScenario` sends it to the
frontend that asks, newest first, built by `show_scenario` (see
[Showing a scenario](../protocol/scenarios.md#showing-a-scenario)). Stores from before it
upgrade with every scenario kept and no history, which starts at each scenario's next change.

## Approval and status

A scenario's state is two fields rather than one of seven: its approval, `draft` or `approved`,
and its status, `waiting`, `failing`, `passing`, `disputed` or `retired`. Nothing waits for
approval: an unapproved scenario still runs and shows its result, so a draft scenario can be
failing, which one field couldn't say. A new scenario is a waiting draft. The values are the
protocol's constants (`DRAFT_SCENARIO`, `RETIRED_SCENARIO` and the rest), and whether a scenario
is retired is one predicate, `is_retired`, that every transition and reader asks.

The owner approves each scenario's one-line title before it counts, with the `ApproveScenarios`
command, which approves several at once, so the planner's lines are approved in one action (see
[Scenarios on the wire](../protocol/scenarios.md#approving-titles)), or from the driving-orbit
skill, whose `drive show` and `drive watch` list each draft's title as waiting for the owner and
whose `drive decide WS scenario <id> allow` approves it (see
[Driving orbit from an assistant](../serving/driving-skill.md)). Each approval keeps who gave
it, as `approved_by`: `standing` when the command's `standing` flag says the owner's standing
permission approved it, as the driver's `--standing` sets it, and `owner` otherwise. Orbit sees
the same command either way, so the assistant marks those itself; approvals from before this
was kept can't be told apart and read none. Approving one already approved leaves it as it is,
its `approved_by` too; a retired one, or an id the session hasn't, refuses the whole command.
An edit that makes it a draft again clears `approved_by`.
Approving a draft whose status is `failing` queues the arbiter for it then (see
[The arbiter](#the-arbiter)), as `WorkCommands` hands each scenario it approves to the host's
`ScenarioJudging.queue_arbiter`; one approved while waiting or passing queues none.

### Retiring

The owner retires a scenario that can never get a result with the `RetireScenarios` command,
several at once (see [Scenarios on the wire](../protocol/scenarios.md#retiring-scenarios)), or
from the driving-orbit skill's `drive retire WS <id>`. Only the owner does: no agent tool
retires one, the planner's included, and nothing in orbit retires a scenario by itself. An id
the session hasn't, or one already retired, refuses the whole command (`check_retirement`).
`WorkCommands` changes each with `retire_scenario` through `Scenarios.change`, which saves and
publishes it, then hands its id to the host's `ScenarioJudging.hear_retired`. Retiring settles
what waits on the scenario, through the paths that treat a retired scenario so:

- its question is cleared, by `retire_scenario`, and its held verdict and notices forgotten, as
  `hear_changed` finds its failure over (`is_failure_over`);
- a pending confirmation, and any run's result, are dropped: `decide_run` ignores a scenario no
  step may run (`can_run_scenario`), and a run firing later leaves it out;
- the arbiters' and fixes' tasks still pending for it are cancelled, in one change of the list,
  found by their `scenarios` as `is_judging` and `is_fixing` find them (a task saved before
  `scenarios` was kept by its title), with the reason `Cancelled: S<id> was retired`
  (`list_retired_work`, `word_retired_work`), and
  never run again, as no lane picks one (`is_retired_work`); `hear_retired` returns them, and
  `WorkCommands` ends each as it ends a removed task, once every scenario in the command is
  retired and its pending tasks cancelled, or once a save fails partway, for those retired before
  it: the review lane hears it ended, and a habitat wait or an appeal's wait it held is dropped,
  lifting the work lane's pause and starting the run again, so a restarted run never picks a task
  the same command is about to cancel; one already running carries on, but an arbiter's verdict
  is then refused and a landed fix leaves the scenario retired;
- a writer's save or edit for it is refused, as every transition but `retire_scenario`,
  `record_scenario_run` and `wait_scenario` refuses a retired scenario;
- the goal at auto depth no longer waits for it (`find_goal_scenarios`), deciding afresh as the
  change is saved (`note_scenarios`).

A retired scenario stops counting towards the 300 a session keeps.

## Transitions

Each transition is a Domain function of a `StoredScenario`, returning the next one, or a
`ScenarioRefused` with its reason:

| Function | Does | Refused |
|---|---|---|
| `approve_as` | given who approves it (`name_approver` of the command's `standing`): draft → approved, `approved_by` set | already approved (`Scenario S<id> is already approved.`), retired (`Scenario S<id> is retired.`) |
| `approve_scenario` | as `approve_as`, approved by the owner | as `approve_as` |
| `approve_draft` | as `approve_as`; an approved scenario stays as it was, its `approved_by` too | retired |
| `save_scenario_files` | given the `ScenarioFiles` to save: writing → written, status → waiting, one more write attempt, the question and the runs without a result cleared | retired; no files (`Give the scenario at least one file.`); no command or an empty program (`Give the command that runs the scenario.`) |
| `record_scenario_run` | a pass → passing, a failure → failing, from waiting, failing or passing, whatever the approval, the runs without a result cleared, and on a pass the verdict and `stopped` too; a disputed or retired scenario stays as it was, its question kept | never |
| `count_unrecorded_run` | given why a run heard at a time gave no result: one more run without a result, keeping the time of the streak's first and taking the new reason; a retired scenario stays as it was | never |
| `dispute_scenario` | status → disputed | retired |
| `ask_owner` | given the arbiter's question: status → disputed, the question set | retired |
| `answer_owner` | status → failing, the question and `stopped` cleared, since the answer queues an arbiter; the kept verdict stays | retired; no question waiting (`Scenario S<id> has no question waiting.`, from `read_question`) |
| `retire_scenario` | status → retired, from any state, the question cleared | never |
| `edit_scenario` | new title and sentence, approval → draft, status → waiting, the question, the runs without a result, the verdict, `stopped` and `approved_by` cleared | retired |
| `wait_scenario` | status → waiting; a retired scenario stays retired | never |
| `count_scenario_fix` | one more fix attempt | never |
| `keep_verdict` | given a `ScenarioVerdict`: the verdict replaced | never |
| `mark_stopped` | given a `ScenarioStop`, why Orbit stopped and its scope, or none: `stopped` set or cleared; a retired scenario stays as it was, and so, for a reason, does one out of the stop's scope: `failing`, judging's caps' and missing roles', applies while it's approved and failing (`is_approved_failing`), `live`, the repairs' cap's, while it isn't retired | never |

## How they reach frontends

`Scenarios` (`orbit.agent.application.scenarios`), which each workspace's host builds with its
store, owns the state of the open session's scenarios as one tuple, replaced whole, never their
files or command, which it reads from the store by id only when they're wanted (`load`), or
the commands alone, without the files, of several scenarios in one read (`read_commands`). It reads them as the
session opens, at start and on every switch, so a restart shows them with their states, and
reads them again when this orbit takes ownership from another, so it shows the states and
scenarios the owner left rather than those it read while read-only. A switch's snapshot carries
what it read (`open`); at start and on taking ownership, frontends may hold a snapshot from
before the read, so each scenario read is also published (`reopen`); another session's are read
from the store for its read-only view (`read`), states alone. `add` saves a scenario, then
publishes it; a session keeps at most 300 scenarios that aren't retired
(`MAX_LIVE_SCENARIOS`, in `orbit.agent.domain.scenario_tools`), so `add` refuses one more, with
`refuse_live_scenario`'s `A session keeps at most 300 scenarios that aren't retired; retire one
before proposing another.`, saving nothing. `change` applies a transition to the scenario as held,
returns a refusal without saving, and otherwise saves its state with `update_scenario`, holds it,
then publishes it and tells its `changed` hook, which ignores it until set and which the host
sets to its own `_hear_scenario_changed`, which calls `ScenarioJudging.hear_changed` and then
`Autopilot.note_scenarios`, so the goal is decided afresh at each change, one change at a time.
`change_many` applies several transitions at once, to the scenarios as held, saves those changed
in one `update_scenarios` call, holds and publishes each saved one, and tells it to its
`changed_together` hook, which the host sets to `ScenarioJudging.hear_changed` alone; one the
store no longer has is refused, and a failed save raises, holding none of them. The scenarios are
held in the order they were added and keyed by id beside it, both replaced whole on each change,
so `find` is a lookup. `save_files` does the same as `change` with `save_scenario_files`,
saving the files and command with the state. `save_outputs` saves the last outputs and seeds of
the held scenarios it's given, or clears them, in one store call, none when it holds none of them,
and publishes nothing. Each goes out as a `ScenarioChanged`, built by `describe_scenario` with
the fixes a scenario may take, which `Scenarios` reads through its `fix_limit` hook as it
publishes, `MAX_FALLBACK_FIXES` until set, and which the host sets to read its verification's
`fallback_fixes` setting, the same value judging caps fixes at; every snapshot
lists them (see [Scenarios on the wire](../protocol/scenarios.md)). An unknown id is refused with
`No scenario S<id>.`, and scenarios that can't be read open as none, with an error.

Each goes out with `blocked_by`, the first of its needs that ended without landing, which
`find_blocking_need` (in `orbit.agent.domain.scenario_runs`, beside `find_ready_scenarios`)
works out from the board, never stored: a need still on the board whose status is final
(`FINAL_STATUSES`) and that has no landed work by `has_landed_work`, the rule
`list_landed_tasks` and so `find_ready_scenarios` judge landed by; a need removed from the board
is set aside, as `find_ready_scenarios` sets it aside. `Scenarios` looks tasks up with its
`find_task` hook, which finds none until set and which the host sets to its board's `find`, and
keeps the `blocked_by` it last published of each scenario, worked out afresh as a session
opens. The host publishes its board's task changes through `_publish_tasks`, which hands each
`TaskChanged` or `TaskListChanged` to `Scenarios.hear_tasks` once it's published: that finds the
scenarios naming a changed or removed task in `needs`, by a map from need to scenarios rebuilt as
the scenarios held change, and publishes again, logged as every `ScenarioChanged` is, only those
whose `blocked_by` changed, saving nothing, so its work stays in proportion to the tasks that
changed (`benchmarks/test_scenario_blocks.py` measures it over 300 scenarios needing 4 tasks
each). Another session's scenarios, read for its read-only view, go out blocked by none.

## The scenario writer

The built-in `scenario-writer` role writes them (see [Roles](../configuration/roles.md)). At the
auto depth, when an accept opens a phase, arming a goal that had nothing armed with the
planner's accepted drafts (`is_opening_phase`, `orbit.agent.domain.autopilot`), orbit also
queues one `scenario-writer` task for the phase, at the end of the task list, with origin
`scenarios` (`SCENARIO_ORIGIN`). An accept that joins a phase already open, such as a turn
answering a steering message mid-phase, queues no second writer, and nor does an accept while
auto is held until a message, since it arms nothing. `ScenarioWriting.queue_phase`
(`orbit.agent.application.scenario_writing`), which each workspace's host gives its autopilot as
`phase_queued`, queues it, and kicks the writer's lane; it queues nothing when the role is
missing or disabled, nor when no draft was accepted. Off the auto depth, drafts you accept
yourself queue no writer, and nor do they make a line already approved late. While an accept
opens a phase, from before its first `AcceptTask` until the phase's writer's task is on the
board, the autopilot holds the drafts it's accepting as the phase opening
(`ScenarioWriting.open_phase`, `phase_opening` among its parts, `ScenarioWriting.opening`),
and lets them go once the accept is done, refused or not; `queue_phase` lets them go as it
adds the writer's task, with no wait between, so a line approved meanwhile is listed by that
phase's writer alone.

A line approved after the tasks it needs were queued names no phase still to come, so no
phase's writer lists it. Whether a line is late is decided once, as it's approved
(`approve_line` and `decide_listing`, `orbit.agent.domain.scenario_writing`, the transition
`WorkCommands` approves with, given the board's tasks and the phase opening): it's late when
it's live, `unwritten` with no writes tried, not marked `listed`, every need is a task on the
board that's no longer a draft and none is the phase opening's, and no writer's task on the
board, in any status, lists it (`is_listing_line`: the task was queued with the line, its
prompt listing it as `- S<id>:` and its `scenarios` holding it, or, for a task saved before
they were kept, its prompt alone; a scenario the task proposed is among its `scenarios` but not
in its prompt, so a writer that proposed a line and ended without saving it doesn't list it,
and the line is late once approved; a repair lists none). A late line is marked
`late` in its `listing`, in the same save as its approval; any other approval marks it
`on_time`, left to its phase's writer, and a line marked `listed` stays so. Later events never
decide it again: a need the owner accepts after the line was approved, an unrelated approval or
proposal, a reread or a restart leave a line that wasn't late unwritten by any late writer.
A line approved before stores kept the decision is still `unlisted`; when the host opens or
rereads a session's scenarios, it decides each approved line still `unlisted` once, by the same
rule against the board and the phase opening then (`Scenarios.decide_listings`, with
`decide_undecided_lines`), saved in the store and published to no frontend, before it queues
the late lines. A decision the store fails to save is noted on the span, queues nothing, and is
made again at the next open or reread; a read-only or closing host decides none.
`ScenarioWriting.queue_late_lines` queues one `scenario-writer` task for the late lines, with
origin `scenarios`, titled `Write hidden scenarios S<id>, …`, its prompt worded by
`word_writer_prompt` with those lines and their needs' tasks, and its `scenarios` holding those
lines' ids. `scenario-writer.md` tells the
writer that such a task means writing and saving exactly the lines it lists, and no other line
`list_scenarios` shows, its tasks being those lines' needs. It lists the lines
`find_late_lines` finds: marked `late`, still approved, live and `unwritten` with no writes
tried, and listed by no writer's task on the board.
The workspace host asks for it when a line is approved, when one is proposed, and when it opens
or rereads a session's scenarios, so a line marked late before a restart, or while the host
was read-only, closing or without a writer, is picked up; a read-only or closing host queues
none, and taking the repository over rereads the scenarios. It queues nothing with the role
missing or disabled, and a second call finds the first task listing the line and queues none.

After queuing a phase's writer or the late lines' writer, the host marks every line a writer's
task on the board lists as `listed` (`Scenarios.mark_listed`, with `find_unmarked_lines`),
saved in the store and published to no frontend, since nothing they see changes. The mark
outlives the task: removing a writer's task, pending or finished without saving its lines, never
queues those lines again, after a restart too; retiring the line is the owner's way to drop it.
A mark the store fails to save is noted on the span current, as
`word_lines_unmarked` words it, and the next call marks the lines while their task is still on
the board.

Each scenario's task is linked to it by `TaskState.scenarios`, the ids of the scenarios the task
works on, set as it's queued (see [Tasks](../protocol/tasks.md)): a phase's writer holds the
lines its prompt lists, the late lines' writer those lines, a repair, an arbiter and a fix their
one scenario, and a writer started from a proof none at first. Each scenario a writer's task then
proposes, once `propose_scenario` stores it, is added to that task's `scenarios`
(`TaskBoard.link_scenario`) and the task's `TaskChanged` published; a planner's proposal changes
no task. The rules below find a scenario's tasks by that field (`is_on_scenario`, in
`orbit.agent.domain.scenario_writing`: the first of its `scenarios`, the one a repair, an
arbiter or a fix was queued for, before any a repair proposed), with the role or origin they
checked before; only a task
whose `scenarios` is empty, one saved before they were kept, is still known by its title or the
lines its prompt lists, so a session saved before keeps working. A fix of a scenario's fix task
takes its origin but no `scenarios`, so it's still known by its title, as before.

The writer's prompt, worded by `word_writer_prompt` (`orbit.agent.domain.scenario_writing`), is
titled `Write the hidden scenarios of phase <n>`, the phase the goal now counts. It carries the
plan as the session holds it when the phase is queued (a `HeldPlan`), so a writer queued for a
plan's first phase, whose record is written by a task that hasn't landed and so isn't in the
writer's copy, still has the requirements. First the plan's requirements: the text of each
plan record the phase's tasks carry, from its `type: plan` front matter to the end of the prompt
of the task that writes it (`find_plan_texts`), under `The plan's requirements, as its record
reads:`. Only when no record's text is held does it name the plan records the tasks mention
instead, every `docs/plans/<five digits>-<slug>.md` path once, in order (`find_plan_records`),
or, with none, say `No plan record is named; read docs/plans/index.md for the plan these tasks
belong to.` Then the scenario lines: each scenario the session holds that names one of the
phase's tasks in its `needs` and isn't retired (`find_phase_lines`), as `- S<id>: <title>:
<sentence> (needs <ids>)`, read when the phase is queued through the `HeldScenarios` port,
which the host wires to its `Scenarios`; with none, `No scenario line names these tasks yet;
list_scenarios shows any proposed since.` A scenario's files and command never go in. Then it
lists the phase's tasks as `- <id>: <title>`, ids and titles only, never their prompts, so the
writer works from the plan record rather than from the planner's reading of it; then reminds it
to name in each scenario's `needs` the tasks that deliver it. Its instructions (`scenario-writer.md`) tell it to bind only
to the interface the plan declares, to bring the system up and down exactly as that interface
says, through the helpers and signatures it names, checked against the code in its copy, and,
when that part is missing or doesn't match the code, to write no scenario that depends on a
guess and say what's missing or wrong, naming the plan's record, in its `complete_task` summary,
or in `give_up`'s reason when no scenario its task names can be written, a repair included; to propose what the plan requires that no line covers, with its `without`
line and, when the record doesn't state the rule, its `adds` line, to
write plain tests under `.orbit-hidden/` whose docstrings are the scenarios' sentences, to need
no network, and to keep every file, value and output out of its reports, notes and summary,
which name scenarios by title only.

A scenario whose own step couldn't start, a harness error rather than a failure of the code,
goes straight back to the writer when it's approved and still runnable: `ScenarioRuns` hands it to
`ScenarioRepairs.repair`, which asks `ScenarioWriting.queue_repair` to queue a `scenario-writer` task with origin `scenarios`
and kick the writer's lane, unless a writer's task repairing that scenario is already pending or
running (`decide_repair` and `is_repairing`, in `orbit.agent.domain.scenario_writing`, which
know it by its `scenarios` and its title's `Repair hidden scenario ` prefix, the prefix telling a
repair from a phase's writer linked to the same scenario, and a task saved before `scenarios` was
kept by its whole title's `Repair hidden scenario S<id>:`), or the role is missing or disabled. Its prompt, `word_scenario_repair`, is
titled `Repair hidden scenario S<id>: <title>`, says the run couldn't start, tells the writer to
call `read_scenario` for its files, command and last output, fix them and call `save_scenario`
again, and gives the scenario's sentence and interface; never its files or output. No coder task
is queued. Once a scenario has taken three writes (`MAX_WRITE_ATTEMPTS`), Orbit queues no more
repairs: `ScenarioRepairs` publishes, once per scenario while orbit runs, the notice `S<id> couldn't run after 3
tries to write it, so Orbit has stopped repairing it: <title>.` (`word_repair_capped`), and
saves, each time a repair meets the cap, `stopped` as `Orbit stopped repairing it after 3 tries
to write it.` (`REPAIRS_STOPPED`) through its `stop` hook, which ignores it until set and which
the host sets to `save_stopped` (`orbit.agent.application.scenario_tools`) at the board's time;
as it queues a repair it first clears `stopped` the same way. Each repair queued is told to
`ScenarioWriting.repair_queued`, which the host sets to `record_queued`, adding the
`rewrite_queued` step to the scenario's [history](#history). A save that fails is noted on the span current as
`orbit.scenario.unsaved`, and the repair or the notice still goes out. A run that couldn't start
with no writer publishes no notice, so it sets no `stopped` either. A draft
whose run couldn't start is only shown. A step orbit couldn't prepare, its files unread or its
workroom unmade, is orbit's failure rather than the scenario's, so it goes to no writer and
spends no write; nor does a scenario retired, disputed or being rewritten since its run fired.

Nothing waits for the writer. Its task isn't armed, so the phase ends on its own tasks, and a
running or waiting writer's task holds neither the goal's wake-up (`decide_idle`) nor the idle
the autopilot is told of (`SessionStates`, which leaves the writer's lane tasks out). It runs in
its own `scenario` lane, up to `scenario_slots` at once, 1 by default, so it never takes a coder's
slot (see [Lanes](../configuration/lanes.md)); a second phase's writer waits for the first while
the slots are full. When memory is short, the writer's turn and a hidden set's scenario runs wait behind coders:
they start only while no coder or other check on the machine waits for memory, though one already
running isn't stopped (see [Containers' memory limits](../tasks/taking-turns.md#containers-memory-limits)).

### From a proof

A review finding proved with a failing test can also start a hidden scenario, so the unit-level
proof and the component-level guard come from one finding (see [Proven
findings](../reviews/proofs.md)). When the merge pass files a fix and the store gives the
finding's confirmed proofs that task, `ProofStore` tells the filing to `ProofScenarios.hear_given`
(`orbit.agent.application.scenario_writing`), through `ProofStoreSite.given`, which the host
wires. It reads the proofs the task now carries that belong to the filing, finds each one's
finding in the review lane (`ReviewLane.find_finding`), and asks `ScenarioWriting.queue_proof` to
queue one `scenario-writer` task with origin `scenarios`, at the end of the task list, and kick
the writer's lane, when `is_starting_scenario` (`orbit.agent.domain.scenario_writing`) allows it:
the proof is a test, not a rule; the session holds at least one scenario that isn't retired, a
sign the project has a component boundary to test, so a session without scenarios runs as
before; and no writer's task, pending or running, was started from the same finding, known by its
title. The task's `scenarios` is empty as it's queued, and holds each scenario it proposes. It queues nothing when the role is missing or disabled. Only a filing written as the fix
is filed starts one: re-giving the filed proofs after a restart or a halt starts none. Proofs that
can't be read are noted on the span current (`word_proof_scenarios_unread`), and start nothing.

Its prompt, `word_proof_scenario`, is titled `Start a hidden scenario from finding <finding>:
<finding title>`, carries the finding's body, the paths of the proof's visible test (not their
text) and the fix task's id, and asks the writer, when the bug is behaviour a declared interface
shows, to propose one scenario with `propose_scenario`, its `needs` naming the fix task, then
write and save it, with values different from the proof's, drawn from `ORBIT_SCENARIO_SEED`,
since agents can read the proof in the spec folder; when it isn't, to propose nothing. The
proof's hidden variant is never handed to it, so no title, prompt or event can hold it;
`scenario-writer.md` tells the writer the same, and that it never asks for the variant.

## The scenario tools

Four of orbit's tools work on the open session's scenarios. Of the built-in roles the
`scenario-writer` is granted all four, the `arbiter` only `read_scenario` and the `planner` only
`propose_scenario`; a role that lists them in its `[roles.<name>.tools]` `orbit` gets them, and any other role
calling one is refused as for any tool it hasn't. Each is answered by `ScenarioTools`
(`orbit.agent.application.scenario_tools`), which each workspace's host gives its desk over its
`Scenarios`; its arguments are parsed by `orbit.agent.domain.scenario_tools`.

- `propose_scenario(title, sentence, needs, interface, without, adds=None)`: one behaviour, as a
  scenario drafted for the owner to approve. `title` is one line of at most 120 characters;
  `sentence` one line of at most 500 holding `Given`, `When` and `Then` in that order, in any
  case (otherwise `Write the sentence as one line: Given …, When …, Then ….`); `needs` the ids of
  tasks on the board, an unknown one refused by name; `interface` the part of the interface the
  plan declares that the scenario calls, its commands, events, CLI or signatures, at most 2000
  characters; `without`, required, one line of at most 200 characters (`MAX_WHY_CHARACTERS`) on
  what goes wrong if the behaviour doesn't hold (otherwise `Say in one line of at most 200
  characters what goes wrong without this behaviour.`); and `adds`, optional, one line of at most
  200 naming the rule the owner's design doesn't state (otherwise `Name in one line of at most
  200 characters the rule your design doesn't state, or leave adds out.`), an empty or blank one
  read as none. Both are stripped and kept with the scenario. The scenario is added as a waiting draft of the session, its author the calling role's name and its
  time the host's clock, and is published; the reply is `Proposed S<id>: <title>. It counts once
  the owner approves its title.` A task's run, or a turn of the planner's, proposes at most 30
  (`MAX_SCENARIO_PROPOSALS`, counted by `ScenarioProposals`); the 31st is refused, and a proposal
  the store fails, or one past the session's live-scenario cap, isn't counted.
- `save_scenario(id, files, command)`: the scenario's files and the command that runs them from
  the repository's root. Each file is a relative path under `.orbit-hidden/` with no `..`,
  at most 20 of them (`MAX_PROOF_FILES`), and the command's first argument isn't blank. Only an
  agent working in a copy, a role with `workspace = "copy"`, can save files, since a copy is
  never committed; orbit reads them from that copy as a prover's proof is read, through the
  checkouts' `read_files`, as the copy changed them since the commit it shares with the base,
  reading only the paths named, never a file reached through a symlink, at most 256 KB in all
  (`MAX_PROOF_BYTES`). A file the copy didn't add, one over the cap, or one git can't read as
  text is refused, with nothing stored; the first two by `pick_copy_files`, the rule a proof's
  files are checked by too, its size refusal naming the scenario: `Your scenario's files hold
  <size>, over the 262 KB a scenario may hold.` No files (`Give the scenario at least one file.`)
  and a blank first argument (`Give the command that runs the scenario.`) are refused by
  `refuse_scenario_save`, both as the call's arguments are read and again by
  `save_scenario_files`. The files are keyed by their path inside `.orbit-hidden/`
  and saved through `Scenarios.save_files`; the reply is `Saved S<id>:
  <n> files. It runs once it's written and the tasks it needs have landed.` An id the session
  hasn't is refused with `No scenario S<id>.`, a transition's refusal, such as a retired
  scenario's, is replied as an error, and a store that fails is replied as `Orbit couldn't save
  S<id>: <error>`, the scenario and frontends left as they were.
- `list_scenarios`: a line per scenario of the session, `S<id> [<approval>, <status>] <title>
  (needs <ids>)`, or `No scenarios yet.`
- `read_scenario(id)`: one scenario of the session, read from the store by id: its title,
  sentence, interface, needs, approval, status, both attempt counts, its command, then each file's
  path and text, exactly as saved, after a restart or a takeover too, and last, when it has one,
  `Last seed: <n>`, the seed of its last failed or unstarted step, and `Last output:` with that
  step's trimmed output. A store that can't read it
  is replied as `Orbit couldn't read S<id>: <error>`. It's the only way a scenario's files and output
  leave the store for an agent.

Each call's `orbit.agent.request` span records the scenario it names and its outcome
(`orbit.scenario.id`, `orbit.scenario.outcome`; see
[Agent spans](../telemetry/agent-spans.md#orbitagentrequest)), never its sentence, files or
command.

## The planner's scenario lines

The planner writes one Given/When/Then line per behaviour with its plan. Its record gains a
**Declared interface** section, the commands, events, CLI and signatures scenarios may call, and
a **Scenarios** section, each scenario's title and sentence; a goal with no component boundary
declares no interface and proposes no scenarios. When a plan has scenarios, its interface also
says how a test brings the system up to the state they start from and down again: the entry point
to call, every part it needs, their order with any start step, what must be true first, the
project's existing test helpers that build them, and the signatures a scenario calls. A task that
changes any of it updates the interface in the record in the same task, besides its
`Interface changed:` line, and its prompt's Done says both. Orbit's own plans bring Orbit up as a
started control plane over the workspace host, with a proven habitat, through the test helpers
`.orbit/skills/orbit/SKILL.md` names, whose module paths, parameters and return types a test
checks against the helpers' code. After proposing a phase's tasks, it calls
`propose_scenario` once per line, `needs` naming the draft ids of the tasks that deliver it,
`interface` what it calls, `without` what goes wrong if the behaviour doesn't hold and, only when
the record doesn't state the rule the line checks, `adds` naming it, so each line is stored with
author `planner`, as a waiting draft. Its instructions, and the scenario writer's for the lines it
proposes, give the example: without "someone types 10,000 hours and one test runs for over a
year", adds "a limit of one week"; like the sentence, neither gives a value or a step from the
test. The
**Done** part of each task's prompt cites the sentences of the scenarios it helps deliver. The
sentence is shared and the examples hidden: a scenario's step code, fixtures and example values
are never in a prompt or record. The planner never consults or messages the scenario writer,
and it has neither `save_scenario`, `list_scenarios` nor `read_scenario`, so it never sees a
scenario's files. Its instructions are `planner.md`.

## What the coder is told

When some scenario of the session that isn't retired names a task in its `needs`
(`find_scenario_check`, `orbit.agent.domain.agent_task`, over the scenarios the desk's
`held_scenarios` gives, which the host wires to its `Scenarios`), the task's `get_task` brief ends
with one sentence: `Hidden scenarios check this task's behaviour through the interface its plan
declares: build to the scenario sentences in your Done part. If you change a declared interface,
add a line to your complete_task summary starting "Interface changed:" and saying what changed.`
(`INTERFACE_CHANGE`, `orbit.agent.domain.scenario_writing`, holds the line's start). It's read as
the brief is built; with no such scenario, the brief is as before. The coder never sees a
scenario's title, files or command from orbit, only the sentences its Done part cites.

### When a task changes a declared interface

The work lane reads the summaries a task completed with as its work is committed to land
(`find_interface_changes`, `orbit.agent.domain.scenario_writing`, through the rule it shares with
`Concern:` lines, `find_marked_lines` in `orbit.agent.domain.summary_lines`): the text after
`Interface changed:` on each line starting with it, case-sensitive and after any leading spaces,
a line saying nothing after it left out. The commit message keeps only the summary's first line
that isn't a `Concern:` line,
so the lines are held by task until the work lands or ends unlanded. Work waiting behind a merge
hold or parked for its pair keeps them in its saved record too (`interface_changes` on
`SavedWaiting` and `SavedParked`, in `orbit.agent.domain.sessions`), and the work lane takes them
back from those records as a session opens, so work that lands after a restart or a switch still
disputes its scenarios. When the task's
work lands with at least one such line, before its landing is reported to reviews and triggers,
the work lane hands them to `InterfaceChanges.hear_landed`
(`orbit.agent.application.scenario_writing`, wired by the host). For each scenario that isn't
retired and names the task in its `needs` (`list_affected_scenarios`), it hands the scenario to
`ScenarioRepairs.dispute_and_send`, the one dispute path it shares with the arbiter's `scenario`
verdict, which first asks `decide_repair` whether a writer can repair it. When the `scenario-writer` role is missing or
disabled (and the scenario's writes haven't reached the cap), the outcome is `no_writer`: the
scenario is left as it is, not disputed and with no writer queued, as a run's repair is, and
the skip is noted on the span current as `orbit.scenario.unrepaired` with `orbit.scenario.id`
(`note_unrepaired`), and `dispute_and_send` returns `NoWriter`.
Otherwise it saves the scenario disputed through the change `InterfaceChanges` passes, so the `scenario-ready` guard and the `scenarios` trigger on that same landing don't run
it, then sends it back to its writer with the prompt `InterfaceChanges` words, with the usual
pending-repair and three-write checks and the cap's notice. The writer's prompt,
`word_interface_repair`, is titled `Repair hidden scenario S<id>: <title>` and says `Task <id>
changed a declared interface this scenario may call: <lines>. Check that S<id> still binds to the
declared interface, and save it again.`, tells it to call `read_scenario` for its files and
command, and gives the scenario's sentence: only the coder's lines, the scenario's id, title and
sentence, never its files or output. A save leaves the scenario waiting, and `scenario-saved` runs
it again. A dispute the store can't save is noted on the span current as `orbit.scenario.unsaved` (`note_unsaved`, the note `ScenarioRuns` and the arbiter's landed fix use too, beside `record_scenario_call` in `orbit.agent.application.scenario_tools`), and
that scenario is left as it is, with no writer queued. A summary without the line changes
nothing.

## Running them

Orbit's own check set named `scenarios` (`SCENARIO_SET`, in `orbit.agent.domain.verification`)
has its steps made from the store when it's fired, never from `.orbit/config.toml`; a project
can't name a set of its own `scenarios`, and a trigger with `checks = "scenarios"` loads with no
step in any set. Two shipped triggers fire it (see [The built-in triggers](../triggers/built-in.md)):
`scenarios`, on a landing's own `task_landed` (`review = "commit"`, so a batch's review doesn't
run them again), and `scenario-saved`, on `scenario_saved`, which `ScenarioTools` raises after a
successful `save_scenario`, never a refused or failed one. Both are guarded by `scenario-ready`
(see [Guards](../triggers/guards.md)), which holds them back while no scenario is ready, so a
scenario saved while its task runs waits for the task to land, and one whose task landed first
runs on its save. The host's `run_checks` hands `checks = "scenarios"` to `ScenarioRuns.fire`,
and every other set to the set runs; halted, the run waits as any set's does. Coders' landings
never wait on it.
`ScenarioRuns.fire(trigger)` (`orbit.agent.application.scenario_runs`) takes the scenarios that
are ready (`find_ready_scenarios`): not disputed or retired, written, and with at
least one need left once the tasks removed from the board are set aside, every one of which has
landed, completed with a commit or with the reason `Already fixed: its proofs pass at the base.`
(`ALREADY_FIXED`), its fix already in the code, or through a landed fix it records
(`has_landed_work`; `list_landed_tasks` is the tasks it counts, read from each task alone, with
`list_removed_needs`). A need that ended unverified and was completed by a fix keeps no commit
of its own, since its `commit` names only its own merge: its `landed_fix` is the one record that
it landed through a fix. When a fix with landed work completes, `mark_fixed` records it as
`landed_fix` on each task up its chain it completes, and on each completed one there with no
landed work of its own, and so does `note_merge` when a completed fix's commit arrives after it
completed, as a fix held for a pair or held back does, landing later through `TaskMerged`; so the
need stays landed once that fix, or any fix between, is removed from the board. A session saved
before tasks recorded it gets its `landed_fix`es filled in from the chains of fixes as it opens
(`fill_landed_fixes`). A task completed otherwise with no commit and no landed fix recorded
hasn't landed, and removing a fix that never landed, such as one that gave up, leaves its need
unlanded. So a scenario first
runs once it's written and the tasks it covers have landed, whichever comes last, against the
latest code, and an unapproved one runs too. With none ready, `fire` runs nothing and returns
false. Otherwise it returns true and, in the background, reads the ready scenarios' states and
commands from the store in one read, without their files (`Scenarios.read_commands`, through the
store's `read_scenario_commands`); a read that fails starts no run, noted once as
`orbit.scenario.unread` with `orbit.scenario.count`, the number of scenarios ready, and the error
on the span current where it was fired, and counts each of them `unsent` (see
[Running them](#running-them)), and a scenario gone by then, or no longer runnable
(disputed, retired or unwritten, as `can_run_scenario` says), is left out. Then
`build_scenario_set` makes a hidden set that reports, one step per scenario named `S<id>` and
running its command, and the set is given to the session's set runs and run, as a fired set is;
with none left, nothing runs, and closing the host stops the reads, starting no run: a run
already going finishes with the steps it started with, and the set runs once more after it, with
the scenarios ready at the last firing. `ScenarioRuns` holds each run fired as a `FiredRun`, its
steps with the version of each scenario as it fired (`capture_versions`: a `ScenarioVersion` of
its `write_attempts`, title, sentence, command and seed, by step name), through the held fires'
transitions in `orbit.agent.domain.scenario_runs`. A fire added (`add_fire`) keeps of those
held only the run going, the set its run took as `SetRuns.find_running_set` gives it, however
many fires come while it runs, and drops the rest: a fire no run took has been replaced by the
new one and never runs, and a cancelled run's is never heard; at most `MAX_HELD_FIRES` (8) are
held. So that replacing a fire never loses its steps, a fire first takes on, through
`merge_due_fire`, the steps it lacks of the held run still due, the set the run due behind a run
going or a halt will take as `SetRuns.find_due_set` gives it, with their versions as that run
fired them. A run heard (`take_heard_fire`) is dropped with every run fired before it.

Each step runs as a hidden set's step does (see
[A hidden set's run](check-sets.md#a-hidden-sets-run)): after the project's setup, in a sealed
container of its own, with only its own scenario's files mounted at `<checkout>/.orbit-hidden`,
read from the store by id through `ScenarioRuns.read_hidden_files`, so two scenarios can each
have a `test_x.py`, and with its seed as its one variable (see [Seeds](#seeds)). A step whose scenario is missing, disputed or retired by then
(`can_run_scenario`, the rule `find_ready_scenarios` chooses by, needs aside), whose files the store
can't read, or of no run held, or whose scenario isn't the version its own run fired
(`is_same_version`: its writes, title, sentence or command changed since, as a save or an edit
does, while its status and approval may have changed), fails without starting
(`HiddenFilesUnread`), so a run never mixes new files with an old command, and the others still
run. The run is told by its steps themselves, the very objects of the set it took, so a run queued
behind another, or fired again after a rewrite, judges each step by its own fire. Its output stays withheld as every hidden set's does.

As the run ends, `ScenarioRuns.hear` reads its `SetResult.verdicts` with the names of the steps
orbit couldn't prepare, `SetResult.unprepared` (`read_scenario_steps`, which reads an `unstarted`
step named there as `unprepared`, a `RunVerdict`), and decides what follows each scenario's
step with `decide_run(stored, verdict, confirming)`, in `orbit.agent.domain.scenario_runs`,
which returns one of a closed union, `RunNext`:

| Step | Decided |
|---|---|
| any, of a scenario `can_run_scenario` rejects now: retired, disputed or unwritten | `Ignore()` |
| passed | `Record("passed")` |
| failed, while confirming, of a version already asked to confirm, or of a scenario already `failing` | `Record("failed")` |
| failed, the first time for that version, of a scenario not `failing` | `Confirm()` |
| couldn't start itself, of an approved scenario | `Repair()` |
| couldn't start, of a draft; unprepared by orbit; or killed every time | `Ignore()` |

A failure is confirmed by a second run before it counts, so a flaky scenario queues nothing.
`Confirm()` records nothing: the scenario keeps its status, and once every step of the run is
heard, `hear` fires one more run, in the background as `fire` does, holding the scenarios to
confirm, and those of a run still due that it replaces, as a landing's run due behind the one
heard. It keeps each in memory by id, as a `Confirmation`: the version the failure heard ran and
the run fired for it (`ask_confirmations`, which takes on only those that run fired that very
version of, so a scenario rewritten since its failure is a first run again). `hold_confirmations`
gives the confirmations held next, from those held, the ids a run heard ran and those asked, each
kept only while its own run is still held and unheard: one whose run never fires (its commands
unread, nothing runnable, no set runs), is replaced before it runs, or is cancelled is let go, so
a later single failure is never taken as confirmed. After a restart, the next landing's run fires
them again anyway. A scenario's same version, the same seed included, is asked to confirm at most
once: beside the confirmations held, `ScenarioRuns` keeps the versions each scenario was already
asked to confirm, by id (`AskedVersions`, from `ask_versions`, which keeps a scenario's earlier
versions only while they're written as its new one is, so a rewrite starts afresh, and at most
`MAX_ASKED_VERSIONS` of them), and drops a scenario's once a result of it is recorded
(`drop_asked_versions`). This matters when two runs of a scenario are in flight, a run going and
one due, each with its own seed: both failing asks two confirmations, one hold replacing the
other's, and without the versions asked each confirming run would find the other's version held
and ask again, without end. A step of a run heard is `confirming` while a confirmation is held for
its scenario at the very version that run fired, or that version was already asked to confirm,
whether or not its hold survived (`is_confirming`): a failure then records `failing`,
a pass records `passing` with an `orbit.scenario.flaky` span event naming the scenario, as
`read_recorded_run` says, along with the output to keep: a failure's, none for a pass. The ids of the approved scenarios whose
failure a run has just recorded, the confirming run or any later one finding it still `failing`
(`is_confirmed_failure`), go to the `confirmed` hook, which the host wires to
`ScenarioJudging.hear_confirmed` (see [The arbiter](#the-arbiter)); a draft's confirmed failure
is recorded and only shown. `Repair()` sends the
scenario to its writer (see [The scenario writer](#the-scenario-writer)); a scenario is
confirmed or repaired only while it's still the version its run fired.

A run's `Record`s go through one `Scenarios.change_many` call, once every step is heard, each
with `record_scenario_version`, which records with
`record_scenario_run` only while the scenario is still the version that run fired, judged from
its state alone without loading its files or command (`is_same_state`: its writes, title and
sentence, since only a save changes the command and every save adds to its `write_attempts`), so
the scenario becomes `passing` or `failing`, a draft staying a draft, and each change is
published as `ScenarioChanged`. The changed states are saved in one store call,
`update_scenarios`, and each is told to `ScenarioJudging.hear_changed` without deciding the goal
per scenario: the host's `_hear_set_ended` calls `Autopilot.note_scenarios` once, after the run
is heard, so a first run of 300 scenarios makes one write and one pass over the goal. A verdict on a scenario rewritten or edited since its run fired
changes nothing, leaving the `waiting` the rewrite set for the triggers to run again:
`record_scenario_version` returns a `ScenarioUnrecorded` with the code `changed` rather than a
`ScenarioRefused`, whose reason is always a sentence for people, and it is noted on the span as
`orbit.scenario.unrecorded` with `orbit.scenario.reason` `changed`, as a rewritten scenario's
failure to confirm or step to repair is. A verdict of a run no fire holds is noted with
`unfired`, and one whose scenario has left the store with `unknown`, never a refusal's sentence.

Every step heard that records neither a pass nor a failure is counted with its scenario, in the
same `change_many` call as the run's `Record`s, by `count_unrecorded_run` at the time the clock
`ScenarioRuns` is given (the host's) reads as the run is heard. `find_unrecorded_reason` says
why: `unconfirmed` for a `Confirm()`, `unstarted` for a step that couldn't start, whether it
goes to `Repair()` or is ignored as a draft's, `killed` for one killed every time, `unprepared`
for one orbit couldn't prepare, and `changed` for any of these of a version changed since its
run fired; a result recorded for such a version is counted `changed` instead of recorded, by
`record_or_count_version`, which `hear` tells from a recorded one by whether the state saved is
still that version. A step of a scenario `can_run_scenario` rejects now (retired, disputed,
unwritten) counts nothing, nor does a verdict of a run no fire holds or of a scenario gone from
the store, and a step still waiting its turn or for memory is heard as no step at all. A result
recorded, a rewrite or an edit clears the count, and since it's kept in the store, a restart
doesn't. So a first failure is one run without a result, and its confirmation's failure clears
it. When the save of a run's results fails, `hear` tries one more `change_many`, counting each
scenario that save held as `unsaved`; only when that fails too is each noted as
`orbit.scenario.unsaved`. A run that leaves a scenario `killed` or `unprepared` with fewer than
`STUCK_RUNS` (3, in `orbit.protocol.scenarios`) runs in a row without a result fires one more
run for it (`is_retried_run`), in the same background fire as the run's confirmations, a
confirming run killed or unprepared running again as that confirmation, at its seed, while the
scenario is still the version asked (`ask_retried_versions`), so a
killed or unprepared run that nothing else would fire again runs until it gives a result or
reaches `STUCK_RUNS`, where auto counts it stuck (see
[Holding the goal open](#holding-the-goal-open)). A fired run, a retry or a confirmation
included, whose commands can't be read (`ReadFailed`, noted as `orbit.scenario.unread`) or that
finds no set runs is never sent to a set: each scenario it held that a step may still run is
counted `unsent` (`count_unsent_run`) in one `change_many`, and runs once more as a killed one
does, so repeated failures climb to `STUCK_RUNS` rather than loop; a count the store refuses is
only noted as `orbit.scenario.unsaved`. Since a retry lives only in memory, each time the
session's scenarios open, at start-up after recovery, on a switch and on taking over, the owner
fires a run of those `is_retried_run` picks out that no run holds (`ScenarioRuns.fire_retried`,
`list_retried_scenarios`), with the versions they were asked to confirm, unless no set runs; a
read-only or closing host fires none.

Each failed or unstarted step's output, trimmed (`read_scenario_outputs`), is saved as its
scenario's last output, with the seed its run fired it with, as a failure is recorded, confirmed
or repaired; a pass recorded clears both. A run's outputs are saved together, in one `Scenarios.save_outputs` call once every step is
heard and before any repair is queued or confirmation heard, so a run of scenarios that all pass
with none stored writes no row. A step killed every time, or one that couldn't start, leaves
the scenario's status as it was, and the run's span gets an `orbit.scenario.unrun` event with
`orbit.scenario.id` and `orbit.scenario.verdict` (`killed`, `unstarted`, or `unprepared` when
orbit couldn't prepare it), never its output; `is_run_result` splits a pass or a failure from
these unrun verdicts. A
save that fails, of a run's outputs, or of its results and then of their count as `unsaved`, is
noted on the span as `orbit.scenario.unsaved` for each scenario that save held, with its id and
the store's error, and records none of them, the scenarios held staying as the store keeps them;
repairs, confirmations and the confirmed hook follow for what was saved. A confirmed failure the store refuses to record
isn't fired again on its own: its version stays asked, so no further confirming run follows, and
the scenario is tried again on the next ordinary run. A run cut
short, by cancelling it or closing the host, records nothing, so each scenario keeps the status
it had.

## The arbiter

The built-in `arbiter` role (see [Roles](../configuration/roles.md)) judges each confirmed failure
of an approved scenario: it reads the scenario and the code and decides which side is wrong.
`ScenarioJudging` (`orbit.agent.application.scenario_judging`), which each workspace's host
builds over its task list, `Scenarios`, roles and `ScenarioRepairs`, queues one `arbiter` task
with origin `scenarios`, at the end of the task list, and kicks its lane, the `scenario` lane it
shares with the writer, for each id the `confirmed` hook hears and for each draft approved while
`failing`. `decide_arbiter` (`orbit.agent.domain.scenario_judging`) queues one only for a
scenario approved and `failing`, so a draft never gets one, and not while an arbiter's task
judging it, or a fix task for it, is pending or running (`is_judging` and `is_fixing`, which know
them by role or origin and by their `scenarios`, a task saved before they were kept by the id in
its title); each is queued with its scenario's id in its `scenarios`; nothing is queued with the role missing or
disabled. Since the hook hears a scenario on every run that still finds it failing, an arbiter
that gives up, errors or ends without a verdict, or a fix that ends without landing, is followed
by a new arbiter on the next run. A scenario gets at most `fallback_fixes` plus two arbiters'
tasks, settled or not (`count_arbiters`, `find_arbiter_limit`, `SPARE_ARBITERS`): one to judge each
fix and two spare for those that end without a verdict acted on. Past them `decide_arbiter` says
`capped`, nothing is queued, and the owner is told, once per scenario while orbit runs, `S<id>
still fails after <n> arbiters, so Orbit has stopped judging it: <sentence>`
(`word_arbiters_capped`). A `code` verdict that queued no fix, because the scenario's fixes
reached `fallback_fixes` or no coder is enabled, holds back its next arbiter: while the fix it
asked for still can't be queued (`decide_fix`, over a `FixPolicy` of `fallback_fixes` and whether
the coder is enabled), `decide_arbiter` says `held` and nothing is queued, so the same verdict and
notice don't repeat on every failing run; the arbiters' cap still comes first. Once a fix could
be queued, the coder enabled again or `fallback_fixes` raised, the next run that finds it failing
queues an arbiter, which judges it afresh. A `scenario` verdict left undisputed because no writer
can repair it holds back the next arbiter the same way, while the `scenario-writer` role is still
missing or disabled; once it is enabled again, the next run that finds the scenario failing queues
an arbiter. `ScenarioJudging` remembers the unacted verdict while
orbit runs, and forgets it when it queues the scenario's next arbiter, or once the failure it
judged is over: `Scenarios` tells it of each change it saves (`hear_changed`), and a scenario no
longer approved and `failing` (`is_failure_over`), as one that passes, is disputed, edited or
retired, loses its held verdict and the memory of its `stopped fixing it`, `no coder is
enabled` and `no scenario writer is enabled` notices, so its next confirmed failure is judged, and the owner told, afresh. Its prompt, `word_arbiter_prompt`, is titled `Judge hidden scenario S<id>: <title>`,
tells it to call `read_scenario` for the files, command and last output and `judge_scenario`
with its verdict, and gives the sentence, the interface and the plan records the prompts of the
tasks it needs name (`find_scenario_plans`, over `find_plan_records`), never its files or
output. Its instructions (`arbiter.md`) tell it to read the code in its copy, run the scenario
there if that helps, and find the scenario wrong when it misreads the requirement, binds to
something outside the declared interface, or failed on an import or a signature. Its turn waits
`behind` coders when memory is short, as the writer's does.

It ends its task with `judge_scenario(scenario, verdict, words)`, in place of `complete_task`,
as a prover ends its with `attach_proof`: `verdict` is `code`, `scenario` or `unclear`, and
`words`, at most 2000 characters, word it (`read_judgement`). Words repeating a line of the scenario's files or
last output, one of at least 16 characters besides spaces (`find_quoted`), are refused with
`Word it by behaviour: your text repeats the scenario's files or output.` (`refuse_quoting`),
acting on nothing, a question as much as a fix's or a dispute's words; a line of its sentence or interface, which coders see, may be repeated. A
scenario the session hasn't or that's retired is refused too, as is one the store can't read or
save. An arbiter judges only the scenario it was queued for, the one in its task's `scenarios`,
or, for a task saved before they were kept, the one its title names (`read_judged_scenario`,
asked by `refuse_judging` with the task as the board holds it before `AgentRun` hands the call
on): naming another is refused with `This task judges S<id> only, not S<other>.`, and a task
that judges none, not an arbiter's or off the board, with `This task judges no hidden
scenario.`, acting on nothing. A refused call leaves the arbiter working. The arbiter
may run long after it was queued, so a verdict on a scenario no longer approved and `failing`, or
with a fix task for it pending or running (`find_stale`, which ignores arbiters' tasks, the
judging one's included), acts on nothing: the reply is `S<id> needs no verdict now: it isn't
failing, or a fix for it is going.` (`word_judgement_stale`) and the task ends. The check runs
again inside the same `Scenarios.change` that counts the fix or disputes the scenario
(`act_on_judged`), so a run recorded meanwhile can't slip between them. Otherwise the reply is
`Judged S<id>: <verdict>.` and the task ends, done:

- `code`: Orbit files the fix itself, rather than as a finding through the merge pass, since
  findings are read by other agents, such as the lessons writer. Below `fallback_fixes` (3 by
  default, the setting that caps a task's [fallback fixes](fixes.md#falling-back) and a merge hold's), it counts the fix with `count_scenario_fix`
  and queues a `coder` task with origin `scenario-fix` (`SCENARIO_FIX_ORIGIN`), worded by
  `word_scenario_fix`: titled `Make S<id>'s behaviour hold: <title>`, with the plan records under
  Where, the sentence, the interface, the arbiter's words and `A hidden scenario checks this
  behaviour through the declared interface; you can't see it. Fix the code so the behaviour
  holds, with your own tests of it; the scenario runs again when your work lands.` under Change,
  and `The behaviour holds as the sentence says, pinned by your tests.` under Done. Once its
  fixes reach `fallback_fixes` it queues nothing and tells the owner, once per failure while
  orbit runs, `S<id> still fails after <n> fixes, so Orbit has stopped fixing it: <sentence>`
  (`word_fix_capped`). With the coder missing or disabled, nothing is queued or counted, and the
  owner is told, once per failure while orbit runs, `S<id> still fails, and no coder is enabled
  to fix it: <sentence>` (`word_fix_unstaffed`). Each of the three notices is told once for its
  own kind, so one scenario past both caps tells the owner of each.
- `scenario`: the scenario is `disputed`, so it isn't run, and goes back to its writer through
  `ScenarioRepairs.dispute_and_send`, disputing it through `act_on_judged`, so a judgement gone
  stale meanwhile gets the stale reply, as a run that couldn't start does: one `Repair hidden scenario
  S<id>: <title>` task at a time, its prompt (`word_disputed_repair`) saying `The arbiter found
  the scenario wrong: <words>` in place of the harness error, with the same three-write cap and
  notice. Saving its files again leaves it waiting. When the `scenario-writer` role is missing
  or disabled (`decide_repair` says `no_writer`), the scenario isn't disputed: it stays
  `failing`, no writer is queued, the skip is noted on the span current
  (`orbit.scenario.unrepaired`, with the scenario's id), its verdict is held as above, and the
  owner is told, once per failure while orbit runs, `The arbiter found S<id> wrong, and no
  scenario writer is enabled to repair it: <words>` (`word_dispute_unstaffed`).
- `unclear`: the plan's requirement allows both readings, so the words are a question for the
  owner, saying what the code and the scenario each assume, in behaviour terms. `ask_owner`
  leaves the scenario `disputed` with the question, so it isn't run and `decide_arbiter` queues
  it no other arbiter, and no fix or repair is queued; one `ScenarioChanged` carries the question
  to frontends, and the owner is told `S<id> waits for your answer, as its requirement is
  unclear: <question>` (`word_question_waiting`). At the auto depth, a question waiting stops
  the goal it holds open (see [Holding the goal open](#holding-the-goal-open)).

Each verdict acted on, of any kind, is kept as the scenario's `verdict`, its words the ones
`refuse_quoting` passed, in the same `Scenarios.change` that acts on it: `act_on_judged` takes the
`ScenarioVerdict` and keeps it on what the act returns (`keep_verdict`), so a stale or refused
judgement keeps none. A `code` verdict that queues no fix, or a `scenario` verdict no writer can
take, is kept by a change that acts on nothing else, before the notice. Where each of the
caps' and missing roles' notices is published, `stopped` is saved too, each time, as the
notice's own sentence without the scenario's sentence or words: `Orbit stopped judging it after
<n> arbiters.` (`word_arbiters_stopped`), `Orbit stopped fixing it after <n> fixes.`
(`word_fixes_stopped`), `No coder is enabled to fix it.` (`NO_CODER_STOPPED`) and `No scenario
writer is enabled to repair it.` (`NO_WRITER_STOPPED`), the repairs' cap's as above, through
`save_stopped`, which notes a save that fails on the span current as `orbit.scenario.unsaved`,
and the notice still goes out, once, as before. Judging's reasons are saved in the `failing`
scope, so `mark_stopped` rechecks, in the change that saves one, that the scenario is still
approved and failing: a pass recorded meanwhile, say while the verdict was being saved or after
the arbiters' cap was decided from `find()`, leaves it passing with no verdict and no `stopped`,
and then no notice goes out either. The repairs' cap is saved in the `live` scope, since a
scenario whose run couldn't start may still be passing. Queuing work clears `stopped` but keeps the
verdict: `count_fix` clears it in the same change that counts the fix, the owner's answer in
the same change that clears the question, and `queue_arbiter`, when the scenario has one and
would get an arbiter, clears it first and then decides afresh, so a second call meanwhile can't
queue a second arbiter; a clearing that fails is noted, and the arbiter is still queued.

The owner answers with the `AnswerScenario` command (see
[Scenarios on the wire](../protocol/scenarios.md#answering-questions)), from the web app's
Scenarios card or `drive answer`. `WorkCommands` refuses it as other board commands are, by a
read-only view and while halted, and with the arbiter role disabled or its work refused
(`check_role_work`), the one place that rule is decided; it hands the arbiter role to
`ScenarioJudging.answer`, which refuses an unknown or retired scenario, or one with no question
waiting (`read_question`), changing nothing. Otherwise `answer_owner` leaves it `failing` with
the question and why Orbit stopped on it cleared, its kept verdict as it was, and once that's saved an arbiter's task is queued at once; a save that
fails refuses the command coded `internal`, leaving the scenario `disputed` with its question and
queueing nothing, so the owner can answer again. The arbiter's task is queued past
`decide_arbiter`, its prompt `word_arbiter_prompt`'s followed by `The owner answered your question
"<question>": <answer>` (`word_answered_arbiter_prompt`). That arbiter counts toward the
arbiters' cap and judges as any other. The question and the answer reach only the owner and
arbiters, never a coder's prompt: a fix is worded from the later verdict's words alone.

The fix is done when the scenario passes. Its landing raises `task_landed`, whose trigger engine
first tells `ScenarioJudging.hear_landed` (the `hear_landed` hook of `TriggerHooks`), which
leaves the scenario the fix's `scenarios` names, or, for a fix saved before they were kept, its
title, `waiting` if it's `failing` (`find_fixed_scenario`,
`reopen_fixed`), so the `scenarios` trigger runs it again and a failure is confirmed and judged
afresh; a save that fails is noted `orbit.scenario.unsaved`. Each `judge_scenario` call's span
records the scenario and its outcome (`judged`, `stale`, `refused`, `unknown`, `unread` or
`unsaved`).

## Holding the goal open

At the [auto depth](../planning/auto-depth.md#holding-the-goal-open-on-its-scenarios), a goal
the planner marks done with `finish_goal` ends only once each approved, unretired scenario
needing a task the goal delivered passes (`find_goal_scenarios`); a draft's failure holds
nothing. `finish_goal` is refused while one of them needs a task that didn't land, as
`find_blocking_need` judges it, and its reply names those still to pass. The goal is decided
afresh at each scenario change and at the end of each `scenarios` run; a scenario whose command
is being read to run, or that the run going or due holds (`ScenarioRuns.running`, from
`find_running_scenarios`), isn't judged until that run is heard. One that can't get a result
stops auto with the outcome `scenarios_stuck`, naming it and why (`find_stuck_scenarios`, in
`orbit.agent.domain.autopilot`): it needs a task that ended without landing, the need
`find_blocking_need` finds and `blocked_by` names (`covers task <id>, which didn't land`); its
question waits for the owner's answer; it's `failing` after `fallback_fixes` fixes with no
arbiter or fix going; it isn't passing after `MAX_WRITE_ATTEMPTS` writes with no repair going;
it has no files with no writer's task going; or its last `STUCK_RUNS` runs or more in a row gave
no result, as its kept `unrecorded` count says (`gave no result in its last <n> runs`), with no
writer, repair, arbiter or fix going. Since the count is kept with the scenario, a restart
doesn't forget it, and a killed or unprepared run fires again on its own below `STUCK_RUNS`, so
auto never waits on a run nothing would fire. A title approved after the goal ended queues its
fix as an ordinary task, and the goal isn't opened again.

## Seeds

A scenario draws its example values afresh on each run where its behaviour allows, so a coder
can't fit the code to fixed values by running it again and again. Each step of a run fired gets
a fresh seed from the `DrawSeed` port (`application/ports.py`), which the CLI wires to
`secrets.randbits` with the seed's width, `SCENARIO_SEED_BITS` (64, in
`orbit.agent.domain.scenario_runs`, which the store also bounds a loaded `last_seed` by):
`choose_seeds`, beside it, gives each ready
scenario the next seed drawn, and the seed is kept in the step's `ScenarioVersion`, so a run
queued behind another, or a run due that a fire takes on, keeps the seeds it fired with.
`ScenarioRuns.read_hidden_variables` gives the step's sealed container the seed its run fired it
with as its one variable, `ORBIT_SCENARIO_SEED` (`SCENARIO_SEED_VARIABLE`), in decimal
(`list_seed_variables`); it gets no other, as every hidden step gets none of the run's
variables. A project's own hidden set gets no seed.

A confirmation must reproduce the failure it confirms, so its run reuses each scenario's seed
from the run whose failure it confirms (`choose_seeds` takes it from the version asked for)
rather than drawing a new one. A fire that takes on a confirmation run still due asks for the
same confirmations (`ask_due_confirmations`): each scenario that run holds to confirm keeps the
version and seed it is asked for and stays held to confirm on the merged run, so its result
still counts as the confirmation, unless it was rewritten since; every other scenario of the
fire draws a fresh seed. The seed of a failed or unstarted step is saved as the scenario's
`last_seed` with its last output, and `read_scenario` shows it as `Last seed: <n>`, so the
writer and the arbiter can run the scenario in their copy with the values that failed. The
writer's instructions tell it to draw every example value from `ORBIT_SCENARIO_SEED` where the
behaviour allows, keeping them valid for the sentence, with a default for when it's unset; the
arbiter's, to reproduce a failure with the last seed `read_scenario` shows. A seed holds nothing
of the scenario, but it never reaches a frontend, a notice or a prompt: it's kept and read as the
last output is.

## Files stay in the store

A scenario's files and command never leave the store but to run it, mounted only into its own
step's sealed container, for `read_scenario` to
return them to a role granted it, or on the owner's `ShowScenario` with `test`, which sends
them, with the last output, to the connection that asked alone, as a `ScenarioShown`'s
`HiddenTest`, never logged nor recorded (see
[Showing a scenario](../protocol/scenarios.md#showing-a-scenario)); no agent tool sends that
command. No span or error message carries a file's text, no other protocol model has a field
for them, and `ScenarioFiles`' `repr` leaves both out. They aren't held in
memory either: `Scenarios` holds each scenario's state alone, and the files are read by id for
`read_scenario`, for `ShowScenario` with `test` and for each step of a run, then dropped; firing
a run, and `ShowScenario` without `test`, reads none of them. An agent's calls and
orbit's replies reach the owner's frontends as every agent's do, so the scenario writer's
`read_scenario` replies show there, to the owner, and never in a coder's prompt.

A scenario's last output is kept the same way: it's saved and read only by id, and only
`read_scenario` gives it to an agent, so only a role granted that tool, the scenario writer and
the arbiter of the built-in roles, is given a hidden run's output. Beyond the owner's
`ShowScenario` with `test`, it never reaches an event, a snapshot, a notice, a
span, a task's prompt or a finding: the set run withholds it as every hidden set's output, the
writer's repair prompt and the arbiter's prompt only tell them to read it, the fix task and a
dispute carry only the arbiter's words, checked to repeat none of it, and `LoadedScenario`'s
`repr` leaves it out.

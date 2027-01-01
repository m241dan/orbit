---
type: concept
title: Scenarios on the wire
description: ScenarioChanged, the event that carries a hidden scenario's title, sentence, author, approval, status, needs, the arbiter's question, whether its test is written, its runs in a row without a result, the need blocking it, what goes wrong without it, the rule it adds, its last verdict, why Orbit stopped on it, its fixes and writes against their limits and who approved it to frontends, never its files or command, STUCK_RUNS, the Snapshot's scenarios, ApproveScenarios, the command approving titles, RetireScenarios, the command retiring scenarios, AnswerScenario, the command answering a question, and ShowScenario, answered to the asking connection alone with ScenarioShown, a scenario's interface, history and, on request, its hidden test, added within version 7.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/protocol/commands.py
  - src/orbit/protocol/names.py
  - src/orbit/protocol/scenarios.py
  - web/src/link/scenarios.cases.json
  - web/src/link/scenarios.ts
  - src/orbit/agent/application/scenarios.py
  - src/orbit/agent/application/work_commands.py
  - src/orbit/agent/application/views.py
---

# Scenarios on the wire

`ScenarioChanged` carries a [hidden scenario](../verification/scenarios.md) of the open session
to frontends, as it now stands:

- `scenario_id`, from 1, which orbit names `S<id>`;
- `title`, its one line, and `sentence`, its Given/When/Then line;
- `author`, `planner` or `scenario-writer` (`ScenarioAuthor`);
- `approval`, `draft` or `approved` (`ScenarioApprovalName`);
- `status`, `waiting`, `failing`, `passing`, `disputed` or `retired` (`ScenarioStatusName`);
- `needs`, the ids of the tasks it needs before it can pass;
- `question`, the arbiter's question waiting for the owner's answer, none by default and once
  answered;
- `written`, whether its test is saved;
- `unrecorded`, an `UnrecordedRunsState(count, since, reason)`: how many of its runs in a row
  gave no result, from 1, the aware time the first of them was heard, and why the last gave
  none, an `UnrecordedReasonName` (`unconfirmed`, `changed`, `unsaved`, `killed`, `unprepared`,
  `unstarted` or `unsent`, as `UNCONFIRMED_RUN` and the rest); none while its last run gave a result, and
  once it's rewritten or edited;
- `blocked_by`, the id of a task it needs that ended without landing, none while none did; it's
  worked out from the board, never stored, and the scenario goes out again whenever it changes
  (see [How they reach frontends](../verification/scenarios.md#how-they-reach-frontends));
- `without`, one line on what goes wrong if its behaviour doesn't hold, and `adds`, one line
  naming the rule it adds to the owner's design, as the agent proposing it gave them with
  `propose_scenario`; `adds` is none when it adds none, and both are none for a scenario
  proposed before they were kept;
- `verdict`, a `ScenarioVerdictState(kind, words)`: the arbiter's latest verdict acted on,
  `code`, `scenario` or `unclear` (`ScenarioVerdictName`, as `CODE_VERDICT`, `SCENARIO_VERDICT`
  and `UNCLEAR_VERDICT`), in its words, which were checked not to repeat the test's files or
  output; none since it last passed or was edited;
- `stopped`, why Orbit stopped working on it, a short sentence for people such as `Orbit stopped
  fixing it after 3 fixes.` or `No coder is enabled to fix it.`, set where the caps' and missing
  roles' notices are published; none since it last passed, was edited or had a task queued for
  it (see [The arbiter](../verification/scenarios.md#the-arbiter));
- `fix_attempts`, the fixes it has taken, and `fix_limit`, the fixes it may take, the
  `fallback_fixes` setting; `write_attempts`, the writes it has taken, and `write_limit`, the
  writes it may take before Orbit stops repairing it, 3 (`MAX_WRITE_ATTEMPTS`);
- `approved_by`, who approved it, `owner` or `standing` (`ScenarioApprover`, as
  `OWNER_APPROVAL` and `STANDING_APPROVAL`), none while it's a draft and for one approved before
  this was kept (see [Approving titles](#approving-titles)).

`written`, `unrecorded`, `blocked_by`, `without`, `adds`, `verdict`, `stopped`, `fix_attempts`,
`fix_limit`, `write_attempts`, `write_limit` and `approved_by` came within version 7, each none by default, so
an older frontend ignores them and an older orbit's events read as none (see
[Compatibility](compatibility.md)).

The author, approval, status, unrecorded reason, verdict kind and approver are open sets, plain strings with their known values as constants in
`orbit.protocol` (`PLANNER_SCENARIO_AUTHOR`, `DRAFT_SCENARIO`, `WAITING_SCENARIO`, `CODE_VERDICT` and the
rest), so a newer peer may add a value without breaking an older one. Those constants own the
values: the domain's `ScenarioApproval`, `ScenarioStatus` and `ArbiterVerdict` compare and
default with them, and a test fails when any of those types' values differ from them. A scenario's files, its
command and its last run's output are never in the event, nor in any other protocol model but
the `HiddenTest` of a `ScenarioShown` the owner asked for (see
[Showing a scenario](#showing-a-scenario)): `describe_scenario`
(`orbit.agent.domain.scenarios`) builds the event field by field from the scenario.

A `Snapshot`'s `scenarios` are the session's scenarios, oldest first, each as `ScenarioChanged`
has it: the open session's as `Scenarios` holds them, and a saved session's read-only view's
read from the store, none when they can't be read. They're empty by default, for an older peer.

A scenario's title waits for the owner's approval while its `approval` is `draft` and its
`status` isn't `retired`. Every frontend shares that rule, written once as
`is_waiting_for_approval(approval, status)` in `orbit.protocol.scenarios`, with its cases in
`web/src/link/scenarios.cases.json`; the driving-orbit skill's driver asks it, and the web app
mirrors it as `isWaitingForApproval` in `web/src/link/scenarios.ts`, whose table test reads the
same cases, so a change to the rule and its cases fails the web tests until the mirror follows.
That module is also the web app's one owner of the scenario values, exporting every approval and
status constant `orbit.protocol` has, which its view and Flow's scenario gate compare with; the
cases file's `values` hold them, a Python test ties them to `orbit.protocol`'s constants and a
web test to the module's exports, so a value renamed on one side fails the tests until the other
follows. Among them is `STUCK_RUNS` (3), how many runs in a row without a result make a scenario
stuck, written once in `orbit.protocol.scenarios`, which auto's stuck rule reads, and mirrored
as the web app's `STUCK_RUNS`.

The kinds of step a scenario's history holds (`ScenarioStepKind`: `PROPOSED_STEP`,
`EDITED_STEP`, `APPROVED_STEP`, `WRITTEN_STEP`, `RAN_STEP`, `JUDGED_STEP`, `ASKED_STEP`,
`ANSWERED_STEP`, `FIX_QUEUED_STEP`, `REWRITE_QUEUED_STEP`, `STOPPED_STEP` and `RETIRED_STEP`) and
a run's results (`ScenarioRunResultName`: `PASSED_RESULT`, `FAILED_RESULT` and
`UNRECORDED_RESULT`) are open sets whose values are constants in `orbit.protocol.scenarios`;
`ScenarioShown` carries a history (see [Showing a scenario](#showing-a-scenario) and
[History](../verification/scenarios.md#history)).

A scenario goes by `S` and its decimal id, such as `S12`, in the scenarios panel, Flow's Trace,
the `scenarios` set's step names and orbit's messages. That name is written once too:
`SCENARIO_PREFIX` and `name_scenario` in `orbit.protocol.scenarios`, with `parse_scenario_name`
giving back the id of a name and refusing one without the prefix or with digits that aren't
ASCII. The web app mirrors them as `SCENARIO_PREFIX` and `nameScenario` in
`web/src/link/scenarios.ts`, which its scenario rows and Flow's Trace cell label with; the cases
file's `names` hold a few ids and their names, read by both sides' tests.

## When it goes out

`Scenarios` (`orbit.agent.application.scenarios`) owns the state of the open session's
scenarios, never their files or command, read from the store as the session opens, at start and on every switch, and again when this orbit takes
ownership. Those read at start and on taking ownership are each published once read, since a
frontend may have attached before the read; a switch's snapshot already carries them. Each
scenario added, and each change a Domain transition makes to one, is saved first, then held,
then published once, to the connections of the workspace, and logged in the session; a change refused, or one that leaves
the scenario as it was, publishes nothing, and a failed save raises, leaving the scenarios held
and the frontends as they were. Changes are made one at a time, each to the scenario as the last
left it; a scenarios run's results are saved together, then each changed scenario is published
once. A change to the board's tasks publishes again, saving nothing, each scenario needing a task
it changed or removed whose `blocked_by` changes with it, and no other. A scenario proposed while the session keeps 300 that aren't retired is refused, adding
and publishing nothing. When the scenarios can't be read, it holds none, with an
`ErrorOccurred` coded `internal`: `The scenarios couldn't be read, so none are shown: <why>`.

The web app lists the scenarios on its Checks tab, with a way to approve each draft's title and
to answer each question (see [The web app's panels](../web/panels.md#scenarios)); `orbit
overview` accepts the event and ignores it for now; the driving-orbit skill's driver lists a
draft's title and a question as waiting for the owner (see
[Driving orbit from an assistant](../serving/driving-skill.md)).

## Approving titles

`ApproveScenarios(scenario_ids, standing=False)` approves the one-line titles of the open session's scenarios
named, at least one, each from 1; a title counts once it's approved. It's one command for many
ids so that one action can approve all the planner's lines. `standing`, left out while false,
says the titles are approved under the owner's standing permission rather than by the owner
themselves: Orbit sees the same command either way, so the frontend approving for them marks it,
as the driving-orbit skill's `drive decide WS scenario <id> allow --standing` does. Each title
approved keeps who approved it as `approved_by`, `standing` with the flag and `owner` without
(`name_approver` in `orbit.agent.domain.scenarios`), saved with the scenario and sent on its
`ScenarioChanged`, with an `approved` step in its history, its words `owner` or `standing`; an
edit that makes it a draft again clears it. It's refused as other board
commands are: by a read-only view of a saved session (`not_active`) and while storage is halted.
It's refused whole, changing nothing, coded `invalid`, when any id isn't one of the session's
scenarios (`No scenario S<id>.`) or is retired (`Scenario S<id> is retired.`), as
`check_approval` (`orbit.agent.domain.scenarios`) decides. Otherwise each draft is approved in
turn through `Scenarios.change` with `approve_line`, which approves it as `approve_draft` does
and decides in the same save whether it's late for a scenario writer (see
[The scenario writer](../verification/scenarios.md#the-scenario-writer)), saved and published
as a `ScenarioChanged`; one already approved is left as it is, its `approved_by` too,
publishing nothing, and the command is accepted once. Approving changes only the approval, who
approved it and that unpublished listing, never the status, attempts, files or command.
A draft approved while `failing` queues the arbiter to judge it (see
[The arbiter](../verification/scenarios.md#the-arbiter)).
When a save fails partway, the scenarios approved before it stay approved and the command is
refused with the store's error, coded `internal`, so a retry approves the rest.

## Retiring scenarios

`RetireScenarios(scenario_ids)` retires the open session's scenarios named, at least one, each
from 1, so they no longer count or run; a retired scenario never comes back. Only the owner
retires one: no agent tool does. It's refused as other board commands are: by a read-only view
(`not_active`) and while storage is halted. It's refused whole, changing nothing, coded
`invalid`, when any id isn't one of the session's scenarios (`No scenario S<id>.`) or is already
retired (`Scenario S<id> is retired.`), as `check_retirement` (`orbit.agent.domain.scenarios`)
decides. Otherwise each is retired in turn through `Scenarios.change` with `retire_scenario`,
saved, with a `retired` step in its history, and published as a `ScenarioChanged` with the
status `retired` and no question, and the command is accepted once. What waited on each is settled then (see
[Retiring](../verification/scenarios.md#retiring)). When a save fails partway, the scenarios
retired before it stay retired and the command is refused with the store's error, coded
`internal`; a retry naming those again is refused, so it names the rest. Its span's
`orbit.decision` is `retired`. The web app has no button for it yet; the driving-orbit skill's
`drive retire WS SCENARIO` sends it (see
[Driving orbit from an assistant](../serving/driving-skill.md)).

## Answering questions

When the plan's requirement is unclear, the arbiter's verdict is a question, and the scenario
waits, `disputed`, its `ScenarioChanged` carrying the `question` (see
[The arbiter](../verification/scenarios.md#the-arbiter)). `AnswerScenario(scenario_id, answer)`
answers it: `answer` is the owner's text, from 1 to 2000 characters
(`MAX_SCENARIO_ANSWER_CHARACTERS` in `orbit.protocol.commands`, mirrored as the web app's
`MAX_ANSWER_CHARACTERS` and tied to it through the cases file's `values`), checked by the model.
It's refused as other board commands are: by a read-only view (`not_active`) and while storage is
halted, and while the arbiter role is disabled (`not_configured`) or its work refused. It's
refused coded `invalid`, changing nothing, for an unknown scenario (`No scenario S<id>.`), a retired one
(`Scenario S<id> is retired.`) or one with no question waiting (`Scenario S<id> has no question
waiting.`). Otherwise the scenario turns `failing` with no question, saved with an `answered`
step holding the answer in its history, published as a `ScenarioChanged`, and an arbiter's task is queued to judge it again with the answer. A save that
fails refuses it coded `internal`, the question still waiting and no arbiter queued. Its span's
`orbit.decision` is `answered`.

## Showing a scenario

`ShowScenario(scenario_id, test=False)` asks for one scenario of the session the connection
views, and is answered to that connection alone with `ScenarioShown(scenario_id, interface,
history, test)`: the `interface` its test drives and its `history`, newest first, each step a
`ScenarioStepState(at, kind, task_id, words, count, result)` as
[History](../verification/scenarios.md#history) keeps it. With `test`, `test` is a
`HiddenTest(files, command, last_output)`: its files by their paths inside the hidden folder,
the command that runs them and the trimmed output of its last step that failed or couldn't
start, none once it passes, as saved; never the seed that step was given. Without it, `test` is
none and the store's files aren't read at all, only the scenario's state and history.
`ScenarioShown` is one of `CONNECTION_EVENTS`, so, as `ReportShown` is, it reaches the asking
connection alone and is never logged nor recorded as telemetry; the command's record holds only
the id and the flag, and its span `orbit.scenario.id`. It's how the owner's frontend asks for a
hidden test: no agent tool sends it, and the driving-orbit skill's driver doesn't.

`Scenarios.show` answers it, with `show_scenario` (`orbit.agent.domain.scenario_history`)
building the event: the open session's scenario as `Scenarios` holds it, and in a read-only view
of a saved session that session's, read from the store by its id, since `ShowScenario` is one of
the commands a view lets through (see [Read-only views](read-only-views.md)). A retired scenario
is shown too. It's refused coded `invalid`, sending nothing, for an id the session hasn't (`No
scenario S<id>.`), another session's included, and coded `internal` when the store can't read
the scenario, its history or its test (`Orbit couldn't read S<id>: <why>`); it's refused while
storage is halted, as every command but `ResumeStorage` is. The web app doesn't send it yet.

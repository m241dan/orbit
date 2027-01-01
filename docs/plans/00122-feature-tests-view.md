---
type: plan
title: Tests view requirements
status: in-progress
date: 2027-01-01
---

# Tests view requirements

The decisions for a Tests view in the web app, from the owner's approved design "A Tests view" (`.orbit/uploads/2027-01-01-tests-view.md`, rechecked against main at `1dd9601eb`), and the plan that builds it in four phases. This record stands without that upload.

## Goal

Give the web app one place that shows every hidden scenario and every finding a prover worked on: what it checks, where it stands, which agent has it now, and whether it needs the owner. Today a scenario is a cut-off title on the Checks tab with a raw status word beside it, and a prover's row on Reviews says only `prover`.

## Definition of done

1. The top bar has a third view, Tests, with two lists: Hidden scenarios and Proofs. It matches the mockups in `design/tests-view/mockups/` in both themes at 1440×900.
2. Every scenario that isn't retired shows its whole title and one plain status from the status table below. While it's failing, its row says who has it, or that nobody does and why.
3. A scenario that keeps running without a result, or needs a task that ended without landing, says it's stuck, why and since when. It never just reads as passing or waiting.
4. A scenario waiting for approval shows its sentence, what goes wrong without it, and whether it adds something the owner's design doesn't say, all without a click or a hover.
5. Selecting a scenario shows its history, each step with its time and its task. The history survives a restart.
6. Selecting a proven finding shows the proof's files, its command and the failing output. An unproven one shows why.
7. Each running scenario writer, arbiter and prover shows what it's working on, its last progress note and how long it has run.
8. What this plan adds sends a hidden test's code only in reply to the owner asking for it. A test shows its new fields, history and notes carry none of it in any event, snapshot, log, span or prompt. The scenario writer's and arbiter's own conversations, which already show it, don't count.
9. The protocol stays at version 7 (`PROTOCOL_VERSION`), and sessions and stores from before each step still open with all their data.

## Decisions

### Where and what (behaviour)

1. A third centre view, `Conversation · Flow · Tests` (over a bigger card on Checks: that panel is 360px wide, which is why titles are cut).
2. Two lists in the one view, Hidden scenarios and Proofs (over one list: a scenario and a finding have different lives, but one agents-at-work strip and one detail panel serve both).
3. The Checks card's scenario rows become two lines: the counts, and `Open Tests` (over keeping approval there: approving moves to Tests, so there's one place to do it).
4. The owner can see a hidden test's code, behind `Show the hidden test`, for the owner only, asked for when pressed and forgotten when the panel closes (over never: it already shows in the scenario writer's own conversation to the owner; coders still never see it).
5. The agent proposing a scenario says whether it adds a rule the owner's design doesn't state, in a new `adds` line. Assumption: honest but can be wrong, so the label `Not in your design` only draws the eye and approves nothing (over Orbit deciding: it can't read the design's intent).
6. Titles that only repeat the design still need approval, as today (over auto-approving: a separate choice; this plan gives it the label it would need).
7. History keeps the newest 100 steps of each scenario; a run with the same result as the last step updates that step's time and count (over keeping all: 300 scenarios would grow without bound).
8. A proof's hidden variant is never shown, only that there is one (over showing it: the proof beside it shows the same bug).
9. Flow keeps its Prove and Scenarios stages; only its links change: selecting a scenario there opens it in Tests (over moving scenarios out of Flow).
10. `alt+v` steps through the three views. In Tests, `1` and `2` pick the list, `j`/`k` move, `enter` opens and `esc` closes. None of them approves anything (over a key to approve: approving stays a deliberate click).
11. A scenario is stuck after 3 runs in a row that gave no result (`STUCK_RUNS`), or once a task it needs ends without landing. Assumption: 3 tells a stuck one from a slow one; a first failure waiting for its second run is normal, and counts as one (over 1: a confirmation would read as stuck).
12. It shows who approved a scenario: `You approved it`, or `Approved for you` when Claude used the owner's standing permission. Assumption: Claude marks those itself with a `standing` flag, since Orbit sees the same command either way; approvals from before this can't be told apart and show neither (over guessing from timing).
13. The owner can retire a replaced scenario with `Retire` in its detail panel, after a confirmation, since it can't be undone (over leaving it to the driver's `drive retire`: the web app would list it failing or stuck for good).

### Status (behaviour)

14. The web app works out each scenario's status from the scenario and the tasks that name it; the first row that fits wins:

| Status | When | Group |
|---|---|---|
| Needs your answer | It has a question waiting | Needs you |
| Stopped | Orbit has given up on it (`stopped` is set), saying why | Needs you |
| Failing, Passing or Waiting, with Approve | It isn't approved. A failing one adds "Nobody is looking into this failure until you approve it." A stuck one says so too. | Needs you |
| Fix #47 running, or queued | A fix task for it isn't finished | Being sorted out |
| Test being written, or rewritten | A writer's task for it isn't finished | Being sorted out |
| Being judged | An arbiter's task for it isn't finished | Being sorted out |
| Stuck since 14:02 | Its last 3 or more runs gave no result, or a task it needs ended without landing; the row says which, and how many runs | Needs you |
| Failing, runs again at the next landing | It's failing and none of the above | Being sorted out |
| Being written | It has no test yet | Waiting |
| Waiting for #42 | A task it needs hasn't landed | Waiting |
| Waiting to run | Its test is written and its tasks have landed | Waiting |
| Passing | Its last run passed | Passing |

15. A row being sorted out draws its path: `Ready`, `Failed twice`, the verdict, `Fixing 1 of 3` or `Rewriting 2 of 3`, then `Passing`. A finding's path is `Reported`, `Proven by a test` or `Proven by a lint rule`, `Fixed`, then `Checked`, meaning the lens that raised it agreed.
16. Each mark has its own shape and word as well as its colour. Group heads count their rows, empty groups are left out, and Passing shows three rows until it's opened.
17. Groups in order: Needs you, Being sorted out, Waiting, Passing.

### Edge cases

18. A scenario from before this lands shows its title, sentence and status, with no `Without it:` line or label; its history starts at its next change, and the panel says so.
19. Two tasks naming the same scenario: the status table's order decides; the history shows both.
20. A task behind a history step that was removed: the step stays, without a link.
21. Approving while the page is behind: Orbit's reply decides, as today; the row changes only when Orbit says so.
22. A session with 300 scenarios (`MAX_LIVE_SCENARIOS`): the list draws the open groups only; a web benchmark with 300 scenarios and 100 steps each covers the list and one detail panel.

### What the backend keeps and sends (data)

23. `propose_scenario` gains `without`, one line on what goes wrong if the behaviour doesn't hold (required, at most 200 characters), and `adds`, one line naming the rule the owner's design doesn't state (optional, at most 200). Both are kept with the scenario and sent on `ScenarioChanged`. The planner's and scenario writer's instructions say how, with the example: without "someone types 10,000 hours and one test runs for over a year", adds "a limit of one week"; like the sentence, never a value or a step from the test.
24. `TaskState.scenarios`, the ids of the scenarios a task works on: set on a scenario writer's task (a phase's, one for late lines, a repair, one started from a proof) as it's queued with the lines it lists, with each scenario it then proposes added, and on arbiter and fix tasks as they're queued. `TaskState.proves`, a `ProvedFinding(task, finding)`, on a prover's task: the lens task and the finding's id. The web app reads these, never a title. `scenario_judging` and `scenario_writing` find such tasks by the field; the title and `is_listing_line` rules stay only for tasks saved before it.
25. Each scenario keeps its latest `verdict` (`code`, `scenario` or `unclear`, with the arbiter's words, already checked not to quote the test) and `stopped`, the reason, set where the caps' and missing-role notices are published. Both clear once it passes or is edited, and `stopped` also when a new task for it is queued. `ScenarioChanged` sends both, with `fix_attempts`, `fix_limit` (the `fallback_fixes` setting), `write_attempts` and `write_limit` (`MAX_WRITE_ATTEMPTS`).
26. A `scenario_history` table per workspace: the scenario, the time, the kind of step, the task if any, its words, and a count. Kinds: `proposed`, `edited`, `approved`, `written`, `ran` (with its result, `passed`, `failed` or `unrecorded`), `judged`, `asked`, `answered`, `fix_queued`, `rewrite_queued`, `stopped`, `retired`. A step is saved in the same write as the change it records; the newest 100 per scenario are kept; a run repeating the last step's result updates that step's time and count. It goes with its session or workspace when those are deleted. It never stores a test's files, seed or output.
27. `ScenarioChanged` gains `written`, whether its test is saved; `unrecorded`, an `UnrecordedRuns(count, since, reason)`: how many runs in a row gave no result, since when, and the last one's reason; and `blocked_by`, a needed task that ended without landing. A run counts whenever it records neither a pass nor a failure: a first failure still to be confirmed, a changed version, a failed save, or a step killed, unprepared or unable to start. A run still waiting its turn or for memory doesn't count. The count is kept with the scenario, so a restart doesn't clear it, and clears when a result is recorded or the test is rewritten or edited. `blocked_by` is worked out by one Domain rule beside `find_ready_scenarios`, using that rule's idea of landed, and the scenario is sent again when it changes.
28. Auto mode and Tests share the stuck rule: `find_stuck_scenarios` reads the kept count (at `STUCK_RUNS`, with nothing pursuing the scenario) and the same blocked-by rule, replacing the in-memory `UnfinishedRuns`. So auto isn't left waiting on a killed or unprepared run that nothing would fire again, a run leaving a scenario killed or unprepared below `STUCK_RUNS` fires one more run for it, as a confirmation does (decided for you).
29. `ApproveScenarios` gains an optional `standing` flag. The driving-orbit skill's driver sets it with `drive decide WS scenario <id> allow --standing`, and its `SKILL.md` says to use it when approving under the owner's standing permission, never when the owner approved that title themselves. It's kept with the scenario as `approved_by` (`owner` or `standing`, none for approvals from before), sent on `ScenarioChanged` and recorded in the history's `approved` step.
30. `ShowScenario(scenario_id, test=False)`, answered with `ScenarioShown` to the connection that asked alone and never logged, as `ShowReport` is: the scenario's interface and history, and with `test=True` its files, command and last output (never its seed). It works in a read-only view of a saved session. It's left out of the driving-orbit skill. `docs/habitats/separation.md` and `docs/verification/scenarios.md` change to say the files go to the owner on request.
31. `FindingState` gains `proof_kind` (`test` or `rule`) and `proof_reason`, why it's unproven, cut to 200 characters. A `finding_details` table per workspace keeps each finding's body and proof note by review and finding, since reviews forget them once over. `ShowFinding(task_id, finding)`, answered with `FindingShown` as `ShowScenario` is, gives the body, the note, the proof's files, command, failing output, state and spec path from `finding_proofs`, and whether it has a hidden variant, never the variant's files.
32. `RunningAgent` gains `note`, from its last `ProgressNoted`, and `started_at`, so a page opened later shows both; an agent whose run carries on in a new container keeps both, as it keeps its `agent_id`.
33. Every addition is an optional field, a new table or a new message within version 7, so older apps ignore it; each change to the saved session record bumps `FORMAT_VERSION` with a fixture, and each store change is a new migration, so older sessions and stores open with all their data.

### Web (behaviour and wording)

34. Tests is in every session, with a sentence on what will appear there when it has nothing yet. Below 1100px wide the detail opens as the right panel's drawer does.
35. A row waiting for approval shows its title, sentence, `Without it:` line and a `Not in your design` label when `adds` is set, which its tooltip words. Others show the title, the status, the path and, after a verdict, what the arbiter found. One approved under standing permission is labelled `Approved for you`. A question shows with its answer box in the row. The mockups draw neither that label nor a stuck row; they're drawn like the labels and rows beside them.
36. `Approve` on each row and `Approve all` on the group, which first lists the titles that add something in a short confirmation when there are any. Under the group's head: "You agree Orbit must behave this way. If it fails, Orbit works out why and fixes it, and the goal stays open until it passes."
37. A `Working now` strip above each list with each running scenario writer and arbiter (Hidden scenarios) or prover and coder fixing a proven finding (Proofs): its role, what it's on, its last note and its clock; clicking one opens its conversation; hidden while none runs.
38. The detail panel replaces the right panel, as the inspector does: the sentence, what goes wrong without it, the history newest first with links to tasks, what happens next in one or two sentences, and the tries used; `Show the hidden test` as in 4; `Retire` as in 13, confirming "Orbit stops running this scenario, and it no longer keeps a goal open. Judging and fix tasks still waiting for it are cancelled. This can't be undone." and sending `RetireScenarios`. A retired scenario leaves the list and its counts; its history is kept.
39. The Proofs list shows findings a prover worked on or is queued for, grouped by review, newest first, each with its lens, whether it blocks, its status and its path; an unproven one shows the reason. Findings no prover took stay on Reviews only. A finding's detail shows its words, how Orbit confirmed the proof, its files, command and failing output, its spec-folder path, whether it has a hidden variant, and its history from its tasks' times.
40. Prover rows on Reviews are titled with their finding, `Prover · F2 Two rounds can start at once`, and open it in Tests.
41. `Tests` on the switch shows how many scenarios need the owner, nothing when none do. The Work tab leaves the scenario writer's and arbiter's tasks out of its list, count and pipeline row; a scenario fix task stays on Work, linking to its scenario. Selecting a scenario in Trace, or a line held at Scenarios in Metro or Orbital, opens it in Tests, or the list when a task has several.

### Decided for you

42. The status, groups and paths are plain functions in `web/src/view/`, with a table test covering every status row (over computing them in components).
43. `STUCK_RUNS` (3) is written once in `orbit.protocol.scenarios` and mirrored by `web/src/link/scenarios.ts` through `scenarios.cases.json`'s `values`.
44. `stopped` is set only where a notice is published today (the arbiters' cap, the fixes' cap, no coder enabled, no writer enabled for a dispute, the repairs' cap); a run that can't start with no writer publishes no notice, so it becomes stuck after `STUCK_RUNS` runs instead.
45. `blocked_by` counts a need as ended without landing when it's still on the board, its status is final and it has no landed work (`has_landed_work`); auto's "covers a task that didn't land" reason uses the same rule.

## Declared interface

Orbit comes up as a started `ControlPlane` over the workspace host, with a proven habitat:

- `session_for(*scripts, reviewers=(), usage=None, **options) -> tuple[WorkspaceHost, FakeHost, ScriptedLauncher]` (`tests/agent_fakes.py`) builds the workspace host, its agents playing `scripts` (JSON scenarios for the stand-in `claude`, `tests/fake_claude.py`), on the habitat path with a proven habitat kept in its store, from `prove_habitat(workspace_id, config, files) -> HabitatRecord` (`tests/habitat_path.py`).
- `served(host, usage=None, parts=None) -> ControlPlane` (`tests/agent_fakes.py`) puts the control plane around that host; `await plane.start()` opens its sessions before any command, and `await plane.close()` brings it down. Starting a second control plane over the same store after closing the first is a restart.
- `greet(session)`, `send(session, command)` and `payloads(session)` (`tests/agent_fakes.py`) attach a frontend, send it commands and read the events it gets.

What scenarios call:

- The MCP tool `propose_scenario(title, sentence, needs, interface, without, adds=None)`, from the planner or the scenario writer.
- Commands: `ApproveScenarios(scenario_ids, standing=False)`, `RetireScenarios(scenario_ids)`, `ShowScenario(scenario_id, test=False)`, `ShowFinding(task_id, finding)`, and the existing `ActivateSession`, `NewSession`, `Attach`.
- Events: `ScenarioChanged` with `without`, `adds`, `verdict`, `stopped`, `fix_attempts`, `fix_limit`, `write_attempts`, `write_limit`, `written`, `unrecorded`, `blocked_by`, `approved_by`; `ScenarioShown(scenario_id, interface, history, test)`; `FindingShown`; `TaskState.scenarios` and `TaskState.proves`; `FindingState.proof_kind` and `proof_reason`; the `Snapshot`'s `agents`, each `RunningAgent` with `note` and `started_at`; `ProgressNoted`.

## Scenarios

- **A proposed scenario carries why it matters**: Given a session with a task on the board, When the planner proposes a scenario with a without line and an adds line, Then the ScenarioChanged frontends get carries both lines as given.
- **An approval under standing permission is told apart**: Given two draft scenarios, When the owner approves one with ApproveScenarios marked standing and the other without it, Then the first's ScenarioChanged says it was approved under standing permission and the second's that the owner approved it.
- **Showing a scenario answers only the asker**: Given two frontends attached to a session with a proposed and approved scenario, When one sends ShowScenario for it, Then only that frontend gets ScenarioShown, holding the scenario's interface and its proposed and approved steps and no test.
- **A scenario's history survives a restart**: Given a scenario that was proposed and approved, When the control plane is closed and started again over the same store, Then ShowScenario still shows both steps with their times.
- **The hidden test is shown only on request**: Given a scenario whose test the scenario writer saved, When the owner sends ShowScenario with test set, Then ScenarioShown holds its files and command, and no ScenarioChanged or Snapshot holds them.
- **A saved session's scenario can be shown**: Given a saved session that isn't the workspace's open one, When a frontend viewing it sends ShowScenario for one of its scenarios, Then it gets ScenarioShown for that scenario.
- **A needed task ending without landing blocks its scenario**: Given a scenario needing a task, When that task gives up, Then the scenario's next ScenarioChanged names that task as blocked_by.
- **A running agent's last note reaches a late frontend**: Given an agent working on a task that has reported progress, When a frontend attaches, Then the Snapshot's running agent carries that note and when it started.

## How it will be built

Phase 1, keep and send what the view needs (backend):

1. Write this record.
2. Count runs without a result and say what blocks a scenario: `Scenario.unrecorded` (`UnrecordedRuns`), `find_blocking_need`, `STUCK_RUNS`, the `written`, `unrecorded` and `blocked_by` fields, and auto's shared stuck rule replacing `UnfinishedRuns`.
3. Say why a scenario matters: `without` and `adds` from `propose_scenario` to `ScenarioChanged`, with the planner's and writer's instructions.
4. Link tasks to their scenarios and findings: `TaskState.scenarios` and `TaskState.proves` (`ProvedFinding`), and the judging and writing rules moved to them.
5. Keep the last verdict and why Orbit stopped: `Scenario.verdict` (`ScenarioVerdict`), `Scenario.stopped`, and the attempts and limits on `ScenarioChanged`.
6. Say who approved a scenario: `ApproveScenarios.standing`, `Scenario.approved_by`, the driver's `--standing`.
7. Keep each scenario's history: the `scenario_history` table and `ScenarioStep`, recorded by every transition and queueing.
8. Show one scenario: `ShowScenario` and `ScenarioShown`.
9. Keep and show what a prover found: `FindingState.proof_kind` and `proof_reason`, the `finding_details` table, `ShowFinding` and `FindingShown`.
10. Keep each agent's last note: `RunningAgent.note` and `started_at`.

Phase 2, Tests with hidden scenarios (web): the `tests` centre view and its keys; the status, group and path functions; the scenario list with approving; the Working now strip; the detail panel with the hidden test and retiring.

Phase 3, Tests with proofs (web): the findings list, the finding's detail, the Working now strip for proofs, and prover rows on Reviews.

Phase 4, lead people there (web): the count on the switch, the Checks card's counts and `Open Tests`, the Work tab leaving out writer and arbiter tasks, Flow's links into Tests, `docs/web/tests-view.md` and the web concepts brought up to date; this record's status set to done.

## Out of scope

- Approving titles automatically when they only repeat an approved design.
- The terminal app (`orbit-tui`).
- Scenarios across several sessions or projects in one list.
- Editing a scenario from the web app.
- Charts of pass rates over time.

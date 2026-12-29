---
type: plan
title: Hidden scenarios requirements
status: done
date: 2026-12-27
---

# Hidden scenarios requirements

The decisions for hidden scenarios: component-level behaviour tests that a separate role writes from the plan's requirements, and that coders must pass without seeing anything but each scenario's one-line Given/When/Then sentence. The design was given by the owner as `.orbit/uploads/2026-12-27-hidden-scenarios.md` (checked against main at fa5bd527); every decision it makes is recorded here in full, so this record stands without it.

## Goal

Give Orbit an oracle the coder didn't write and can't reach. The task checks stay visible and runnable, so coders can still succeed; hidden scenarios judge the work; a failing scenario comes back as a fix task worded by behaviour, never by assertion; lens reviews carry on for everything scenarios don't cover.

## Definition of done

- The eleven steps under **How it will be built** have landed, each with its tests and its concepts, and every check passes after each.
- Sessions and stores written by the version before each step still open with all their data.
- `PROTOCOL_VERSION` is raised only where Orbit's protocol rules require it; additions need no new version.
- Orbit's own `.orbit/config.toml` turns on nothing new beyond what the design makes the default.
- No scenario's files, values or output are in git, a plan record, a report, a finding, a prompt or a log; tests use made-up scenarios.

## What is hidden

1. Only component-level behaviour scenarios are hidden; the task checks stay visible and runnable (over hiding every check: success drops; over hiding none: the coder judges itself).
2. Share the sentence, hide the examples: a scenario's Given/When/Then line is in the plan record and in the Done part of the tasks that deliver it; its step code, fixtures and values stay hidden (over hiding the sentence too: fully hidden tests force over-specific instructions).
3. Example values are drawn fresh on each run where the scenario allows (over fixed values, which repeated runs let a coder fit).
4. The visible tier is protected too: Orbit flags a change that deletes a test, adds a skip or removes an assertion, for the tests lens. Files the project's `[[verification.test_paths]]` globs match count as tests; a project that lists none gets no flag. Tests in the spec folder are left out, since Orbit already refuses a coder's changes to them (over flagging every file: noise; over no flag: weakening goes unnoticed).

## Who writes scenarios

5. A separate role, `scenario-writer`, writes the tests while the coders work (over the planner or the coder writing them). The planner writes the Given/When/Then lines itself and doesn't consult the writer, so planning and coding never wait for it.
6. The writer works from the requirements and lines in the plan record, not from task prompts (over reading the tasks, which would copy the planner's reading of the goal). It may add cases the planner missed, each with its own title and line, needing approval like the others.
7. The owner approves each scenario's one-line title before it counts. The planner's lines are listed with the plan, where one action approves them all; the writer's extra cases are listed as they come (over unreviewed hidden tests). Nothing waits for approval: an unapproved scenario still runs and its result is shown, but its failure queues no fix and doesn't hold the goal open. Approving it later makes its last result count.
8. Scenarios bind only to the public interface the plan declares: commands, events, CLI and signatures. A task that changes a declared interface says so when it completes, and the writer is told before the next run.
9. Scenarios are plain tests whose docstring is the sentence (over Gherkin files with a step library: a new dependency).
10. The writer runs on the same model as the planner and coder by default; it's a role setting, so it can be changed (over a second runtime to keep working).
11. The coder is told, in one sentence, that hidden scenarios exist (its Done part already implies it).

## When they run

12. Each scenario names the tasks it covers. It first runs once it's written and those tasks have landed, whichever comes last, always against the latest code (over gating every task while a component is half built, and over making coders wait for the tests).
13. When a phase's tasks are queued, Orbit also queues one scenario-writer task for the phase, with the plan's requirements and lines in its prompt. Coders never wait for it: their work lands on the normal checks, and the planner can plan the next phase.
14. Scenarios run where no coder can read them and return pass or fail per scenario plus a harness-error flag (over a hidden folder in the repository, which agents could read through git). In this version a scenario lives only in Orbit's store, also after the work passes it.
15. A hidden set's files are mounted only into the containers that run it, sealed as a proof's hidden variant is: no network, no test Podman and none of the run's variables. The project's setup command runs first, without the files. Every scenario in a run runs and gets its own result, where a set otherwise stops at its first failing step. A scenario that needs a network can't be hidden.
16. Coders go first when memory is short: the scenario writer, the arbiter and scenario runs start only when no coder on the machine is waiting for memory; one already running isn't stopped. Each holds the memory `[habitats] memory_mb` gives every run, so there's no new number. A container whose asker already holds memory still passes at once, and a pair's integration check, holding both containers' memory as one, waits as a coder does (over the first-come line every container waits in today).
17. A `scenario_slots` setting says how many scenario writers run at once, 1 by default, in a lane of their own so the writer never takes a coder's slot.
18. A failing hidden set holds no merges by default; it only reports. A project can set `holds_merges` on it once its rate of wrong scenarios is known.

## What a failure does

19. A failure is confirmed by a second run before anything is queued, so a flaky scenario queues nothing.
20. A confirmed failure of an approved scenario goes to an `arbiter`, a finding role that reads the scenario and a snapshot of the code and decides: the code is wrong (a fix task Orbit files itself from the verdict, worded by behaviour (over a finding through the merge pass: findings are read by other agents, such as the lessons writer, so a hidden scenario's details must never become one)), the scenario is wrong (a message to the scenario writer; the scenario is `disputed` until repaired) or the requirement is unclear (a question for the owner; the scenario waits).
21. A fix task carries the sentence and what was observed against what was expected, in prose; never assertions, step code, fixture data, example values or raw output.
22. A run that couldn't start (a step with no exit status) goes straight to the writer as a harness error; the arbiter sends a scenario that failed on an import or a signature back to its writer as a wrong scenario. No coder task is queued for either.
23. Fixes per scenario are capped by the `fallback_fixes` setting, 3 by default. Past the cap, or after three tries to write or repair a scenario, or while the arbiter waits for the owner's answer, the goal stops and the owner is told which behaviour still fails (over queuing fixes without end).
24. The fix is done when the scenario passes (over another review round to confirm it).
25. A failure of an unapproved scenario is only shown: it queues no fix and no arbiter. If its title is approved while its last run is a failure, the fix is queued then, as an ordinary task, even after the goal has ended; the goal isn't opened again.
26. Executable assertions only; no judge model scores runs. The experimenter doesn't help write scenarios at first.

## Hidden output

27. A check set can be `hidden = true`. A hidden set isn't listed by `get_task`, `run_check` refuses it, and its output is never quoted into a coder's prompt. As with a proof's hidden variant, its output stays out of the panel, notices, events, findings and spans; only the arbiter and the scenario writer are given it.
28. Orbit's own set named `scenarios` has its steps made from the store, so the trigger that runs it isn't refused in a project with no step in it, and a project can't use the name for a set of its own.
29. Hidden files never go in git, a plan record, a report, a finding or a prompt, since agents can read all of those; the scenario writer's report names its scenarios by title only. `docs/habitats/separation.md` gains a row for hidden scenarios.

## Store and states

30. A `scenarios` table per workspace holds each scenario's title, sentence, files, command, needed tasks, state and attempts. Stores written before it open with all their data.
31. A scenario's state is two fields, decided by Domain functions in orbit.agent.domain.scenarios: its approval, draft or approved, and its status, waiting, failing, passing, disputed or retired (over one field of seven states: an unapproved scenario still runs and shows its result, decision 7, so it can be draft and failing at once).
32. Scenario states and their changes reach frontends as protocol events, added without raising `PROTOCOL_VERSION` unless the protocol's rules call for it.
33. Scenario states and attempts survive a restart; a run cut short is queued again, as a set's run is.

## Goals and planning

34. The planner writes one Given/When/Then line per behaviour with its plan through `propose_scenario(title, sentence, needs, interface)`, which the writer also has; the writer alone has `save_scenario(id, files, command)`, `list_scenarios` and `read_scenario`. Plan records list the declared interface and each scenario's sentence, and tasks' Done parts cite the sentences they deliver.
35. At auto depth the planner calls `finish_goal` as today; Orbit then keeps the goal open until every approved scenario of it has run and passed, names them in its reply, and ends the goal without another planner turn. Waiting isn't a phase. If one covers a task that failed, the call is refused, so the planner deals with that task first. Unapproved scenarios hold nothing.
36. A task a scenario needs that's removed leaves it waiting on the rest, or retired if none deliver it. A plan change after approval has the writer edit or retire the scenarios it touches, their titles needing approval again. A later goal that changes a behaviour on purpose names the scenarios it changes, which are set to `waiting` until updated.
37. In a batch, scenarios run against the batch's branch, and a stage's or app's goal ends only once its approved ones pass; a lead planner can't finish while an app's goal is open. Scenarios cover one repository. A dropped batch retires its scenarios.
38. A usage limit or outage pauses the writer and the arbiter as other roles; scenario runs need no model and carry on. A project with no component boundary declares no interface and Orbit runs as today.
39. Title approval is in the web app (a scenarios list with titles and states, and a way to approve a draft; Flow gains a Hidden scenarios stage) and in the driving-orbit skill's `drive.py`: `show` and `watch` list a title waiting for approval as waiting for the owner, worded in `list_waiting` in `orbit.headless.drive_progress`, and `decide` passes on the answer. The terminal app can follow in its own repository.
40. A proof of a behavioural bug, a `finding_proofs` row of kind `test`, can start a hidden scenario with different values; its hidden variant is never copied into a line, a title or a prompt.
41. Telemetry records runs, pass rate, attempts, disputes and harness errors per scenario, in `orbit.tracing.names`.

## Decided for you

42. Phases follow the build order, one step per phase, each planned in detail once the one before has landed.
43. The weakened-test note (decision 4) is worked out when a batch review queues the tests lens, from the batch's landed commits, and goes into the same `{test_changes}` paragraph as the note on shared fixtures, rather than in the verifier as the design placed it. The tests lens is briefed only then, and the note on shared fixtures is already computed there from the same commits; working it out at verification would mean storing a result per task for a later review to read, for the same diff.
44. The note names files, not lines: per test file, it says the batch deleted tests (the file deleted, or more test definitions removed than added), added skips (an added line carries a skip or focus marker) or removed assertions (more assertion lines removed than added). The markers are a fixed list in Domain covering Python, JavaScript/TypeScript and C++ test frameworks. A heuristic flag for a reviewer to look at, not a refusal.
45. The arbiter shares the scenario lane, works in a throwaway copy without web access, and waits behind coders for memory.
46. Which first failures await confirmation is kept only in memory; after a restart, the next landing runs them again.
47. A scenario waiting on the owner's question is held as disputed until it's answered (`AnswerScenario`).
48. Each scenario step gets a fresh seed, `ORBIT_SCENARIO_SEED`, and a confirmation run reuses the seed it confirms.
49. A goal records every task it armed (`delivered`), which bumped the session format by one; auto stops with `scenarios_stuck` when an approved scenario of the goal can't get a result.
50. A landed task's `Interface changed:` lines dispute the scenarios that need it and send each to its writer before it runs again.
51. A confirmed test proof starts a scenario only in a session that already has scenarios.

## How it will be built

1. Record the plan: this file, its index line and a log line.
2. Step 1: flag weakened tests for the tests lens — a new Domain module `orbit.agent.domain.weakened_tests` with `find_weakened_tests` and `word_weakened_tests`, its note added to `{test_changes}`.
3. Step 2: `hidden = true` on check sets (`VerificationSet.hidden`, carried on `CheckSet`), hidden from `get_task`, refused by `run_check`, its output kept from coders, the panel, notices, events, findings and spans.
4. Step 3: mount a hidden set's files only into its own sealed containers, setup first without them, every scenario run with its own result.
5. Step 4: the `scenarios` table, the scenario states in `orbit.agent.domain.scenarios`, and their protocol events.
6. Step 5: the `scenario-writer` role, its tools and lane, queued beside each phase's tasks.
7. Step 6: the planner's scenario lines, sentences in plan records and Done parts, and title approval in the web app and `drive.py`.
8. Step 7: the `scenario-ready` guard, the `scenarios` trigger, and coders first in the memory line.
9. Step 8: the `arbiter` role, behaviour-worded fixes and the attempt cap.
10. Step 9: fresh example values on each run.
11. Step 10: at auto depth, goals held open until their approved scenarios pass.
12. Step 11: a behavioural proof starts a scenario, with different values; the last task sets this record's status to done.

## Out of scope

- Moving passed scenarios into the project's spec folder, or a separate repository for them (a later version).
- A judge model scoring runs (decision 26).
- Scenarios in the `orbit-tui` terminal app (its own repository).
- Separate memory sizes for agents and check containers (the later Habitats update).

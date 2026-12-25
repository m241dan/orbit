---
type: plan
title: Make check reuse happen requirements
status: in-progress
date: 2026-12-25
---

# Make check reuse happen requirements

The requirements and plan for phases 1 and 2 of the design "make check reuse happen" (`.orbit/uploads/2026-12-25-make-check-reuse-happen.md`, checked against `702af5aa`). Check reuse ([plan 00068](00068-feature-check-reuse.md)) shipped, but coders' passes were almost never reused, and verification recorded nothing about why.

## Goal

Make a coder's final passing checks get reused in normal work, so Orbit's own tasks stop paying for the unit tests twice, and make every claimed verification say why it did or didn't reuse, so the next miss is a line in the log, not a guess. The integrity rule of plan 00068 stands unchanged: a reused pass counts only when it equals the run verification would make now. `PROTOCOL_VERSION` stays 7 and the protocol doesn't change.

## Definition of done

- Every claim's verification records why it reused what it did: a reason on its span and in the conversation note, one of the reasons below.
- A coder that ends with `run_check` and no step, then calls `complete_task`, gets every picked step reused, even after earlier failures and fixes.
- That final pass runs exactly the steps verification would pick, in config order, with their configured commands.
- Every case plan 00068 says must run again still runs again, and its tests still pass.
- Every acceptance check below passes. (Owner-measured, after this plan: on Orbit itself at least half of a week's coder tasks that end in a passing verification reuse the unit tests step.)

## Reuse reasons (phase 1)

1. `count_reusable_steps` returns a `ReuseOutcome`: how many of the picked steps were reused, out of how many, and, when not all were, the `ReuseStop` saying why, a reason and a detail; over a bare count, which says nothing about a miss.
2. The reasons, in the order checked: `no_baseline` (the baseline wasn't taken, its scan failed, or the turn opened with another tool, named in the detail), `completion_not_seen` (the stream didn't report the `complete_task` start within `COMPLETION_WAIT`), `strays` (processes beyond the baseline, each command line in the detail), `foreign_in_flight` (a foreign call, named, was running), `window_empty` (a foreign call, named, came after the last check), then, for the first picked step not reused, named in the detail: `no_run`, `run_failed`, `command_changed`, `environment_changed`, `tree_changed` (the run changed the tree, or the tree changed since) or `out_of_order` (it ran before the step before it); over a single "not reused", which can't confirm or rule out any cause.
3. `RunWindow.find_reuse` returns the first three as a `ReuseStop`, not `None`; over keeping `None`, which loses the reason.
4. The reuse rule itself is unchanged: the outcome only explains what the rule already decides; over adjusting conditions now, which the owner decides from these reasons.
5. The runner's `processes` answer carries each process's command line, so `strays` can list them; over pids alone, which say nothing an owner can act on.

## Recording and showing it (phase 1)

6. `Verifier.check` records `orbit.verify.reuse` on the verification's span, the count when every picked step was reused and the reason otherwise, and `orbit.verify.reuse_detail`, the tool name, step name or process list; over a span event, which is harder to query.
7. The verification publishes one `Notice`, such as `Reused 0 of 3 checks: Bash ran after the last check` or `Reused 3 of 3 checks.`; over a new event, which would change the protocol.

## One call for the final pass (phase 2)

8. `run_check` with no step runs every step verification would pick for a claim made now, in config order, stopping at the first failure, and costs one run of `max_checks`; over per-step calls with a stronger brief, which leave ordering, budget and gaps for other calls to get wrong.
9. It picks with the same `Verifier` method `Verifier.check` uses: changed paths from the task's start tree, or its fix chain's, plus the fixed step.
10. Its reply lists each picked step as passed, failed (with its output, as a single run's reply gives it) or not run.
11. The window records it as one entry per step it ran, in order, each with its own run and trees, paired with the call's single stream start, so `count_reusable_steps` reuses them as it would separate calls.
12. `max_checks` stays 20; over raising it, as the final pass is one run.

## Brief (phase 2)

13. The brief's sentence about running the checks in the listed order becomes: run single checks while working, and end with `run_check` with no step as the last call before `complete_task`; orbit then reuses those passes.

## Read-only runtime tools (phase 2)

14. Each launcher names a fixed tuple of its built-in tools that can't write files or start processes, beside its `orbit_tools`: Claude's `Read`, `Grep`, `Glob` and the todo tools `TodoWrite`, `TaskCreate`, `TaskGet`, `TaskUpdate`, `TaskList`; Kiro's read and search tools by the names its stream reports. A call to one leaves the window as it is, as `get_task` does; Bash, Edit, Write, subagents and every other tool still clear it; over clearing on every runtime tool, which the window can't survive in practice.

## Decided for you

15. `window_empty` is the reason only when a foreign call cleared at least one check entry; a window that never held a check gives `no_run` for the first step; over `window_empty` for an agent that never ran a check, which would blame the wrong thing.
16. A step's reason is judged on its runs: `no_run` with none, `run_failed` with any failed run, else on its latest passed run, checking the command, then the environment, then the tree, then order; the first picked step whose only sound run started while a foreign call was in flight gives `foreign_in_flight` naming that call's tool; over a reason per run, which can disagree.
17. A failed scan at `complete_task`, after the baseline was taken, gives `no_baseline` with the detail `the process scan failed`; over a reason of its own, which the design doesn't list.
18. The process's command line rides on `ProcessIdentity` as a field left out of equality and hashing, so identity stays pid and start time; the wire's `command` defaults to empty so an older runner's answer still reads, and a process whose command line is empty, such as a kernel thread, gives its stat name; over a separate scan type, which every scan user would have to change.
19. The detail lists at most 5 processes, each command line cut to 80 characters, then `and N more`; over the full list, which could flood the note and span.
20. Only a claimed verification (one answering `complete_task`) that isn't skipped records a reason and publishes the Notice; a verification after the agent exits without claiming, the recheck before landing and named sets don't; over noting every verification, which for those would always say the same.
21. Wording: `Reused <k> of <n> checks` (`check` when n is 1), then `.` when all were reused, else `: ` and the reason's phrase: `the turn opened with <tool>, before orbit noted its processes` (or `orbit couldn't note the turn's processes`), `the complete_task call wasn't reported within 5 seconds`, `processes were left running: <list>`, `<tool> was still running`, `<tool> ran after the last check`, `<step> wasn't run with run_check`, `<step> failed when last run`, `<step> ran a command other than the configured one`, `<step> ran in another environment`, `the files changed since <step> ran`, `<step> ran before the step before it`.
22. The no-step pass runs each step through the same single-step path, each holding a check slot as it runs; a `step` argument that's empty counts as no step; when verification would pick no step, the reply says none is needed and the call still costs its one run, as a "not needed" answer does.
23. Kiro's read-only tuple holds both its 2.x and 3.x names: `read`, `fs_read`, `glob`, `grep`, `read_file`, `list_directory`, `file_search`, `grep_search`.
24. A read-only tool as a turn's first call still leaves the turn unscanned, as the design's decision 7 keeps that rule until it's measured.
25. The fix prompt's "Run that step with run_check once you've fixed it" also asks for the final no-step `run_check` before `complete_task`, so a fix turn ends the way the brief says.

## How it will be built

1. Write this record.
2. Carry each process's command line through the runner's `processes` answer: `ProcessIdentity.command`, the listing script, its parser, the wire's `WireProcess.command`, the runner's client and server.
3. Make reuse explain itself: `ReuseReason`, `ReuseStop` and `ReuseOutcome` in `orbit.agent.domain.check_reuse`, `count_reusable_steps` returning `ReuseOutcome`, `find_strays` in `stray_processes`, `RunWindow.find_reuse` returning `Reuse | ReuseStop`, `Claim.reuse` carrying either.
4. Record and show the reason: `word_reuse` in `check_reuse`, `AttributeKey.VERIFY_REUSE` and `AttributeKey.VERIFY_REUSE_DETAIL`, the `Notice` from `Verifier.check`.
5. Add `run_check` with no step: the tool's `step` optional, `Verifier.choose_steps` public and shared with `Verifier.check`, the pass in `AgentRun._run_check`, its reply from `word_pass_reply` in `orbit.agent.domain.verification`.
6. Record the no-step pass in the window, one entry per step run, so it's reused.
7. Change the brief and the fix prompt to end with the no-step pass.
8. Let each launcher's `read_only_tools` sit in the window, and set this record's status to done.

## Out of scope

- Phase 3 of the design: its decision 3 (the runtime's own shell) and its decision 7 (a turn opening with a foreign tool), which the owner answers at the checkpoint from the reasons phase 1 records.
- Any change to the reuse rule's conditions beyond decision 14.
- Raising `max_checks`, persisting windows across restarts, and raising `PROTOCOL_VERSION`.

## Deferred

- The checkpoint: the owner updates the Orbit doing the building, runs a few coder tasks, reads their reuse lines, and then decides the design's decisions 3 and 7 as a new plan.

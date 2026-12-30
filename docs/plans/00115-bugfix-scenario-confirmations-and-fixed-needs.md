---
type: plan
title: Scenario confirmations and fixed needs requirements
status: done
date: 2026-12-29
---

# Scenario confirmations and fixed needs requirements

The decisions for two faults the owner saw in hidden scenarios (plan 00112) while plan 00114 was built.

## Goal

A hidden scenario's failure that needs confirming is confirmed by one more run and then recorded, judged by the arbiter as any recorded failure is; and a scenario whose need completed because its fix was already in the code runs.

## The confirmation that never records

Seen: an approved scenario in status `waiting` failed about 80 times in one session, each run of it alone straight after the one before, always with the same seed, with no `ScenarioChanged` published and no arbiter queued; scenarios already `failing` when approved were recorded normally. So a confirming run's failure isn't recognised as confirming (`ScenarioRuns.hear`, `hold_confirmations`, `is_confirming`, `decide_run` in `orbit.agent.application.scenario_runs` and `orbit.agent.domain.scenario_runs`), and each failure asks for another confirmation.

1. The fault is reproduced first by a test that fails on the code before the fix: a `waiting`, approved scenario failing once, then failing its confirming run, ends `failing` after exactly two runs; over fixing by reading alone: the cause isn't known.
2. A failure is confirmed by one more run of the same version (the same seed); the confirming run's failure is recorded `failing`, published, and judged as any recorded failure is, the arbiter queued as today; over recording the first failure at once: plan 00112 asks for a second run before a failure counts.
3. A scenario's same version is asked to confirm at most once: when a run of a version already asked to confirm fails again, it's recorded as confirmed whether or not the confirmation hold survived; over a count of retries: one confirming run is the rule, and a version can't be confirmed twice.
4. When the failure can't be recorded (the store refuses), the scenario isn't fired again for that version on its own; it's tried on the next ordinary run, and the error is noted once on the span; over retrying at once: that's the loop seen.
5. Which side is wrong in a scenario's failure stays the arbiter's to judge; nothing here changes a scenario's or a task's verdict.

## The need already fixed

6. A scenario waits for its needs to land; a need that completed with the reason `Already fixed: its proofs pass at the base.` (`ALREADY_FIXED`), with no commit, counts as landed, as a completed task with a commit does; over leaving it waiting: its scenario would never run.
7. Other completed tasks with no commit still don't count; over counting every completed task: one completed without landing anything hasn't delivered its behaviour.

## A fix stacked on waiting work

8. The check that a fix's new tests fail before it compares from, and runs at, the commit the fix's own work starts on, so test files that finished work waiting to merge added aren't counted as the fix's own; over the branch's merge base: while merges are held, that base predates the waiting work, and a hold's fix could never pass.

## How it will be built

1. Write this record.
2. Reproduce and fix the confirmation: a failing test first, then the fix in `orbit.agent.domain.scenario_runs` and `orbit.agent.application.scenario_runs`, with the at-most-once rule and the unrecordable case.
3. Count an already-fixed need as landed in `list_landed_tasks`, and set this record's status to done.
4. Check a stacked fix's new tests against the work it sits on, and set this record's status to done.

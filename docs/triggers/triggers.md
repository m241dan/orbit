---
type: concept
title: Triggers
description: What a trigger is, the events orbit's own work fires, and the two things a trigger does, queue a role's task or run checks.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/external/built_in_triggers.py
  - src/orbit/agent/external/triggers/triggers.toml
---

# Triggers

A **trigger** turns an event into a task for a role, or into a run of checks: a named set of
verification steps. What starts an agent is configuration rather than lane code, so
a project can change what orbit does, or add to it, without changing orbit.

Orbit ships triggers that describe what it does (see [The built-in triggers](built-in.md)), and a
project changes them, or adds its own, with `[triggers.<name>]` tables in `.orbit/config.toml`
(see [Changing and adding triggers](configuring.md)).

## What fires them

A task's work landing fires the `task_landed` triggers, so the lens reviews' triggers
(`fit-review` and the rest) start the reviews [Reviews](../reviews/index.md) describes, and counts
toward the `commits` ones, so `super-review` starts a super review once enough commits have
landed. Every finding role's task of a commit's or a batch's review having ended fires the
`findings_reported` triggers once for each finding chosen for a prover, so `prove` queues the
provers (see [Provers](../reviews/provers.md)); once they have ended too, or at once when none was
queued, the review fires the `reviews_finished` triggers, so `merge-pass` and `super-merge-pass`
start the review's merge pass. A task finishing, however
it ended, fires the `task_finished` triggers, which no built-in trigger uses, and a project's own
triggers on any of these events queue their tasks. Orbit opening a workspace fires the
`session_started` triggers, once, not as you switch sessions, nor while another orbit owns the
repository; no built-in trigger uses it, now that the habitat's proof replaced the
[startup check](../verification/startup-check.md). Once those have fired, the `schedule` triggers fire on their `cron`, as long as the workspace
is open (see [Scheduled triggers](schedules.md)).

`task_landed` and `task_finished` are the work lane's tasks' (a review's end isn't one), and
landings count toward the `commits` triggers only while reviews are on, as the review lane counts
them. Every event, what its `when` can match and the variables it gives are in
[Events](events.md).

## Tasks or checks

A trigger with a `role` and a `prompt` queues a task for that role. One with `checks` runs checks
instead: it names a set, fires on any event, and runs that set (see
[Check sets](../verification/check-sets.md)). `checks = "scenarios"` names Orbit's own set of
hidden scenarios, which no step is in and which is never refused for that; the shipped
`scenarios` and `scenario-saved` triggers run it, on `task_landed` and `scenario_saved`, guarded
by `scenario-ready` (see [Hidden scenarios](../verification/scenarios.md#running-them)). The task checks need no trigger, as every task runs
them and the habitat's proof runs them when the habitat is built, so `checks = "task-checks"` is
refused as removed (see [A trigger's fields](fields.md)). A check run shows in the verification panel and as
`checker`, not in the task list, so the list doesn't fill with check runs. This one runs the set
`mutation` after every second landing:

```toml
[triggers.mutation]
on = "commits"
every = 2
checks = "mutation"
```

No shipped trigger listens on `set_finished`; the planner plans such triggers as reports (see
[Setting up verification](../verification/setting-up.md)). This one hands a failing `mutation` run
to the `tests-reviewer`, whose findings go through the merge pass as a set report (see
[Findings](../reviews/findings.md)), in place of the notice:

```toml
[triggers.mutation-report]
on = "set_finished"
role = "tests-reviewer"
when = { set = "mutation", status = "failed" }
prompt = """
Mutation testing failed at {commit}: report the surviving mutants that matter as findings.

{output}
"""
```

A trigger's fields are in [A trigger's fields](fields.md), and the rules that may hold it back in
[Guards](guards.md).

The [triggers plan](../plans/00040-feature-triggers.md) records the requirements, and the
[lens reviews and schedules plan](../plans/00042-feature-lens-reviews-and-schedules.md) those of
`reviews_finished`, `set_finished`, lists of roles, `tab`, `paths` and `schedule`.

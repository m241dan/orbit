---
type: concept
title: Events
description: The events triggers fire on, the fields their when can match, the variables they give, and how an event fires its triggers.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/domain/sessions.py
---

# Events

The events, the fields their `when` can match, and the variables their templates can use, each its
name in braces (see [Template variables](variables.md)):

| Event | Fires when | `when` fields | Variables |
|---|---|---|---|
| `session_started` | orbit opens a workspace with its session | `verification`: `configured` or `missing` | `{checks}` |
| `task_landed` | a task's work lands, or a batch is done and due its review; for the work of a planned or owner-added task committed waiting behind a merge hold, raised for the triggers `review-rounds` guards as it's committed and for every other trigger as it lands (see [Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)) | `role`, `origin`; `review`: `commit` or `batch` | `{commit}`, `{task}`, `{title}`, `{diff}`, `{missing}`, `{concerns}`, `{cap}`, `{queued}`, `{landed_since}`, `{own_findings}`, `{test_changes}`, `{task_skills}` |
| `task_finished` | a task finishes | `role`, `origin`, `status` | none |
| `commits` | every `every` landings matching its `when` on `role` and `origin` | `role`, `origin` | `{commit}`, `{cap}`, `{queued}`, `{since_commits}`, `{changed_files}`, `{last_commit}`, `{last_run}`, `{sample}`, `{touched_concepts}`, `{concept_sample}`, `{all_concepts}` |
| `manual` | you fire it by hand, with `FireTrigger`, raised for it alone | none | `{checks}` |
| `reviews_finished` | every finding role's task of a review has ended, and every prover queued for its findings (see [Findings](../reviews/findings.md)) | `findings`: `some` or `none`; `review`: `commit`, `batch`, `super` or `set` | `{title}`, `{commit}`, `{findings}`, `{cap}`, `{queued}`, `{landed_since}`, `{messages}` |
| `findings_reported` | a commit's or a batch's lenses have all ended, raised once for each finding chosen for a prover (see [Provers](../reviews/provers.md)) | `review`: `commit`, `batch`, `super` or `set` | `{finding}`, `{title}`, `{body}`, `{lens}`, `{severity}`, `{kind}`, `{commit}`, `{spec}` |
| `set_finished` | a run of a named set ends, passed or failed (not one cancelled, nor the task checks); a background set's round that found new problems raises it as failed, with them as its `{output}` (see [Reporting findings](../verification/background-sets.md#reporting-findings)) | `set`: any set's name; `status`: `passed` or `failed` | `{set}`, `{status}`, `{commit}`, `{output}` |
| `scenario_saved` | a scenario's files are saved, by a successful `save_scenario` (never a refused or failed one; see [Hidden scenarios](../verification/scenarios.md)) | none | none |
| `schedule` | its `cron` comes due while the workspace is open, or came due while it was closed | none | none |

There's no event for a task starting. `startup_check_failed`, which a failed step of the startup
check raised, is removed with it, and a trigger still on it is refused as the config loads (see
[The startup check](../verification/startup-check.md)).

## How an event fires its triggers

When an event fires, each enabled trigger on it fires in turn, in configuration order (the shipped
ones, then the project's), if its role, or one of its list's, is enabled, its `when` takes the
event, its `paths`, if it has them, match a path the landing changed (see
[Path filters](paths.md)), and none of its guards holds it back (see [Guards](guards.md)). Its
prompt is rendered from its template, and its task added at the end of the task list for its
role, with that role's settings, or as a draft for you to accept with `draft = true`; the task's
origin is the trigger's name, so the task list and the task's span (`orbit.trigger`; see
[Task spans](../telemetry/task-spans.md)) say which trigger queued it, and a review's suggestions take its
task's origin, the name of the trigger that queued the review. A task saved with the origin
`super_review`, from before triggers, reads as `super-review`.

A task whose role's lane starts by itself, such as `review`, starts there once the lane is free;
one in the work lane runs with the run going, or the next, with task checks configured or not.

A trigger never fires on an event caused by a task it queued itself, one whose origin is its
name: a `task_finished` trigger queuing `coder` tasks doesn't fire again as its own tasks finish,
though another trigger may. This rules out a trigger feeding itself while leaving chains of
different triggers possible, as the [triggers plan](../plans/00040-feature-triggers.md) records.

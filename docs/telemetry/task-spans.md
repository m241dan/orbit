---
type: concept
title: Task spans
description: The orbit.task span of each task run through the work lane, with its wait and run children, attributes and events.
covers:
  - src/orbit/agent/application/task_trace.py
  - src/orbit/agent/application/span_usage.py
---

# Task spans

## `orbit.task`

One span for each run of a task through the work lane, from when the task is ready to run (before
any wait for a coder's slot) until its status is final, after its work is merged. Each starts its
own trace: it's a root span, linked to the span that started its run (see [How traces connect](traces.md)). A task run
again, such as after the usage limit stopped it, has a span for each run; a fix task queued after
verification fails has its own.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.workspace.id` | string | The workspace's id (`unregistered` for one no store registers). |
| `orbit.session.id` | string | The id of the session open as the task started. |
| `orbit.task.id` | string | The task's id on the session's task list. |
| `orbit.task.title` | string | The task's prompt's first line: whole up to 72 characters, a longer one cut to 71 and then `…`. |
| `orbit.role` | string | The role that takes the task, such as `coder` or `reviewer`. |
| `orbit.runtime` | string | The runtime the task's role runs on, such as `claude`; absent for a role the session doesn't have, whose task fails without an agent. |
| `gen_ai.request.model` | string | The model the task's agent is launched with; absent when the task names none (the CLI's default). |
| `orbit.trigger` | string | Who queued the task, its origin: the trigger that queued it, by name, such as `review`, `super-review` or a project's own, as a review's suggestion takes the origin of the review that suggested it, the name of the trigger that queued that review; or `manual` or `planner`. |
| `orbit.task.fixes` | string | For a fix task, the id of the task it fixes; absent otherwise. |
| `orbit.task.fix_attempts` | int | How many times the agent was told its work failed verification and asked to fix it. |
| `orbit.task.wait_ms` | double | How long the task waited in line for a coder's slot, in milliseconds; 0 when it didn't. |
| `orbit.task.check_runs` | int | How many times the agent ran `run_check` and was let run it, a pass with no step counting as one however many steps it runs. |
| `gen_ai.usage.input_tokens` | int | Input tokens over every turn run for the task. |
| `gen_ai.usage.output_tokens` | int | Output tokens over those turns. |
| `gen_ai.usage.cache_creation.input_tokens` | int | Input tokens written to the cache over those turns. |
| `gen_ai.usage.cache_read.input_tokens` | int | Input tokens read from the cache over those turns. |
| `orbit.cost.usd` | double | What those turns cost, in US dollars. |
| `orbit.cost.credits` | double | What those turns cost in credits, for a runtime that charges in them, such as Kiro; absent when they cost none. |
| `orbit.verify.result` | string | How the task's last verification came out: `passed`, `failed`, `killed` (the system killed a step every time it ran) or `skipped`; absent when it wasn't verified. |
| `orbit.verify.failed_step` | string | The step that last failed or was killed in verification, if one did or was, even if a later verification passed. |
| `orbit.verify.reuse` | int or string | For the last verification of an agent's claim that the task is done, not skipped: how many picked steps it reused when it reused every one, else the reason it stopped, such as `tree_changed` or `completion_not_seen` (see [Reused steps](../verification/steps.md#reused-steps)); absent for a verification with no claim. |
| `orbit.verify.reuse_detail` | string | What that reason names, such as the step or the tool; empty when every picked step was reused, the reason names nothing, or it is `strays`, whose commands stay off the span. Written on every such verification, so it never describes an earlier one; absent for a verification with no claim. |
| `orbit.verify.reuse_strays` | int | How many processes the agent left running when the reason is `strays`, else 0; written on every such verification, absent for a verification with no claim. |
| `orbit.merge.result` | string | What came of merging the task's work: `merged`, `rebased`, `conflict`, `blocked` or `detached`; absent when it wasn't merged. |
| `orbit.turn_memory.minutes`, `orbit.turn_memory.held_mb`, `orbit.turn_memory.highest_anon_mb`, `orbit.turn_memory.highest_swap_mb`, `orbit.turn_memory.times_at_limit`, `orbit.turn_memory.killed` | double, int, string | The memory the task's agent turn used, set as its container is removed, the last turn's when a run was restarted after a kill for memory (see [Spans](spans.md)); `held_mb` is absent for no limit, and all are absent when the runner's figures couldn't be read. |
| `orbit.task.status` | string | The task's final status, such as `completed`, `unverified`, `gave_up`, `error` or `cancelled`; `pending` if the run stopped before it started. |
| `orbit.task.reason` | string | Why the task ended badly, in one line, such as `Gave up: …` or `Unit tests failed`; absent when it didn't. |
| `orbit.findings.fixed` | int | For a task a merge pass filed with findings, or a fix of one, how many of them its landing marked `fixed`; absent for any other task, one that didn't land, or one whose work waited under a merge hold and landed after its run ended, stacked beneath a later task's or released: its findings are still marked `fixed`, but neither its span, ended already, nor the span current then, another task's or none, carries the count. |
| `orbit.findings.given_up` | int | For such a task, how many of them its giving up marked `given_up`; absent for any other task, or one that didn't give up. |
| `orbit.checks.config_changed` | boolean | Whether the task's landing changed `.orbit/config.toml`; absent when nothing landed or the checks aren't read again. |
| `orbit.checks.reloaded` | boolean | Whether the checks read from the config the landing changed were used: false when the file couldn't be read or its checks were those in use; absent when it didn't change. |
| `orbit.checks.task_checks` | int | How many task checks the config the landing changed sets; absent when it didn't change or couldn't be read. |

The usage, status and reason are those the task list holds as the span ends; a task removed from
it by then has none of them.

A task that ends in error, or whose run breaks on a bug, has the span's error status with its
reason as the message, and an `exception` event with that message.

Events:

| Event | Attributes | Meaning |
| --- | --- | --- |
| `orbit.verify.step` | `name` (string), `result` (string: `passed`, `failed`, `killed` or `reused`), `duration_ms` (double) | A verification step of the task's ran, for that long, or was `reused` from the agent's own pass without running, with a duration of 0. The steps an agent runs itself aren't events. |
| `orbit.task.gave_up` | | The agent gave up; `orbit.task.reason` says why. |
| `orbit.task.habitat_needed` | | The agent asked for what the habitat lacks with `needs_habitat`, or, for an agent that may ask, a verification step failed for want of a program, with no tool call; the task waits, pending, for the habitat to gain it (see [Habitat needs](../habitats/needs.md)). |
| `orbit.task.work_unchecked` | `error` (string) | Orbit couldn't make a checkout of its own to check the agent's work, for the reason `error` gives; the work is kept and the task waits, pending, for its next run to check it again (see [How work lands](../tasks/landing.md#work-orbit-couldnt-check)). |
| `orbit.task.spec_appealed` | `appeal`, `orbit.appeal.kind` (string: `behaviour` or `repair`), `orbit.appeal.lens` (string) | The coder appealed a spec test with `appeal_spec`; the task waits, pending, for the planner's answer to the appeal named, or a prover's repair of a `repair` appeal; `orbit.appeal.lens` is the lens that raised the finding whose proof holds the test, empty when that isn't known (see [Appeals](../reviews/appeals.md)). |
| `orbit.merge.conflict` | | The task's work conflicted with the base branch. |
| `orbit.trigger.paths_failed` | `orbit.trigger` (string), `error` (string) | Git couldn't list the paths the task's commit changed, so the trigger named, which has `paths`, fired all the same; `error` is git's. A batch's review notes it on the span current as the batch is done. |
| `orbit.trigger.bundle_failed` | `orbit.trigger` (string), `error` (string) | Git couldn't list the files the landed commit tracks, so the trigger named, which `bundle-present` guards, fired all the same; `error` is git's. |
| `orbit.trigger.test_changes_failed` | `error` (string) | Git couldn't list the paths a batch's commits changed, so its tests lens was queued without being told which shared fixtures or test configuration the batch changed or which tests it weakened; or, with `[[verification.test_paths]]` set, git couldn't show the batch's diff or list its spec folder, so the tests lens was told only of the shared fixtures. `error` is git's. Noted on the span current as the batch is done. |
| `orbit.trigger.bundle_unread` | `orbit.trigger` (string), `error` (string) | Git couldn't read the docs bundle at the commit of the knowledge review or sweep the trigger named queued as the task landed, so it goes ahead without concepts; `error` is git's. |
| `exception` | `exception.type`, `exception.message` | The task ended in error. |

## `orbit.task.wait`

A child of `orbit.task`, timing the task's wait in line for a coder's slot; only a task that
waited has one.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.wait.position` | int | The task's place in line as it started waiting, 1 next. |
| `orbit.wait.slots_busy` | int | How many coders held slots as it started waiting. |

## `orbit.task.run`

A child of `orbit.task`, timing the task's run from its agent's start until its work is settled
and merged. It has no attributes; its agent's `orbit.agent.process` span is its child.

The [telemetry pipeline plan](../plans/00021-feature-telemetry-pipeline.md) records the
requirements.

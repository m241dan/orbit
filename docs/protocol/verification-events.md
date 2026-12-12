---
type: concept
title: Verification events
description: The events a frontend reads as orbit verifies a task, skips its verification or runs the startup check, VerificationStarted, VerificationFinished, VerificationSkipped and StartupChecked, what each carries and the order they come in beside VerificationChanged.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/agent/application/verifier.py
  - src/orbit/agent/application/agent_run.py
  - src/orbit/agent/application/startup_check.py
  - src/orbit/agent/application/set_runs.py
  - src/orbit/agent/application/check_run.py
---

# Verification events

Which steps verify a task, and when, is in [Verification steps](../verification/steps.md); this
page is what a frontend reads of it. The steps' progress as a whole comes in
`VerificationChanged(steps, title, output)`, the verification panel's state, published on every
change and not at all while no steps are configured; the events below say what happened to one
task or one run, beside it.

Each `StepState`'s `status` is `pending`, `running`, `passed`, `failed`, `cancelled`, `skipped` or
`reused`. `reused` marks a step verification counted as passed from the coder's own final passing
`run_check` of it, instead of running it (see [Check reuse](../plans/00068-feature-check-reuse.md));
it counts as passed wherever a pass does. It came in `PROTOCOL_VERSION` 5 (see
[Compatibility](compatibility.md)).

A finished step's `VerificationFinished` says how it ended in one `result`,
`VerificationResult`: `passed` or `failed` for a step verification ran, or `reused` for one it
reused, the same words its `StepState` ends with. Each frontend reads it as one note: the TUI
and the web app say `✅ Verification passed`, `❌ Verification failed` (an error) or
`🔁 Verification reused`, so a reused step never reads as a fresh pass.

## A task's verification

When a task starts, its `TaskStarted` comes after a `VerificationChanged` with every configured
step pending (see [Turns and agent runs](turns-and-agent-runs.md)). Verification runs when the
agent calls `complete_task`, between that call's `AgentRequest` and `AgentReply`, or when the
agent exits without calling it, having taken the task with `get_task`, and then one of two
things comes. An exit is verified only when the agent's process ended normally (`AgentExited`
reason `finished` or `killed`); one that ended in an error (`crashed`) ends the task in error
unverified, with no `VerificationSkipped` or `VerificationStarted` (see
[Agents](../tasks/agents.md#edge-cases)):

- **Skipped**: a `VerificationChanged` with the steps marked skipped, then
  `VerificationSkipped(task_id, reason)`. `reason` is `tools_off` (the task ran with tools off),
  `no_changes` (it changed no files), `unchanged` (its agent stopped without changing anything
  since its last failed verification), `no_steps` (none are configured) or `no_matching_steps`
  (no step's `paths` match the files it changed). The task counts as verified.
- **Run**: the task's `TaskChanged` to `verifying`, then, for each step picked, in order, a
  `VerificationChanged` with it running and `VerificationStarted(task_id, step)`, then, once it
  ends, a `VerificationChanged` with its result and `VerificationFinished(task_id, step, result)`.
  `step` is an index into the steps of those `VerificationChanged`s, which hold only the steps
  picked for this task, not every one configured. The first step that fails ends the run, its
  `VerificationFinished` saying `result` `failed` and the rest staying pending; a step the system
  killed runs again before it counts as failed (see [Fixing failed checks](../verification/fixes.md)).
  A step verification reuses rather than runs gets no `VerificationStarted`: its
  `VerificationChanged` marks it `reused`, and its `VerificationFinished` says `result`
  `reused`. A `VerificationFinished` a session logged before version 6 says `passed` instead,
  with `run` `reused` for a reused step, and reads as the `result` those meant: `reused` for a
  reused run, and otherwise `passed` or `failed` as `passed` says, so one logged before reuse
  reads as a step that ran.

The verdict then goes to the agent in `complete_task`'s reply. Cancelling the task while a step
runs publishes a `VerificationChanged` marking it cancelled, and no `VerificationFinished`.
An agent's `run_check` runs one step outside this: it publishes none of these events, its result
going only to the agent.

## The startup check and check sets

The startup check (see [The startup check](../verification/startup-check.md)) runs as the agent
`startup-check`: an `AgentStarted` with role `checker` and task `startup`, `VerificationChanged`s
titled with what is being checked as its steps run, with no `VerificationStarted` or
`VerificationFinished`, then `StartupChecked(passed, step, output)`, then its `AgentExited`.
Unless `passed`, `step` names the step that failed and `output` is the end of its output, and a
draft task to fix it was added, unless the system killed the step every time. A check set's run
shows the same way as the agent `set-<name>`, with its failed run's output in the
`VerificationChanged`'s `output` and no `StartupChecked` (see [Check sets](../verification/check-sets.md)).

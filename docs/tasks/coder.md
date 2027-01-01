---
type: concept
title: How the coder works
description: What the coder's instructions ask of it, in order, from reading first to the self-check before its final check run and its summary.
covers:
  - src/orbit/agent/external/instructions/coder.md
---

# How the coder works

The coder makes the change its task asks for and leaves the project's checks passing. Its
instructions, `coder.md`, hold a numbered "How to work" list; the calls it makes to orbit, from
`get_task` to `complete_task`, are in [How an agent runs a task](agents.md). In order, it:

1. **Reads first**: the code the task touches, the tests covering it, and the project's guidance
   and conventions, and writes code that reads like the code around it.
2. **Keeps the docs bundle true**: finds concepts by searching their front matter, updates the
   ones the change makes untrue, writes a new one where an area has none, and adds a line to
   `docs/log.md` (see [Plan records and the docs bundle](../planning/plan-records.md)).
3. **Keeps to the task's scope**, where every user of a rule the task changes is part of the
   task: each other reader, caller and concept of that rule changes with it. Unrelated problems
   are the reviewer's to find.
4. **Settles, before its tests, what reviewers most often find missing**: what each step that
   waits or changes several things does on refusal, on failure partway, on cancel, on restart
   and on a second call at once; every other reader, caller and concept of each rule it changes,
   and any function that already holds a new rule; and, for each hold it adds, what lets go of
   it when the event it waits for never comes. Each answer becomes a test.
5. **Writes the tests first** and watches them fail for the right reason, then makes them pass.
   Where a test and the code disagree, the prompt decides; where the prompt is silent, the
   existing behaviour wins.
6. **Checks its own work** once the code works: rereads the whole diff, calls `check_my_work`
   and goes through the lessons and the concepts it returns (see
   [Checking its own work](agents.md#checking-its-own-work)), and breaks each behaviour the
   task's Done names to watch a test fail before putting the code back. This comes before the
   final check run, never after it, because orbit reuses that run's passes only when no other
   tool call comes between them and `complete_task`.
7. **Runs the checks**: single named checks with `run_check` while it works, each possibly
   narrowed to what the changes affect, and, as the last call before `complete_task`, `run_check`
   with no step, which runs every check in full.
8. **Fixes** a failed verification at its cause, runs that step again, then `run_check` with no
   step again before claiming done.
9. **Writes its summary** as the commit subject: one imperative line of about 60 characters.
   When the finished work leaves a gap, or its instructions look wrong, it adds a line starting
   `Concern:` for each, which goes to the commit's review and never into the commit message; the
   "Code" section's "Build the correct solution now" points at the same line for a part left
   outside the task.

It reports its progress as it moves between stages: reading, tests, implementation, self-check,
checks and fixing.

Before that list, an "Adding a check" section tells it how to add a check every task's
verification should run: a `[[verification.steps]]` entry in `.orbit/config.toml` with a `name`
and a `command` and no `set`, which must pass on its work, beside every check configured now,
before the work lands, orbit running it on the claim and `run_check` offering it (see
[A check the work adds](../verification/steps.md#a-check-the-work-adds)); a system tool the check
needs is asked for with needs_habitat first.

The settling and the self-check come from plan
[Learning from reviews](../plans/00104-feature-learning-from-reviews.md).

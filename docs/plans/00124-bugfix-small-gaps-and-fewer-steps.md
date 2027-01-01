---
type: plan
title: Small gaps and fewer steps requirements
status: in-progress
date: 2027-01-01
---

# Small gaps and fewer steps requirements

Five small gaps the owner found while running plan 00122, and fewer tool calls for coders working through `run_command`.

## Goal

Close each gap with the test that would have caught it, and make coders without a shell batch their reads, searches and edits as they did with one.

## Definition of done

Each fix lands with a test that fails before it. Coders' `run_command` advice asks for batching, in words only.

## Decisions

1. `repair_proof`'s refusal for a run that failed before any test body ran names the files that failed to collect, read from the run's output (over the marker alone: "error collecting" didn't say which of a folder's files failed).
2. The prover's instructions say: when something outside your own files blocks a repair, such as another appeal's test that can't collect or code the coder hasn't changed yet, give up at once with `give_up` and name what blocks it (over waiting: a prover slept 27 minutes for a landing that couldn't happen).
3. A kept recipe image keeps the verify steps confirmed with it: `RecipeImage` gains `verify`, saved with the image, and `take_recipe_image` uses it, the record's old `verify` only for images kept before (over leaving it: repositories with no verification steps of their own lost their confirmed steps when a kept recipe landed).
4. A task added without settings takes its role's settings: an `AddTask` whose task carries no `settings` is given the role's, as triggers' tasks are, and `BatchHub`'s next stage sends none (over the model's default `read`: a coder got no edit tools and 512 MB).
5. A coder run records what it used even when its turn ends without the CLI's result message or carries on in a new process; the cause is found and pinned first (over leaving 0 tokens and 0 cost on long runs).
6. The `run_command` advice asks coders, in positive words, to batch reads, searches and repeated edits into one command where that's simpler; no tool changes.

## Declared interface

Orbit comes up as a started `ControlPlane` over the workspace host, with a proven habitat: `session_for(*scripts, reviewers=(), usage=None, **options)` and `served(host, usage=None, parts=None)` (`tests/agent_fakes.py`), with `await plane.start()` and `await plane.close()`, and `greet(session)`, `send(session, command)` and `payloads(session)`. What scenarios call: the command `AddTask(task)` and the events `TaskListChanged`/`TaskChanged` with each `TaskState.task.settings`.

## Scenarios

- **A task added without settings takes its role's**: Given a session whose coder role works at the shell level, When a frontend adds a coder task whose settings are left out, Then the task on the board carries the coder role's workspace level, not read.

## How it will be built

1. Write this record.
2. Name the file that failed to collect, and have provers give up on outside blockers.
3. Keep confirmed verify steps with a kept recipe image.
4. Give a task added without settings its role's.
5. Record what long coder runs used.
6. Ask coders to batch reads, searches and edits in the `run_command` advice; this record's status set to done.

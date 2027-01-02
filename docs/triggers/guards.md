---
type: concept
title: Guards
description: The named rules that may hold a trigger back, review-rounds, raised-finding, not-queued, dedupe, suggestions-pending, code-changed, bundle-present, checks-configured and scenario-ready.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/domain/code_changes.py
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/application/review_lane.py
---

# Guards

A trigger's `guards` name the rules that may hold it back:

- `review-rounds`: today's review rounds and batches decide whether there's a review and what it
  reviews (see [Batches and rounds](../reviews/batches.md)): the commit that landed, if it's from
  your task or the planner's, that task's commit as it's committed waiting behind a merge hold, in
  which case its landing fires only the triggers it doesn't guard (see
  [Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)), or a batch's commits once its last task has finished, landed or
  not, which fires the triggers it guards with no task causing it; it holds the trigger back
  otherwise, as while review is paused. Its task gets the skills of the tasks it reviews, and is
  booked into that review, so it guards only triggers on `task_landed`; it may guard any number
  of them, of any roles, each task they queue for one review booked into it, sharing its batch. A
  batch's review fires them on `task_landed` with `review = "batch"`, where a landing's own gives
  `review = "commit"`, so `when = { review = "batch" }` takes batch reviews only. The batch at the
  last round, `review_rounds`, gets a verdict-only check instead: of the triggers it guards, it
  fires only those listing a lens that raised one of the findings the batch fixed, each for those
  lenses alone, with `raised-finding` or without, and briefs them with their own findings rather than the
  trigger's prompt (see [Batches and rounds](../reviews/batches.md#rounds)).
- `raised-finding`: on a batch's review, holds the trigger back unless its role raised a finding
  that the merge pass filed, or merged, into one of the batch's tasks, a fix that joined the batch
  carrying the findings of the task it fixes, and a finding reopened because its proof failed
  again before the review counting for none; it holds nothing back on a landing's own review, or
  on any other event. A trigger listing roles queues, on a batch's review, only for those of them
  that raised one, as `super-fix-review` does for the super review's lenses. A trigger of your own
  without it hears every batch's review, as `bugs-review` and `tests-review` do.
- `not-queued`: holds the trigger back while a task of its role, or of any role of its list, is
  yet to settle: pending, running or verifying.
- `dedupe`: holds the trigger back while a task yet to settle has the first line its task would
  have.
- `suggestions-pending`: holds the trigger back while a task the reviews queued is yet to
  settle: a review orbit queued, a task booked as a review (see
  [Reviews orbit queued](../reviews/booked-reviews.md)), a project's own `commits` trigger's
  included, whatever its role, or a task in a review's batch, a suggestion or a fix of one; so the
  super review waits for the work its last suggestions, or another trigger's, are about to do. A
  `reviewer` task that isn't booked, such as one from a trigger on `task_finished`, doesn't hold
  it back, nor does a draft suggestion from a role with `suggestions = "draft"` (see
  [Reviews orbit queued](../reviews/booked-reviews.md#draft-suggestions)): a draft isn't yet to
  settle until you accept it, so the guard lets the trigger fire while only drafts wait. A
  [background set's report](../verification/background-sets.md#reporting-findings) it holds back
  is tried again once one of those tasks settles or is removed before it settles
  (`is_review_task` says which they are).
- `code-changed`: on `task_landed`, holds the trigger back when nothing the commit changed, or any
  of a batch's commits did, is code: a file under one of the `[[skills]]` entries' `paths` (see
  [Mapping paths to skills](../skills/mapping.md); a project without entries uses the other two),
  a file with a code extension (those a super review samples, `.py`, `.rs`, `.ts` and the like),
  or a dependency or build manifest, by its name at any depth: `pyproject.toml`, `uv.lock`,
  `poetry.lock`, `Pipfile`, `Pipfile.lock`, `setup.cfg`, `requirements*.txt`, `package.json`,
  `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `Cargo.toml`, `Cargo.lock`, `go.mod`,
  `go.sum`, `CMakeLists.txt`, `CMakePresets.json`, `vcpkg.json`, `conanfile.txt`, `meson.build`,
  `Makefile`, `pom.xml`, `build.gradle`, `build.gradle.kts`, `Gemfile`, `Gemfile.lock`,
  `Dockerfile` and `Containerfile`. A deleted or renamed file counts as changed. A trigger that
  sets its own `paths` is decided by them alone (see [Path filters](paths.md)). The conversation
  says what it held back, once per landing, naming each held trigger's roles, a lens without its
  `-reviewer` suffix, and the task by its title (`Skipped the bugs and tests reviews of "Fix the
  parser": it changed no code.`), or a batch's first task and how many more (`… of "Fix the
  parser" and 2 more: …`); reviews raised again quietly as a session loads say nothing. Git is
  asked what changed only while a trigger it guards listens, and if it can't say, the trigger
  fires, as with `paths` (see [Reviewing only code changes](../reviews/code-changes-only.md)).

- `bundle-present`: on `commits`, holds the trigger back while the commit the landing counted
  doesn't track `docs/index.md`, the root of a docs bundle, so the `knowledge-review` and
  `knowledge-sweep` triggers stay quiet in a project without one (see
  [Knowledge reviews](../reviews/knowledge-reviews.md) and
  [Knowledge sweeps](../reviews/knowledge-sweeps.md)).
  Held back, it stays due, and fires on the first landing it counts whose commit has one. Git is
  asked what the commit tracks only while a trigger it guards is due, and if it can't say, the
  trigger fires.

- `checks-configured`: holds the trigger back, on any event, while the project configures no task
  checks (the steps in no set; see [Verification](../verification/index.md)), so the shipped
  `prove` trigger queues no prover in a project with nothing to run a proof's test against. Held
  back on `commits`, the trigger isn't counted. It's decided from the trigger and whether task
  checks are configured (`is_held_for_checks` in `orbit.agent.domain.triggers`), wherever an event
  decides what fires, by hand included.

- `scenario-ready`: on `task_landed` or `scenario_saved`, holds the trigger back while no hidden
  scenario is ready to run: one not disputed or retired, with files and a command, every task it
  needs that's still on the board landed (see
  [Hidden scenarios](../verification/scenarios.md#running-them)). So the shipped `scenarios` and
  `scenario-saved` triggers run Orbit's own `scenarios` set only once there's a scenario to run,
  and a scenario with one of its two tasks landed waits, with nothing said. It's decided from the
  scenarios and the board as the event fires (`ScenarioRuns.count_ready`, and `is_held_for_scenarios`
  and `drop_unready` in `orbit.agent.domain.triggers`).

A `commits` trigger's guards are judged before its task's prompt is rendered, so `dedupe` holds
none back. Where each guard may go, and what's refused, is in
[Changing and adding triggers](configuring.md).

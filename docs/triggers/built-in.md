---
type: concept
title: The built-in triggers
description: The triggers orbit ships, the event each fires on, what it does and the fields it sets, kept as data in the package.
covers:
  - src/orbit/agent/external/built_in_triggers.py
  - src/orbit/agent/external/triggers/*
---

# The built-in triggers

The shipped triggers are data in
[`src/orbit/agent/external/triggers/`](../../src/orbit/agent/external/triggers/): `triggers.toml`
has a `[triggers.<name>]` table for each, and a prompt names its template, a Markdown file beside
it. A project changes the fields it sets of any of them (see
[Changing and adding triggers](configuring.md)).

| Trigger | Event | When | Does | Also |
|---|---|---|---|---|
| `fit-review` | `task_landed` | every one | a `fit-reviewer` task, from `lens-review.md` | guards `review-rounds` and `raised-finding`, `tab = "review"` |
| `bugs-review` | `task_landed` | every one | a `bugs-reviewer` task, from `lens-review.md` | guards `review-rounds` and `code-changed`, `tab = "review"` |
| `tests-review` | `task_landed` | every one | a `tests-reviewer` task, from `lens-review.md` | guards `review-rounds` and `code-changed`, `tab = "review"` |
| `logic-review` | `task_landed` | every one | a `logic-reviewer` task, from `lens-review.md` | guards `review-rounds`, `raised-finding` and `code-changed`, `tab = "review"` |
| `security-review` | `task_landed` | every one | a `security-reviewer` task, from `lens-review.md` | guards `review-rounds`, `raised-finding` and `code-changed`, `tab = "review"` |
| `performance-review` | `task_landed` | every one | a `performance-reviewer` task, from `lens-review.md` | guards `review-rounds`, `raised-finding` and `code-changed`, `tab = "review"` |
| `prove` | `findings_reported` | `review = ["commit", "batch"]` | a `prover` task for one finding, from `prove-finding.md`, which names the finding, the commit, where a test or a rule's files go, `attach_proof` and `cannot_prove` | guard `checks-configured`, `tab = "review"` |
| `merge-pass` | `reviews_finished` | `findings = "some"`, `review = ["commit", "batch", "set"]` | a `reviewer` task, from `merge-pass.md` | `tab = "review"`, `place = "next"` |
| `super-merge-pass` | `reviews_finished` | `findings = "some"`, `review = "super"` | a `reviewer` task, from `merge-pass.md` | `tab = "super-review"`, `place = "end"` |
| `super-review` | `commits` | `origin = ["manual", "planner"]` | a `style-reviewer`, `drift-reviewer` and `scaling-reviewer` task, from `super-review.md` | `every = 10`, guard `suggestions-pending`, manual as `Super review`, `tab = "super-review"` |
| `knowledge-review` | `commits` | `origin = ["manual", "planner"]` | a `knowledge-reviewer` task, from `knowledge-review.md` | `every = 10`, guards `suggestions-pending` and `bundle-present`, `manual = true` and `label = "Knowledge review"` (`ctrl+d`), `tab = "knowledge-review"` |
| `knowledge-sweep` | `commits` | `origin = ["manual", "planner"]` | a `knowledge-reviewer` task, from `knowledge-sweep.md` | `every = 50`, guards `suggestions-pending` and `bundle-present`, `manual = true` and `label = "Knowledge sweep"` (`ctrl+u`), `tab = "knowledge-review"` |
| `lessons` | `commits` | `origin = ["manual", "planner"]` | a `lessons-writer` task, from `lessons.md`, a review of its own | `every = 10`, guard `suggestions-pending`, `manual = true` and `label = "Lessons"`, `tab = "lessons"` |
| `super-fix-review` | `task_landed` | `review = "batch"` | a `style-reviewer`, `drift-reviewer` and `scaling-reviewer` task, from `lens-review.md` | guards `review-rounds` and `raised-finding`, `tab = "review"` |
| `overview` | `manual` | fired by hand | an `overview-writer` task, from `overview.md` | guard `not-queued`, `manual = true` and `label = "Update overview"` (`ctrl+a`), `tab = "overview"` |
| `scenarios` | `task_landed` | `review = "commit"` | runs Orbit's own `scenarios` set, the hidden scenarios ready | guard `scenario-ready` |
| `scenario-saved` | `scenario_saved` | every one | runs Orbit's own `scenarios` set, the hidden scenarios ready | guard `scenario-ready` |

`scenarios` and `scenario-saved` are the only shipped triggers that run checks: Orbit's own
`scenarios` set, whose steps are the hidden scenarios ready to run (see
[Hidden scenarios](../verification/scenarios.md#running-them)), so a scenario first runs once
it's saved and the tasks it needs have landed, whichever comes last. `scenarios` takes only a
landing's own `task_landed`, `review = "commit"`, so a batch's review doesn't run them again.
Coders' landings never wait on their run. No shipped trigger sets `paths`, adds a draft, is
scheduled, or listens on `session_started`, `task_finished` or `set_finished`. The `startup-check` and `startup-fix`
triggers of earlier versions are removed, and a config that still sets either is told so (see
[The startup check](../verification/startup-check.md)).

The five triggers fired by hand, `super-review`, `knowledge-review`, `knowledge-sweep`, `lessons`
and `overview`, fire by hand the way their names say, whatever `on` a project gives them (see
[Firing a trigger by hand](commits.md#firing-a-trigger-by-hand)): the reviews with the variables
of `commits`, the overview with those of `manual`. A project that changes one's `on` still has it
fire on that event, so its prompt may use only the variables both events give, and a config
using any other is refused as it loads. With `[triggers.overview] on = "commits"`, its prompt may
use `{trigger}` alone, and `{changed_files}` is refused as `{changed_files} isn't a variable of
manual, the event overview fires with by hand; the variables both commits and manual give are
{trigger}.`; with `[triggers.super-review] on = "manual"`, its prompt may likewise use only
`{trigger}`, so `{checks}` is refused as commits doesn't give it.
What the lens reviews, the provers, the merge passes, the super review, the knowledge review, the knowledge
sweep and the lessons writer do is in [Reviews](../reviews/index.md), and the overview in
[The project overview](../tasks/project-overview.md).

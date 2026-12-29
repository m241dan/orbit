---
type: concept
title: Setting up verification
description: How the planner sets up a project's checks, steps, setup and triggers, from what it already runs and the language skills' suggestions, and what replaced the configurator.
covers:
  - src/orbit/agent/external/instructions/planner.md
  - src/orbit/agent/external/skills/*/checks.md
  - src/orbit/agent/domain/machine.py
  - src/orbit/agent/external/machine.py
  - src/orbit/agent/domain/config_errors.py
  - src/orbit/agent/domain/sessions.py
---

# Setting up verification

Checks are set up with the planner, like any other work: ask it for them (the conversation's
`No verification steps — work with the planner to set them up.` is the prompt to), and it plans
tasks whose coder edits `.orbit/config.toml`. Its instructions carry what to look for: the checks
the project already runs, in its CI workflows, `.pre-commit-config.yaml`, `pyproject.toml`,
`package.json` scripts, the Makefile and so on, alongside the Suggested checks of the language
skills that fit it (`python`'s and `cpp`'s `checks.md`, each a table of what a check catches, its
tool and command, and where it fits).

The planner's first prompt, and the first after the verification steps change, tells it the steps
each task must pass and this machine's size, as orbit reads it when the workspace opens (`This
machine: 4 CPUs and 7.6 GiB of memory. Set each build and test step's parallelism to fit it.`),
either fact left out when it can't be read and the line left out when neither can, so it sets build
and test parallelism to fit. A trigger's `{checks}` carries the same line.

## What the planner writes

Three parts of the file make up the checks (see [Verification steps](steps.md) and
[Check sets](check-sets.md) for their format):

- `[verification]`: the steps, each one program and its arguments with no shell, in check mode and
  with quiet output, quick ones first, its build and test parallelism set for this machine. Steps
  in no set are the task checks, run before every task lands; slower ones, such as benchmarks,
  go in named sets, and `[verification.sets.<name>]` gives a set
  `holds_merges = true` when the project can't ship without it, and `hidden = true` when no agent
  may see its output (see [Check sets](check-sets.md#hidden-output)). A task check may take `paths`,
  the globs of the files it checks, such as `docs/**` for a docs linter or the source and test
  files for the tests, so a task that changes none of them skips it; a step that must always run
  takes none.
- Background sets: mutation testing, fuzzing and, in C++, sanitizers, the kinds the project's
  language skill lists, each a set of its own added switched off, with
  `[verification.sets.<name>] background = false` and no trigger running it. The planner sets one
  to `true` only when the person asks for it to stay on, and asks for a run now or overnight with
  `run_background_tests` instead (see [Background sets](background-sets.md#adding-a-kind-or-a-language)).
- `[setup]`: the command that makes a fresh checkout ready, such as `uv sync --frozen`, and the
  files whose changes run it again, usually the lock file (see [Where tasks run](../tasks/worktree.md)).
- `[triggers]`: what runs each named set, every so many commits (`on = "commits"`, `every = 10`,
  `checks = "<set>"`) or by hand, and the `set_finished` triggers that hand a set's failures to a
  lens, such as benchmarks to `scaling-reviewer`, and a background set's findings, mutation
  testing's to `tests-reviewer` and fuzzing's and sanitizers' to `bugs-reviewer`, guarded by
  `suggestions-pending`, each with a prompt of its own (see [Triggers](../triggers/triggers.md)).

The task that writes them lands unverified, as no checks were configured when it ran, and orbit
picks the checks up as it lands: from the next task on, tasks are verified with the new task checks
and their checkouts set up with the new setup, and the sets and triggers are used as the file now reads them (see
[Checks reloaded on landing](reloading-checks.md)). Changing the checks later works the same way:
ask the planner, and the change counts once its task lands.

## The configurator is gone

The `configurator` role of earlier versions, with its `ctrl+e` and the `configure-checks` and
`set-up-verification` triggers, is gone, as is `--no-verify`. A project file or user config that
sets anything under `[roles.configurator]`, `[triggers.configure-checks]` or
`[triggers.set-up-verification]` is refused at load, naming each (`roles.configurator was removed:
set up verification with the planner.`), as is a landed one when orbit reads the checks again. A
configurator task saved with a session, queued, running or finished, is dropped as the session
opens, with one notice however many it held: `Dropped a configurator task saved with this session:
set up verification with the planner.`

The [verification through the planner plan](../plans/00049-feature-verification-through-planner.md)
records why the planner sets up verification, and the
[check sets and merge holds plan](../plans/00041-feature-check-sets-and-merge-holds.md) why the
language skills suggest checks rather than state them.

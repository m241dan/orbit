---
type: concept
title: Verification steps
description: The task checks orbit runs when an agent claims its task is done, their format in .orbit/config.toml, the verification panel, and when verification is skipped.
covers:
  - src/orbit/agent/domain/verification.py
  - src/orbit/agent/domain/checks.py
  - src/orbit/agent/application/verifier.py
  - src/orbit/agent/external/checks.py
  - src/orbit/agent/external/workspace.py
  - src/orbit/tui/panels.py
  - src/orbit/tui/view/panels.py
  - src/orbit/tui/view/progress.py
  - .orbit/config.toml
---

# Verification steps

When an agent claims its task is done, orbit runs the task checks (the verification steps in no
set, below) in the working directory, in order, stopping at the first failure. While that happens
the task shows 🔍, the conversation notes each step as it starts and ends, and the panel under the
task list shows each step's progress on the current task (⏳ pending, ◜ running (spinning) with its
elapsed time, ✅ passed, ❌ failed, 🛑 cancelled, ⏩ skipped). Each step is a command that must exit
successfully. A failure goes back to the agent to fix (see [Fixing failed checks](fixes.md)).

## The format

The steps come from the project's `.orbit/config.toml`, one `[[verification.steps]]` table each, run
in the order listed. Each needs a non-empty `name` and `command` (the program and its arguments,
run without a shell):

```toml
[[verification.steps]]
name = "Ruff lint"
command = ["uv", "run", "ruff", "check"]
```

A step that sets `set = "<name>"` joins a named set instead. The steps in no set are the **task
checks**: they verify every task, an agent's `run_check` and its task's list of checks take only
them, and they run as the [startup check](startup-check.md). A set runs only when a trigger names it
with `checks = "<name>"`; sets and their settings are in [Check sets](check-sets.md). A project with
no `set` anywhere has only task checks. The planner is told the task checks' names with its turns
(`Orbit note: orbit verifies each task with these checks, in order: …`, each name quoted in
backticks), and how to set them up is in [Setting up verification](setting-up.md).

## Orbit's own steps

Orbit's own [`.orbit/config.toml`](../../.orbit/config.toml) lists seven, quick ones first so a
failure shows up in seconds:

1. Ruff lint: `uv run ruff check`
2. Ruff format: `uv run ruff format --check`
3. Docs (okflint): `uv run okflint validate`, which checks this docs bundle.
4. Type check (mypy): `uv run mypy`
5. Import contracts: `uv run lint-imports`
6. Code quality (Lizard): `uv run lizard src tests -w -C 6 -L 100`. Every function, tests
   included, must have a cyclomatic complexity of at most 6 and at most 100 lines. The limit of
   5 parameters is held by a test rather than Lizard: `tests/test_parameter_limit.py`, which the
   unit tests run, parses every function in `src` and `tests`, leaving out a method's `self` or
   `cls` and a bare `*`; a CLI command, in `orbit.cli` or `orbit.__main__`, may pass it with
   `# #lizard forgives(parameter_count): <why>` on its signature.
7. Unit tests with 100% coverage: `uv run pytest --cov --cov-fail-under=100`

## Without task checks

With no task checks configured, tasks run all the same, and their work lands unverified: each
task's verification is skipped (`⏩ Verification skipped: no verification steps configured`), and
nothing is held back, in the work lane or the lanes that start by themselves, so a task a trigger
queues, such as a super review, runs as it would with checks. The conversation says so at startup
(`No verification steps — work with the planner to set them up.`), and the verification panel says
the same while no steps are reported (see [Setting up verification](setting-up.md)). A trigger's
`when = { verification = "missing" }` matches then, and `"configured"` once there are task checks.

## When verification is skipped

Verification is skipped for tasks run at the workspace level `none`, for tasks that changed no
files (but for a fix task, whose passing completes the task it fixes, so it's always verified), and
for an agent that stopped without changing anything since its last failed check (that one falls
back instead; see [Fixing failed checks](fixes.md)). Orbit compares the content of the files git
sees (tracked, plus untracked ones that aren't ignored), not their sizes and modification times: it
writes the working tree as a git tree through a temporary copy of the index, leaving the
repository's own index untouched, and compares the trees' ids. So a file rewritten with the same
content is no change, while a changed byte, a changed mode, a new file or a deleted one is. Outside
a git work tree, or when git fails, it can't tell, so it verifies. A skipped task still counts as done; the panel shows ⏩ for each step
and the conversation says why.

The [step names in lists plan](../plans/00007-bugfix-step-names-in-lists.md) records why step names
are quoted, and the
[verification through the planner plan](../plans/00049-feature-verification-through-planner.md)
why verification is optional.

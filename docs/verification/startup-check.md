---
type: concept
title: The startup check
description: The task checks run once in the background as a workspace opens, and again when a landing changes them, and the draft fix a failure adds.
covers:
  - src/orbit/agent/application/startup_check.py
  - src/orbit/agent/application/check_run.py
  - src/orbit/agent/application/startup_trace.py
  - src/orbit/agent/external/triggers/startup-fix.md
---

# The startup check

While `[habitats] enabled`, there's no startup check: the habitat's proof, which runs the setup
and the task checks in its containers, replaces it (see
[Building and proving habitats](../habitats/building.md#in-place-of-the-startup-check)).

When orbit opens a workspace with at least one task check configured, the `startup-check` trigger
(see [The built-in triggers](../triggers/built-in.md)) runs the task checks once in the background against the
base commit, so a broken setup shows up while you type your first prompt rather than on the first
task; switching sessions doesn't run them again. It runs in a read-only snapshot of the base (the
same kind reviews use, under `.git/orbit`), set up with the project's setup command first (see
[Where tasks run](../tasks/worktree.md)), so it never races with an agent in the worktree; outside a
git repository it runs in the workspace's directory.

Nothing waits for it: the prompt, the planner and `ctrl+r` all work meanwhile, and it doesn't block
switching sessions, as it runs on the base commit rather than in a session. It runs again, in the
background, whenever a landing changes the task checks (see
[Checks reloaded on landing](reloading-checks.md)), over the new steps against the new base; one
still running then is cancelled and started again over them, and while the session is halted it
starts once the halt lifts.

## Showing it

The verification panel shows its progress under a "Startup check" heading, with the same icons and
timing as a task's verification, until a task starts and its own verification takes the panel over.
It's listed in the agents pane as `startup-check`, where `c` cancels it (see
[The agents pane](../tasks/agents-pane.md)).

## When it fails

When it finishes, the conversation notes `✅ Startup check passed`, or on a failure the step that
failed (`setup` if the setup command did) and its output, with a 📝 draft task "Fix failing check:
<step>" whose prompt holds that output, from the `startup-fix` trigger (its origin `startup-fix`;
none while the `coder` is disabled), added to whichever session is active when it fails, and a
reminder to work with the planner to change the steps if they're what's wrong. A step the system
killed every time fails the check with `<step> was killed, likely out of memory` as its output,
but raises no `startup_check_failed`, so no draft is added: the machine failed, not the code (see
[Verification steps](steps.md#steps-the-system-killed)). A failing startup check holds no
merges.

Having no task checks skips it, and `[triggers.startup-check] enabled = false` turns it off, as
`[triggers.startup-fix] enabled = false` does the draft.

The [startup check in session views plan](../plans/00013-bugfix-startup-check-in-session-views.md)
records why it doesn't block switching sessions.

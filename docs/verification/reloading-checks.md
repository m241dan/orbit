---
type: concept
title: Checks reloaded on landing
description: How a landed change to .orbit/config.toml changes the steps, sets, setup and triggers from the next task on, a landed change to the spec folder the Spec lint and Spec tests steps, and what's said when they do.
covers:
  - src/orbit/agent/domain/checks.py
  - src/orbit/agent/application/desk.py
  - src/orbit/agent/application/work_lane.py
  - src/orbit/agent/application/verifier.py
  - src/orbit/agent/external/config_file.py
  - src/orbit/agent/application/spec_steps.py
---

# Checks reloaded on landing

When a task's work lands and changes `.orbit/config.toml`, orbit reads the file's
`[[verification.steps]]`, `[verification.sets]`, `[setup]` and `[triggers]` again and uses them from
the next task on; roles and every other setting stay as the workspace opened with them. The
checks have one owner, the desk's agents, which the verifier asks for the task checks as each
verification starts. A verification or a set's run already going finishes with the checks it
started with, and the hold of a set that's gone is released (see [Merge holds](merge-holds.md)).

When the task checks changed, the conversation says so (``Verification steps updated: `Lint`,
`Tests`.``, or `Verification steps removed: tasks land unverified.` once none are left), and the next task's
verification runs them; a file that changed
elsewhere changes nothing and says nothing. A file that can't be read leaves the checks as they
were, with an error saying why (`.orbit/config.toml changed but couldn't be read: <error>. Still
using the checks from before.`); the next landing that reads cleanly applies.

The spec steps, `Spec lint` and `Spec tests` (see
[Spec lint and Spec tests](../reviews/proofs.md#spec-lint-and-spec-tests)), follow the spec
folder's marker the same way: when a landing changes a path under the spec folder, the verifier's
`SpecSteps` forgets the marker it read, and the next verification or listing of a task's steps
reads it from the new base, so a landing that adds the marker makes the next task run its steps.
A marker that doesn't read gives no spec steps and one notice saying why, until a landing changes
it again.

Edits you make to `.orbit/config.toml` yourself, rather than a task landing them, count once
orbit opens the workspace again.

The [verification through the planner plan](../plans/00049-feature-verification-through-planner.md)
records the requirements.

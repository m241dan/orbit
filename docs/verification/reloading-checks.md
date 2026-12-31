---
type: concept
title: Checks reloaded on landing
description: How a landed change to .orbit/config.toml changes the steps, sets, test paths, setup and triggers from the next task on, after its own new or edited checks passed on its claim, a moved base's spec marker the Spec lint and Spec tests steps, and what's said when they do.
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
`[[verification.steps]]`, `[verification.sets]`, `[[verification.test_paths]]`, `[setup]` and
`[triggers]` again and uses them from the next task on; roles and every other setting stay as the workspace opened with them. The
checks have one owner, the desk's agents, which the verifier asks for the task checks as each
verification starts. A verification or a set's run already going finishes with the checks it
started with, and the hold of a set that's gone is released (see [Merge holds](merge-holds.md)).
A task check the work adds or edits has already run on the claim that adds it, and on the
recheck at its landing, as the work writes it (see
[A check the work adds](steps.md#a-check-the-work-adds)); from the next task on it runs as a
configured one.

When the task checks changed, the conversation says so (``Verification steps updated: `Lint`,
`Tests`.``, or `Verification steps removed: tasks land unverified.` once none are left), and the next task's
verification runs them; a file that changed
elsewhere changes nothing and says nothing. A file that can't be read leaves the checks as they
were, with an error saying why (`.orbit/config.toml changed but couldn't be read: <error>. Still
using the checks from before.`); the next landing that reads cleanly applies.

Something in the file that Orbit doesn't know is skipped with a warning, as when the workspace
opens (see [Settings Orbit doesn't know](../configuration/project-config.md#settings-orbit-doesnt-know)). Every
connect shows the warnings of the config in use, read from the desk's checks as the frontend
connects, each once, before the config's other notes and the opened session's, which are sent
as they are; so a connect after a landing that adds one shows it and one after a landing that fixes
it doesn't; a landing that adds one also says so once, as a notice after the steps' note, and a
later landing that keeps it doesn't repeat it. When a landing makes the file skip something and leaves no
task checks where there were some, as a misspelled `[verificaton]` would, orbit keeps the checks
from before rather than letting later tasks land unverified, with an error that lists each skipped
item's warning, one per line, after `.orbit/config.toml changed and now has no task checks, but
Orbit skipped what it doesn't know, so it's still using the checks from before:`. The checks
kept carry the warnings they had and that file's new ones, so later connects show both until a
landing's checks are taken. A file that
removes its steps with nothing skipped is taken as it is.

The spec steps, `Spec lint` and `Spec tests` (see
[Spec lint and Spec tests](../reviews/proofs.md#spec-lint-and-spec-tests)), follow the spec
folder's marker at the base itself, whatever moved it, or at the work waiting to merge a task is
stacked on (see [Spec lint and Spec tests](../reviews/proofs.md#spec-lint-and-spec-tests)): the
verifier's `SpecSteps` keeps the marker it read with the commit it read it at, and the next
verification or listing of a task's steps whose commit differs reads it again, so a landing that adds the marker makes the next task run its
steps, even when git can't tell what the landing changed, and a commit you make to the base
branch counts from the next task on. A marker that doesn't read gives no spec steps and one notice
saying why, until its text changes; one git holds as a symlink, or whose bytes aren't UTF-8, is no
marker, as it is to Orbit's copy, with no notice.

Edits you make to `.orbit/config.toml` yourself, rather than a task landing them, count once
orbit opens the workspace again.

The [verification through the planner plan](../plans/00049-feature-verification-through-planner.md)
records the requirements.

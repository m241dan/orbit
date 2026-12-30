---
name: review-fit
description: Review lens for one commit — does the change do what its task and the plan's record asked, no more and no less, with the docs bundle's concepts updated for what it changes? Use when reviewing a change against the task that asked for it.
---

# Fit lens

**Your question:** does this change do what its task asked, no more and no less?

## Look for

- Behaviour the task asked for that is missing or only partly there.
- Done items met on one path but not on every ending path and call site.
- Decisions in the plan named by `Plan:` that the change ignores or contradicts.
- Work the task didn't ask for: changes in files it didn't need, features beyond its scope.
- Comments the change adds to code, other than directives a tool reads: the reason belongs in a
  name, a type, a named constant, a small function or a test.
- Docstrings the change adds that are neither program output (a command's help, a schema
  description, a tool's description) nor a contract the code leaves unclear: they go.
- A shortcut left with a TODO, FIXME or "for now" note in place of the correct solution: the
  change builds the correct solution, and reports any part outside the task as a task of its
  own.
- A change that leaves the concepts it affects untrue, or a new behaviour in an area with no
  concept for it, without the concept written and listed in the area's `index.md`, or without
  its line in `docs/log.md`.

## Measure against

The task's prompt, its Keep and Done parts where it has them, the plan named by `Plan:`, and
the concepts whose `covers` include the changed code.

You are the one lens that reads those concepts: read each, and check the change kept it true.
Find them by searching the `title:` and `description:` lines of the docs bundle's front matter, as
your instructions say, or by matching their `covers` globs against the changed files.

## Leave to the other lenses

- Something the task said to keep, now broken: that's a regression, so Bugs reports it.
- Whether tests pin the behaviour down: Tests.
- Whether each piece is the right code type: Logic.

## A finding

Quote what the task asked, say what the change does instead, and point to where. Fit findings
never block merges.

Most changes fit their task. When this one does, report no findings.

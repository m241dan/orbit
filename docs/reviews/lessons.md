---
type: concept
title: The lessons writer
description: The lessons-writer role, which reads the findings reviewers made since its last run and drafts changes to the project's lessons skill, as suggestions you accept.
covers:
  - src/orbit/agent/external/instructions/lessons-writer.md
  - src/orbit/agent/external/instructions/roles.toml
---

# The lessons writer

The built-in `lessons-writer` role turns what reviewers keep finding into the project's
**lessons**: the short list of questions in its `lessons` skill, `.orbit/skills/lessons/SKILL.md`,
which every agent on the project's code is given, and which planners and coders settle before
writing tests and check their diffs against. Its instructions are orbit's own
`instructions/lessons-writer.md`.

It works in the `review` lane on a read-only `snapshot`, with `shell` so it can run `git log`
there, and without the web. Its orbit tools are `get_task`, `complete_task`, `report_progress`,
`give_up`, `list_findings` and `suggest_task`, and its skills `code-style` (see
[Roles](../configuration/roles.md)). It changes nothing itself.

## What it reads

- The findings since its last run, with `list_findings(since=<commit>)`, every page (see
  [Reading past findings](finding-list.md)): each page's counts by kind per planned commit, and
  each finding's lens, kind, outcome, reviewed commit and the prompt of the task filed for it.
- On a first run, or when its task names no commit, only the findings on the latest 50 commits,
  longer than the 30 commits the removal rule and the 20 the check rule look back: it lists them
  with `git log -50 --format=%h`, calls `list_findings()`, and reads on page by page, newest first,
  stopping at the first entry that names a reviewed commit not among them. So a project with a long
  history isn't read whole.
- The current lessons, if the project has the skill.
- When each lesson landed, from `git log -S '<kind>' -- .orbit/skills/lessons/SKILL.md`.

## What it suggests, and on what evidence

Each suggestion is a coder's task in four parts, Where, Change, Keep and Done, quoting the exact
text to write and naming the findings behind it by session, task and finding id:

- **A new lesson**, when one cause appears in findings of three or more different tasks. The skill
  holds at most eight lessons; with eight already, the new one replaces the one whose kind has had
  the fewest findings lately. A first lesson also creates the skill and adds `lessons` to every
  `[[skills]]` entry's `use`.
- **A check in place of a lesson**, when findings of the lesson's kind come from three or more
  tasks within the 20 commits after it landed: a lint rule, a type change or a test that fails on
  the mistake, as `tests/test_parameter_limit.py` does for the parameter limit, removing the
  lesson once the check lands.
- **Removing a lesson** whose kind has had no findings for 30 commits.
- **A planner change instead**, when the filed tasks' prompts or the commits the findings were on
  show the planner never asked for what was missed.

When nothing repeats it suggests nothing, and completes saying how many suggestions it made.

## Its suggestions are drafts

The role sets `suggestions = "draft"` (see [A role's fields](../configuration/role-fields.md)),
so each `suggest_task` suggestion is added as a draft task in its review's batch, for you to
accept (see [Reviews orbit queued](booked-reviews.md#draft-suggestions)). A coder makes the
change only once you accept it, so nothing the lessons writer drafts runs unseen.

No shipped trigger queues it yet. A project's own `commits` trigger can name it, booking its
task as a review whose suggestions go into that review's batch.

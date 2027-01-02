---
type: concept
title: The lessons writer
description: The lessons-writer role, which reads the findings reviewers made since its last run and drafts changes to the project's lessons skill, as suggestions you accept, and the lessons trigger that runs it every ten commits.
covers:
  - src/orbit/agent/external/instructions/lessons-writer.md
  - src/orbit/agent/external/instructions/roles.toml
  - src/orbit/agent/external/triggers/lessons.md
---

# The lessons writer

The built-in `lessons-writer` role turns what reviewers keep finding into the project's
**lessons**: the short list of questions in its `lessons` skill, `.orbit/skills/lessons/SKILL.md`,
which every agent on the project's code is given, and which planners and coders settle before
writing tests and check their diffs against. Coders also read them in `check_my_work`'s reply,
before their final check run (see [Checking its own work](../tasks/agents.md#checking-its-own-work)). Its instructions are orbit's own
`instructions/lessons-writer.md`.

It works in the `review` lane on a read-only `snapshot`, with `shell` so it can run `git log`
there, and without the web. Its orbit tools are `get_task`, `complete_task`, `report_progress`,
`give_up`, `list_findings` and `suggest_task`, and its skills `code-style` (see
[Roles](../configuration/roles.md)). It changes nothing itself.

## What it reads

- The findings since its last run, with `list_findings(since=<commit>)`, every page (see
  [Reading past findings](finding-list.md)). `since` takes any commit its task names: a task's
  landing commit after a commit-count fire, or the base's head after a hand fire, which no task
  may have landed as, when the findings count from when git committed it. It reads each page's
  counts by kind per planned commit, and each finding's lens, kind, outcome, reviewed commit and
  the prompt of the task filed for it.
- On a first run, or when its task names no commit, only the findings on the latest 50 commits,
  longer than the 20 commits the check rule looks back: it lists them by their full hashes with `git log -50 --format=%H`, calls `list_findings()`, and reads on page by
  page. An entry is in the window when its 7-character commit is a prefix of one of those hashes,
  since git's own short hashes grow past 7 characters as a repository grows. It skips the entries
  outside the window, and whole-codebase reviews (`—`), which name no commit. As pages are ordered
  by when each review started rather than by commit, a review of an older commit can sit between
  entries in the window, and a whole-codebase review says nothing about whether older pages are in
  it: it stops once a whole page has entries naming a commit and none of them is in the window. A
  page of only `—` entries, such as a super review's twenty findings, never ends the scan; the
  last page ends it anyway. So a project with a long history isn't read whole.
- The current lessons, if the project has the skill.
- When each lesson landed, from `git log -S '<kind>' -- .orbit/skills/lessons/SKILL.md`.

## What it suggests, and on what evidence

Each suggestion is a coder's task in four parts, Where, Change, Keep and Done, quoting the exact
text to write and naming the findings behind it by session, task and finding id:

- **A new lesson**, when one cause appears in findings of three or more different tasks. The skill
  holds at most nine lessons; with nine already, the new one replaces the one whose kind has had
  the fewest findings lately, and the suggestion says few findings may mean that lesson is working,
  with the counts of its kind's findings from before and after it landed, where they exist. The
  limit is nine, not eight, since the `misplaced_rule` lesson, removed for having the fewest
  findings, drew 12 findings in the next 80 planned commits. A first lesson also creates the skill and adds `lessons` to every `[[skills]]` entry's `use`.
- **A check in place of a lesson**, when findings of the lesson's kind come from three or more
  tasks within the 20 commits after it landed: a lint rule, a type change or a test that fails on
  the mistake, as the scan in `tests/test_contracts.py` does for the parameter limit, with its rule
  in `tests/parameter_counts.py`, removing the lesson once the check lands.
- **Removing a lesson** only for one of three reasons: the list is full and a new, more useful
  lesson needs its place; an automatic check now catches its mistake; or it's no longer true of
  the code. It never suggests removing a lesson because its kind has had no findings for a number
  of commits, since a lesson that works looks the same as one nobody needs.
- **A planner change instead**, when the filed tasks' prompts or the commits the findings were on
  show the planner never asked for what was missed.

When nothing repeats it suggests nothing, and completes saying how many suggestions it made.

## Its suggestions are drafts

The role sets `suggestions = "draft"` (see [A role's fields](../configuration/role-fields.md)),
so each `suggest_task` suggestion is added as a draft task in its review's batch, for you to
accept (see [Reviews orbit queued](booked-reviews.md#draft-suggestions)). A coder makes the
change only once you accept it, so nothing the lessons writer drafts runs unseen.

## The lessons trigger

The shipped `lessons` trigger queues it (see [The built-in triggers](../triggers/built-in.md)).
It counts the landings of your tasks and the planner's (`when = { origin = ["manual",
"planner"] }`) and fires every ten (`every = 10`), its prompt from `lessons.md`. Its
`suggestions-pending` guard holds it back while a task a review suggested, or a review orbit
queued, is still to run or running; held back, it stays due and fires on the first landing it
counts after. The lessons writer's own drafts don't hold it back, as a draft isn't queued (see
[Guards](../triggers/guards.md)). Its agents share the `lessons` tab.

Its template names `{last_run}`, so it is a review of its own (see
[Commit-count triggers](../triggers/commits.md)): its task is booked as a whole-codebase review,
whose suggestions form a batch at round 1 under `super_review_suggestions`. It keeps the full
commit it last ran at by its name, beside the knowledge reviews' commits in the repository's
`reviews` record, so the record carries on across sessions and restarts. Its prompt names that
commit, telling the agent to call `list_findings` with `since` set to it, or says it is the first
run, to call `list_findings` without `since` and read only the window its instructions give; and it
lists the commits since it under
`Commits since the last lessons run:`. It samples nothing, moves no rotation, and leaves the super
review's commit, count and sample, and the knowledge reviews' commits, as they were.

`manual = true` and `label = "Lessons"` put it in the Catalog: `FireTrigger` with `lessons` fires
it at once at the base branch's latest commit, whatever its `when` and guards, its count starting
again, as the knowledge review is fired by hand. Like the other reviews it needs reviews turned on;
without them firing it is refused with `Lessons need reviews turned on, inside a git repository.`

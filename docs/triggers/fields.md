---
type: concept
title: A trigger's fields
description: Each field a [triggers.<name>] table can set, from on, role and prompt to tab, place, paths and cron.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/external/triggers/triggers.toml
---

# A trigger's fields

A `[triggers.<name>]` table sets these:

- `on`: the event it fires on (see [Events](events.md)); a trigger of your own must set it.
- `role` and `prompt`: the role of the task it queues, and the task's prompt: one line ending in
  `.md` is the path of a Markdown file under `.orbit/` whose text is the prompt
  (`prompt = "triggers/tidy.md"` reads `.orbit/triggers/tidy.md`), and anything else is the text
  itself, as a role's `instructions` are. A project's `prompt` replaces a shipped template whole.
  The prompt is a template, its variables in braces (see [Template variables](variables.md)).
  `role` may be a list of roles, as `super-review`'s is
  (`role = ["style-reviewer", "drift-reviewer", "scaling-reviewer"]`): one firing then queues a
  task for each enabled role in it, in its order, all from one rendering of the prompt and judged
  by its guards once, as the board stood before any of them; `not-queued` holds it back while a
  task of any of its roles waits, and `raised-finding` lets through only the roles that raised one
  of the batch's findings. `orbit config show` and the reference config show a list as a list.
- `checks`: in place of a role, the checks it runs rather than queue a task: a named set (see
  [Check sets](../verification/check-sets.md)), run each time the trigger fires, or as you fire
  it by hand, shown in the verification panel and as `checker`, not in the task list.
  `"scenarios"` names Orbit's own set of hidden scenarios, known with no step in it (see
  [Hidden scenarios](../verification/scenarios.md#running-them)). `"task-checks"`, and `"gate"`, the task checks' old name, are refused as the config loads
  (`triggers.at-open.checks = "task-checks" was removed: every task runs the task checks, and the
  habitat's proof runs them when the habitat is built; delete this trigger from your
  config.toml.`): such a trigger ran nothing once the habitat's proof replaced the startup check
  (see [The startup check](../verification/startup-check.md)). A trigger has a role or `checks`,
  not both; a role needs a prompt, and `checks` takes none.
- `when`: the events it takes, by their fields, each a value or a list of values, such as
  `when = { origin = ["manual", "planner"] }` for your own tasks' and the planner's; left out,
  every one.
- `guards`: the named rules that may hold it back (see [Guards](guards.md)).
- `every`: with `on = "commits"`, how many matching landings it fires after; left out, every
  one (see [Commit-count triggers](commits.md)).
- `manual` and `label`: whether you can fire it yourself, and what it's called where you do; a
  manual trigger needs a label.
- `draft`: whether its task is added as a draft, for you to accept.
- `enabled`: whether it fires at all.
- `tab`: the conversation tab its agents share, a plain name (letters, digits, `-` and `_`; one
  such as `"a b"` is refused, naming the trigger), labelled with it, such as the shipped lens
  reviews', `merge-pass`'s and `super-fix-review`'s `review`, and `super-review`'s and
  `super-merge-pass`'s `super-review`; left out, each agent shows under its role's tab or a tab of
  its own (see [The web app's conversation tabs](../web/tabs.md)).
- `place`: where the tasks its merge pass files go: `"next"`, right after the running task,
  behind the review suggestions queued at the front, or `"end"`, at the end of the queue (see
  [Where fixes go](../reviews/fix-placement.md)); left out, `"end"`. The shipped `merge-pass` is
  `"next"` and `super-merge-pass` `"end"`. Any other value is refused, naming the trigger
  (`triggers.merge-pass.place: must be "next" or "end".`); on a trigger whose tasks can't suggest,
  it's accepted and has no effect.
- `paths`: with `on = "task_landed"`, the globs of the paths a commit must change for the trigger
  to fire; left out, every commit (see [Path filters](paths.md)).
- `cron`: with `on = "schedule"`, when the trigger fires, as a five-field cron expression (see
  [Scheduled triggers](schedules.md)).

What's refused as the configuration loads is in [Changing and adding triggers](configuring.md).

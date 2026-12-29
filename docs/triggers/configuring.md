---
type: concept
title: Changing and adding triggers
description: How .orbit/config.toml changes a shipped trigger or adds one, what's refused as it loads, and the super_review_every alias.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/domain/layers.py
  - src/orbit/agent/external/built_in_triggers.py
  - src/orbit/agent/external/reference/config.toml
---

# Changing and adding triggers

The project file's `[triggers.<name>]` changes the fields it sets of a shipped trigger, the rest
staying the package's, or adds a trigger of its own after the shipped ones:

```toml
[triggers.super-review]
every = 5                       # a super review every 5 commits; the rest as shipped

[triggers.tidy-up]
on = "task_finished"
role = "coder"
prompt = "triggers/tidy.md"     # .orbit/triggers/tidy.md
```

Your `config.toml` can't set triggers, as they'd differ by machine: a `[triggers.<name>]` there is
refused, naming the file (`triggers: belongs in the project's .orbit/config.toml; …`). A trigger's
name is a plain name, as a role's is.

The reference config shows each shipped trigger's table commented out after the roles, every
field under its description, and `orbit config show triggers.bugs-review` lists one trigger's
fields with their layers (see
[Seeing the configuration in effect](../configuration/config-show.md)).

## Roles Orbit doesn't know

A `[triggers.<name>]` table for a trigger Orbit doesn't ship and without `on` is taken for a
trigger another version of Orbit ships: it's skipped whole, with one warning naming its key (see
[Settings Orbit doesn't know](../configuration/project-config.md#settings-orbit-doesnt-know)),
`.orbit/config.toml: Orbit doesn't know triggers.made-up, so it's skipped. Check the spelling, or update Orbit if a newer version added it.`; with `on`, it's
the project's own trigger, as above.

A name in a project trigger's `role` or its `when.role` that isn't a role, neither Orbit's, a
personal one nor the project's own left after skipping (see
[A project's own roles](../configuration/project-roles.md#a-role-orbit-doesnt-know)), is dropped,
with a warning per name in the form `"made-up" in triggers.tidy-up.role`. A list keeps its known
names in order, and a name written as a string stays a string. When `role` or `when.role` has no
name left, the project's whole table is skipped, its warnings the per-name ones, so a new trigger
is gone and a shipped one runs as shipped: dropping only `when.role` would make the trigger fire
for every role. The shipped triggers themselves still refuse a role that isn't one.

## What's refused

A trigger is refused at load, naming the file, the trigger, the field and the value, for an
unknown event, guard or `when` field
(`triggers.tidy-up.on: someday isn't an event; the events are session_started, …`), a
variable its event doesn't give (`triggers.tidy-up.prompt: {diff} isn't a variable of
task_finished; its variables are {trigger}.`) or, for a trigger fired by hand (a built-in, or a
project's own with `manual = true`), that the event it fires with by hand doesn't give (see
[The built-in triggers](built-in.md) and
[Firing a trigger by hand](commits.md#firing-a-trigger-by-hand)), `every` without
`on = "commits"`, `manual = true` without a `label`, neither a role nor `checks` or both, a role without a prompt, or `checks` with
one. A list of roles refuses a role listed more than once (`triggers.tidy-up.role: style-reviewer is
listed twice.`); an empty one is refused (`triggers.tidy-up.role: a list of roles names at least
one.`). A trigger whose `checks` names a background set, one that says `background`, on or off, is
refused (`triggers.nightly.checks: mutation is a background set, which runs without a trigger.`;
see [Background sets](../verification/background-sets.md)).

So is `review-rounds` on a trigger that isn't on `task_landed`
(`triggers.tidy-up.guards: review-rounds needs on = "task_landed".`), as is `code-changed`
(`triggers.tidy-up.guards: code-changed needs on = "task_landed".`), `bundle-present` on a
trigger that isn't on `commits` (`triggers.tidy-up.guards: bundle-present needs on = "commits".`),
`scenario-ready` on a trigger on neither `task_landed` nor `scenario_saved`
(`triggers.tidy-up.guards: scenario-ready needs on = "task_landed" or "scenario_saved".`),
and `raised-finding` on a
trigger that isn't guarded by `review-rounds` and on `task_landed`, since only those hear a
batch's review (`triggers.tidy-up.guards: raised-finding needs review-rounds and on =
"task_landed".`), or on one running a set, which has no role to narrow
(`triggers.tidy-up.guards: raised-finding needs a role; a trigger running a set has none.`).

So is a `when` value its field never takes, alone or in a list: a `role` that isn't one (a
disabled one is), a `verification` other than `configured` or `missing`
(`triggers.tidy-up.when: missng isn't a value of verification; its values are configured,
missing.`), a `findings` other than `some` or `none`, or a `review` other than `commit`, `batch`,
`super` or `set` on `reviews_finished`, or other than `commit` or `batch` on `task_landed`
(`triggers.tidy-up.when: nothing isn't a value of review; its values are commit, batch.`), or a
`status` other than `passed` or `failed` on `set_finished` (`triggers.mutation-report.when: maybe
isn't a value of status; its values are passed, failed.`), while `origin`,
`task_finished`'s `status` and `set_finished`'s `set` take any value: a `set` naming no set, as
after a rename, simply never matches. `verification = "off"`, which only `--no-verify` gave before
it was removed, is refused as removed (`triggers.tidy-up.when.verification = "off" was removed:
set up verification with the planner.`). A trigger on `startup_check_failed`, the event the
startup check raised before the habitat's proof replaced it, is refused as removed likewise, as
are the `[triggers.startup-check]` and `[triggers.startup-fix]` tables and a trigger whose
`checks` is `"task-checks"` or `"gate"`, the task checks, which no trigger runs any more (see
[The startup check](../verification/startup-check.md)). The `tab`, `place`, `paths` and `cron` fields' refusals
are with their fields (see [A trigger's fields](fields.md), [Path filters](paths.md) and
[Scheduled triggers](schedules.md)).

A trigger whose role is disabled loads, and never fires; one listing roles fires while any of them
is enabled.

## `super_review_every`

`super_review_every` stays for this version as an alias for `[triggers.super-review] every`: set
in `.orbit/config.toml`, it's the super review's `every` unless the trigger sets its own, which
wins, and either way the workspace's startup notices say
`super_review_every is moving to [triggers.super-review] every; set it there.`. The super review
falls due every `every` commits, as [Super reviews](../reviews/super-reviews.md) says.

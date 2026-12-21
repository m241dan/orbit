---
type: concept
title: The startup check
description: The startup check is gone, replaced by the habitat's proof, which runs the setup and the task checks in its containers; its triggers and event and a trigger's `checks = "task-checks"` are removed, a config still naming them is told so, and what sessions saved of it still reads.
covers:
  - src/orbit/agent/domain/config_errors.py
  - src/orbit/agent/domain/triggers.py
  - src/orbit/protocol/deprecated.py
---

# The startup check

There's no startup check any more. Orbit once ran the task checks in the background as a
workspace opened, so a broken setup showed up before the first task; habitats are always on now,
and the habitat's proof, which runs the setup and the task checks in its containers, does that
job (see
[Building and proving habitats](../habitats/building.md#in-place-of-the-startup-check)).

## What went with it

The built-in `startup-check` and `startup-fix` triggers, the `startup_check_failed` event with
its `step` field and `{step}` variable, and the `startup-fix.md` template are removed. A project
file or user config that sets anything under `[triggers.startup-check]` or
`[triggers.startup-fix]` is refused at load, naming each (`triggers.startup-check was removed:
the habitat's proof runs the setup and the task checks now; delete this trigger from your
config.toml.`), and so is a project's own trigger on the event (`triggers.mend.on =
"startup_check_failed" was removed: the habitat's proof runs the setup and the task checks now;
delete this trigger from your config.toml.`), as is a landed one when orbit reads the checks
again. Deleting the table is all there is to do.

A trigger's `checks` no longer takes `"task-checks"`, which the `startup-check` trigger set, nor
`"gate"`, its old name: once the startup check went, such a trigger fired only on
`session_started` and ran nothing. One still setting either is refused at load likewise
(`triggers.at-open.checks = "task-checks" was removed: every task runs the task checks, and the
habitat's proof runs them when the habitat is built; delete this trigger from your
config.toml.`). The domain's `REMOVED_VALUES` holds each value a trigger's keys no longer take,
the event and these two, with what its config is told. A trigger whose `checks` names a
[named set](check-sets.md) runs that set as before.

## What a session saved of it

A session's log that holds a `StartupChecked` event still reads, and a frontend showing it still
shows how that check went: the event is deprecated, not removed (see
[Compatibility](../protocol/compatibility.md#deprecated)). A task the `startup-fix` trigger
added, whose origin is `startup-fix`, stays on its session's list as it was saved, a draft still
yours to accept or remove: it's a coder's task like any other, and its origin names a trigger
that's no longer configured, as a task's does once you delete the trigger that added it.

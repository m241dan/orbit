---
type: concept
title: Scheduled triggers
description: The schedule event and a trigger's cron, how schedules run while a workspace is open, and catching up once on missed times.
covers:
  - src/orbit/agent/domain/cron.py
  - src/orbit/agent/domain/schedules.py
  - src/orbit/agent/application/schedules.py
  - src/orbit/agent/external/local_zone.py
---

# Scheduled triggers

A trigger with `on = "schedule"` fires on its `cron`, a five-field cron expression (minute, hour,
day of month, month and day of week, such as `"0 3 * * *"` for 3 every night or
`"*/30 9-17 * * mon-fri"` for every half hour of a working day), read in the machine's local time
zone, daylight saving included: a time the clocks skip comes due as they go forward, and one they
repeat comes due once. A `schedule` trigger needs it (`a schedule trigger needs cron.`), any other
trigger is refused one (`cron needs on = "schedule".`), and an expression that isn't one is
refused quoting why, as [cronsim](https://github.com/cuu508/cronsim) reads it
(`cron = "nope" isn't a cron expression: Wrong number of fields.`), as is one that never comes due
(`cron = "0 0 */30 2 1#5" never comes due.`), each naming the trigger. No shipped trigger is
scheduled. `schedule` has no `when` fields, and gives only `{trigger}`.

A `schedule` trigger fires at each time its `cron` comes due while its workspace is open, as any
event fires its triggers: its tasks wait in their lanes, as while the lane is busy or a runtime is
paused; a set it names runs, or runs once more if it's running already. A machine asleep doesn't
count the time it sleeps in a wait, so a schedule looks at the time at least every five minutes,
and a trigger that came due while the machine slept fires within five minutes of its waking.

Each workspace open runs its own schedules, from the triggers it opened with, so a changed `cron`
takes effect as the workspace next opens, and closing the workspace stops them. The time each last
fired is kept per repository, beside the super review count, so it carries on across sessions and
restarts. A read-only orbit fires none, and keeps no times, until it takes the repository over
(see [Owning the repository](../workspaces/owning-the-repository.md)), when its schedules start as
on opening.

## Missed times

As orbit opens a workspace, after the `session_started` triggers, a `schedule` trigger that came
due since it last fired, while orbit was closed or the machine slept, fires once, however many
times it was missed, then keeps its schedule; one orbit sees for the first time fires first at its
next time, never for times before orbit knew it. This one runs the set `mutation` every night, and
once as orbit opens the morning after a night the laptop was shut:

```toml
[triggers.nightly-mutation]
on = "schedule"
cron = "0 3 * * *"
checks = "mutation"
```

Firing once rather than skipping keeps a laptop closed nightly running its nightly set, without
missed runs piling up; the
[lens reviews and schedules plan](../plans/00042-feature-lens-reviews-and-schedules.md) records
this and the choice of cronsim.

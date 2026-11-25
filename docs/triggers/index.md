# Triggers

- [Triggers](triggers.md): what a trigger is, the events orbit's own work fires, and queuing a
  task or running checks.
- [The built-in triggers](built-in.md): the triggers orbit ships, what each fires on and does.
- [A trigger's fields](fields.md): every field a `[triggers.<name>]` table can set.
- [Events](events.md): the events, their `when` fields and variables, and how an event fires its
  triggers.
- [Guards](guards.md): the named rules that may hold a trigger back.
- [Template variables](variables.md): what each variable a prompt template can use holds.
- [Commit-count triggers](commits.md): counting landings, firing a trigger by hand, and when the
  super review can be fired.
- [Path filters](paths.md): the globs a commit must change for a `task_landed` trigger to fire.
- [Scheduled triggers](schedules.md): `cron`, schedules while a workspace is open, and missed
  times.
- [Changing and adding triggers](configuring.md): overriding shipped triggers, adding your own,
  what's refused, and the `super_review_every` alias.

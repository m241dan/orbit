---
type: concept
title: How much the store keeps
description: The [storage] settings that cut long text fields of stored events and trim each session's event log.
covers:
  - src/orbit/agent/domain/storage.py
  - src/orbit/agent/external/user_config.py
  - src/orbit/agent/application/outbox.py
  - src/orbit/agent/external/sqlite_log.py
---

# How much the store keeps

The `[storage]` table of your own `config.toml`, in the config directory (see
[Where orbit keeps things](where.md)), sets how much of each session the store keeps:

```toml
[storage]
tool_output_kb = 64   # the longest text field a stored event keeps whole
session_log_mb = 0    # the most of a session's event log to keep
```

Both values are the defaults, and 0 means unlimited: a session keeps its whole conversation unless
you set a limit.

## Long text fields

A stored event's text fields (tool outputs and arguments, the planner's and agents' messages)
longer than `tool_output_kb` keep their first and last half of it, around a marker such as
`… 182 KB cut by orbit's tool_output_kb …`; what the conversation shows live is never cut, only
what's kept for later.

## Trimming a session's log

By default a session's log is never trimmed, so its whole history stays for you to page through and
for agents to learn from. Each `TasksChanged` an orbit before protocol version 7 logged holds the
whole task list and can pass 12 MB, so in a session with many tasks a limit is mostly spent on
those, at the cost of older conversation; a `TaskListChanged` holds only the tasks that changed and
every task's id, about 10 KB of ids on a board of 1,500 tasks.

With `session_log_mb` set, the log is trimmed.
After each batch of events it writes, orbit checks the size of each session it wrote to: a session
whose stored events come to more than `session_log_mb` has its oldest events deleted until they
come to under 90% of it, so the newest are kept and it isn't trimmed again with every event. The
newest event is always kept, even one bigger than that on its own. Other sessions are untouched.
Paging back through a trimmed session ends at the line "Older events were removed
(session_log_mb)", and a frontend reconnecting from before the removed events gets the session
afresh (see [The conversation a session keeps](../sessions/event-log.md)).

## Invalid settings

An unknown key in `[storage]`, or a value that isn't a whole number of 0 or more, stops
whichever orbit starts the backend, such as `orbit serve`, with status 2 and a message naming
the file and the key; other tables are ignored,
for later orbits' settings.

The [event log plan](../plans/00008-feature-event-log.md) records why the limits are what they
are.

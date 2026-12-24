---
type: concept
title: The control-plane stream
description: Watch, and the AgentsChanged and UsageTotals events that tell a watching connection what runs and what turns have cost across every workspace served.
covers:
  - src/orbit/agent/application/control_stream.py
  - src/orbit/protocol/events.py
  - src/orbit/agent/domain/usage_totals.py
  - src/orbit/agent/external/sqlite_usage.py
  - src/orbit/agent/application/usage_recorder.py
---

# The control-plane stream

A connection receives the optional streams it watches, none until it says otherwise.
`Watch(streams)` sets them, in place of those it watched before: `["control_plane"]` turns the
control-plane stream on and `[]` turns every stream off. It's a control-plane command, its
envelope's `workspace` `null`, and any connection welcomed may send it, attached or not. A stream
there's none of is refused with `unknown`, naming those there are, and changes nothing: `No
stream 'nope'; the stream is control_plane.`

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"d94f21","session":null,"payload":{"type":"watch","streams":["control_plane"]}}
```

The control-plane stream tells what runs across every workspace served, in two events. As the
connection starts watching, it gets both, then the Watch's `CommandAccepted`; watching it again
sends nothing more.

- `AgentsChanged(agents)`: every agent running in any workspace, oldest first, each an
  `AgentRef(workspace, session, agent_id, role, task_id)`, as the workspace's `AgentStarted`
  named it, a named set's run and the planner included. It's sent whole again whenever an agent
  starts or exits in any workspace.
- `UsageTotals(workspaces, total)`: what turns have cost, each a `today` and a `lifetime`
  `Usage` with tokens of each kind, `cost_usd` and `credits` (`turns` and `duration_ms` aren't
  counted). A `Usage`'s `credits` are what a runtime that charges in credits, such as Kiro,
  reports, kept apart from its dollars rather than converted; they were added to version 2,
  defaulting to 0, as a Claude turn's always are. In the totals, `workspaces` has one
  `WorkspaceUsage(workspace, today, lifetime)` per workspace that recorded any, and `total`
  adds them up. Today starts at midnight in the server's local time; the
  lifetime counts every turn recorded, sessions since deleted included, and what sessions spent
  before turns were recorded. Every turn charged to a session is recorded as a row in the usage
  ledger, one whose agent orbit didn't launch too, under no role and no model; what each session
  had spent beyond its rows when the ledger's backfill migration ran is one more row of its own,
  dated 1970 so it counts in no today. A workspace closing writes the rows still waiting, for up
  to five seconds and not while the session is halted; a turn whose row it leaves unwritten is
  still in the spend saved with its session, and when that session next opens, whatever its saved
  spend holds beyond its rows is recorded as one more such row, after any rows still waiting, so
  no turn charged to a saved session goes missing from the lifetime and none counts twice. The
  ledger's rows are the only source of the totals, so a session saved with a turn's cost before
  that turn's row is written isn't counted twice. It's sent again after each turn finishes, once
  its usage is
  recorded, and after a `RemoveWorkspace` with `purge`, which deletes the workspace's turns and
  sessions. When the totals can't be read, an `ErrorOccurred` coded `internal` saying why is
  sent in their place.

  The backend adds the totals up from the usage ledger once, when the first connection starts
  watching, and again after a purge or a failed read; in between it keeps them running, adding
  each turn's recorded usage to its workspace's today and lifetime and to the total, and
  emptying today when a turn or a watcher arrives after midnight, so a turn costs no rescan of
  the ledger. A read afresh adds up the same rows the running totals added, so the two agree.

Both reach only the connections watching the stream, carry no workspace and no session, and
aren't logged. Workspaces and sessions changing reach every connection as before, in the
`Catalog` and `SessionStateChanged` (see [Session state](session-state.md)), whether it watches or
not.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"seq":58,"session":null,"payload":{"type":"agents_changed","agents":[{"workspace":"4f1c2a9e","session":"20261018-0801","agent_id":"agent-3","role":"coder","task_id":"2"}]}}
```

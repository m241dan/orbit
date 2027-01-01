---
type: concept
title: Envelopes
description: The CommandEnvelope and EventEnvelope every message travels in, with their command ids, seq numbers, sessions, workspaces and trace context.
covers:
  - src/orbit/protocol/envelope.py
  - src/orbit/agent/application/outbox.py
---

# Envelopes

Every message travels in an envelope. The envelope's own fields come first, then `payload`,
which holds the command or event itself, with its `type` naming which one it is.

A command travels in a `CommandEnvelope`:

- `command_id`: a non-empty string the sender chooses, such as a random hex id. The backend
  doesn't check that it's unique; it copies it into the command's outcome, so the sender can match the two.
- `session`: the session the command is for. It's optional: `null` means the session the
  connection views (see [Attaching](attaching.md)), the open session unless it attached to
  another. A command naming any other session is refused with `wrong_session`.
- `workspace`: the id of the workspace the command is for, as the `Catalog` gives it. It's
  optional: `null` means the workspace the connection is attached to. A command naming a
  workspace that isn't served is refused with `unknown`, and one naming a workspace served but
  not the one attached with `wrong_session`, naming both, but for `Attach`, which moves the
  connection there (see [Attaching](attaching.md)). The control plane's own commands,
  `AddWorkspace`, `RemoveWorkspace`, `Watch`, `ListDirectory`, `StartBatch`, `StopBatch`,
  `ResumeBatch`, `DeleteBatch`, `BuildHabitat`, `ConfirmHabitat` and `EditContract`, are for no
  workspace, and carry `null`.
- `traceparent` and `tracestate`: W3C trace context. They're optional, aren't checked, and
  orbit's frontends don't set them yet.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"9c41e7","session":null,"payload":{"type":"remove_task","task_id":"t3"}}
```

An event travels in an `EventEnvelope`:

- `seq`: the event's place in the backend's stream, counted from 1. There's one counter per
  control plane, shared by every workspace and session, so one session's events can have gaps
  between them.
  With a store, it carries on past the highest `seq` the store has ever logged or reserved,
  and again when a saved session is opened, past any another orbit logged or reserved since.
  The store reserves them a block at a time (`SEQ_BLOCK`, 100), ahead of their being handed out,
  so a `seq` is never handed out twice, even once the events that had it are deleted, or when
  they were never logged, as the control plane's own aren't, and even while no workspace is
  served. `orbit serve`'s workspaces share one store, so each block is reserved in it once;
  should that fail, it's reserved with the next block, or as the server stops. A local orbit's
  store, while it's halted, reserves the block once it resumes.
- `session`: the session the event belongs to. The event's type decides it: the types in
  `SESSIONLESS_EVENTS` (`UsageChanged`, `Catalog`, `SessionStateChanged`, `HabitatChanged`,
  `HabitatProgress`, `WorkspaceCloning`,
  `BatchChanged`, `BatchDeleted`, `BatchFinished`, `AgentsChanged`, `UsageTotals`, `DirectoryListing`, `ReportsListed`, `ReportShown` and `MemoryUse`)
  belong to no session, carry `null` and are never logged, and every other event carries the
  open session's id, but for the answers to a connection viewing another session (its
  `Snapshot`, `ScenarioShown`, `FindingShown`, `CommandAccepted` and `CommandRefused`), which carry that session's id and are
  never logged. A connection's first `Attach` is answered as a part of its greeting, stamped as
  the open session: its `CommandAccepted` carries the open session's id, and only its `Snapshot`
  the id of the session it views. Events stamped by the control plane carry no session either,
  whatever their type: those answering a connection attached to no workspace yet, or no longer
  (one detached as its workspace was removed), such as its `Welcome`, the `CommandRefused`
  saying `Send Hello first.`, and the `CommandAccepted` of a `Watch`, `ListDirectory`,
  `AddWorkspace`, `ReadMemoryUse` or `StartBatch` sent before `Attach`, carry `null`, and their `workspace` is
  `null` too. Every event of a session is kept in the store's event log but for
  `CONNECTION_EVENTS` (`Welcome`, `Catalog`, `Snapshot`, `HistoryPage`, `AgentsChanged`,
  `UsageTotals`, `DirectoryListing`, `ReportsListed`, `ReportShown`, `ScenarioShown`,
  `FindingShown`, `MemoryUse` and `TaskShown`),
  which answer one connection or the connections watching a stream, and a connection's greeting (see
  [The handshake](handshake.md)).
- `workspace`: the id of the workspace the event belongs to, but for the control plane's own
  events, the types in `CONTROL_PLANE_EVENTS` (`Welcome`, `Catalog`, `UsageChanged`,
  `WorkspaceCloning`, `BatchChanged`, `BatchDeleted`, `BatchFinished`, `AgentsChanged`, `UsageTotals`,
  `DirectoryListing` and `MemoryUse`),
  which carry
  `null`, as does the `ErrorOccurred` telling of a failed clone (see
  [Workspaces](workspaces.md)), whose `session` is `null` too, and every event answering a
  connection attached to no workspace, whatever its type, as `session` says.
- `traceparent` and `tracestate`, as on commands. With telemetry on, every event carries the
  trace context of the span current as it's published, if there is one: a command's outcome, and
  what handling it published, that of the command's span.

```json
{"workspace":"4f1c2a9e","traceparent":null,"tracestate":null,"seq":42,"session":"20261018-0801","payload":{"type":"command_refused","command_id":"9c41e7","code":"busy","message":"Task t3 is running."}}
```

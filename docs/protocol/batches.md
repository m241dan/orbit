---
type: concept
title: Batches on the wire
description: StartBatch, StopBatch, ResumeBatch, DeleteBatch, BatchChanged, BatchDeleted, BatchFinished and the Catalog's batches, the messages a frontend starts, stops, resumes and deletes a batch and follows the server's batches with.
covers:
  - src/orbit/protocol/batches.py
  - src/orbit/agent/application/batches.py
  - src/orbit/agent/domain/batches.py
  - src/orbit/agent/application/workspace_source.py
---

# Batches on the wire

An `orbit serve` keeps the batches started on it (see [Running batches](../batches/running-batches.md)).
Any connection welcomed, attached or not, can start one; it's a control-plane command, its
envelope's `workspace` `null`.

`StartBatch(spec)` sends the batch whole, as a `BatchSpec`: its `name`, its repository list's
entries in `repos` (absolute paths on the server's host, or URLs), `parallel`, `hub` and
`stages`, each with `title`, `goal`, `done` and `handoff`. The server refuses it with `invalid`
when a path entry or the hub isn't absolute, or, with `..` and symlinks resolved, isn't inside its
`browse_root` (a repository's top level included), as it refuses `AddWorkspace`, such as `/etc is
outside the browsable root /code.` A `file://` entry's path, percent-decoded and its host ignored,
must be inside `browse_root` too; remote URLs are accepted as they are. It then checks the batch by the batch file's rules (see
[Batch files](../batches/batch-files.md)), reading what's at each path on its host, and refuses it
with `invalid`, giving the first error's message, such as `Stage Analyse has no done; say when its
goal is met.` or `The hub /code/findings isn't a git repository.` A name it keeps a batch under
already updates that batch (see [Running batches](../batches/running-batches.md#updating-a-batch)):
entries it lacks are appended, those the spec lacks dropped while `queued`, and it takes the
spec's `parallel`, `hub` and stages; once a repository has passed a stage, stages that don't only
add more at the end are refused with `invalid`: `Stages can only be added at the end once a
repository has passed one.` A local
orbit refuses `StartBatch` with `invalid`: `A local orbit works on one repository; run orbit serve
to run batches.`

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"b1","session":null,"payload":{"type":"start_batch","spec":{"name":"bug-sweep","repos":["/code/one"],"parallel":4,"hub":null,"stages":[{"title":"Analyse","goal":"Survey it.","done":"A bundle describes it.","handoff":null}]}}}
```

Accepted, the batch is kept in the store as a `BatchSummary(name, spec, state, repos)`, each
repository a `RepoProgress(repo, workspace_id, stage, state, reason, phase, added)`: `queued` at
stage 0, phase 0, but for one a batch not `finished` lists already, which is `failed` with the
reason `in batch <name>`: the same entry, or a path to the same repository, by top level or
fingerprint. Its `state` is `running`, or `finished` at once when every repository failed so.
Then `BatchChanged(batch)`, the batch as it's now kept, and that one alone, reaches every
connection welcomed, attached or not, followed, for a batch that started `finished`, by its
`BatchFinished`, and the `CommandAccepted` follows. Every later change to a batch, such as a repository moving on, is told
the same way, one `BatchChanged` per change carrying only the batch changed, and a batch deleted
as `BatchDeleted(name)`; only the `Catalog` carries every batch kept. For a start that updated a batch kept, that `CommandAccepted` carries
`batch_update`, a `BatchUpdate(added, dropped, kept)` counting the entries appended, the
repositories dropped, and those kept though the spec no longer names them, as they had started;
it's `null` for a batch started anew, and a peer that doesn't know it drops it. The server keeps
its list in step with the store, and every frontend its list in step with the server's, by the
rules in `orbit.protocol.batches`: `put_batch`, by which a batch changed stays in its place and a
new one goes last, and `drop_batch`, by which a batch deleted goes and the others keep their
order.

Each time a change makes a batch `finished`, every repository `done`, `stuck` or `failed`,
`BatchFinished(name, done, stuck, failed)` follows that change's `BatchChanged` to every
connection welcomed, attached or not, counting the batch's repositories in each state. It's a
control-plane event, its envelope's `workspace` and `session` `null`, never logged, and sent once
each time the batch becomes `finished`: a batch that runs again and finishes again is told
again, and one finished already, or carried on finished after a restart, isn't.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"seq":42,"session":null,"payload":{"type":"batch_finished","name":"bug-sweep","done":90,"stuck":7,"failed":3}}
```

`StopBatch(name, mode)`, `ResumeBatch(name)` and `DeleteBatch(name)` act on the batch kept as
`name`; each is a control-plane command too, refused `unknown` for a name the server keeps no
batch under (`No batch named nope.`) and `invalid` by a local orbit, and each change is followed
by `BatchChanged`, or for `DeleteBatch` `BatchDeleted`, before the `CommandAccepted`. `StopBatch` makes a running batch `stopped`,
its `mode` `finish` (the default) letting its running phases finish and `now` cancelling their
work too; `ResumeBatch` makes a batch not running `running` again. Stopping a stopped batch is
accepted with its record unchanged, its running repositories' wake-ups disarmed and, `now`,
their work cancelled again; resuming a running one is accepted and changes nothing. `DeleteBatch` is refused `busy` for a
running batch, `Stop the batch first.`; otherwise the batch is no longer kept, its sessions are,
and the workspaces it added (`added`) stop being served, but for those the server won't remove,
being busy or viewed. What each does to the repositories is in
[Running batches](../batches/running-batches.md).

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"b2","session":null,"payload":{"type":"stop_batch","name":"bug-sweep","mode":"now"}}
```

A batch's `state` is `running`, `stopped` or `finished`; a repository's is `queued`, `waiting`,
`cloning`, `running`, `stuck`, `done` or `failed`. `added` says whether the batch's own
`AddWorkspace` served the repository's workspace. A `BatchSummary` also carries how its handoffs to
its hub stand (see [Handoffs to a batch's hub](../batches/handoffs.md)): `handoffs`, a
`HandoffCounts(queued, landed, failed)`, `handoff_queue`, the prompts still to be added to the
hub, in order, and `handoff_tasks`, the ids of the hub's tasks added and not yet landed or failed.
Each defaults to empty or zero, so a record or a peer without them reads as a batch with no
handoffs.

The `Catalog` lists the batches kept in `batches`, so a connection greeted later sees them too;
it's empty on a local orbit, and for a peer that doesn't send it. A batch the store can't read is left out, and
when the store can't be read at all the list is empty, so a `Hello` is still welcomed; a
`StartBatch` meanwhile is refused as `internal`. As a frontend applies each `BatchChanged` and
`BatchDeleted` to the list it was greeted with, the control plane remembers that a `Catalog` went
out without its batches, and once a later change is kept, follows its `BatchChanged` or
`BatchDeleted` with a fresh `Catalog` listing every batch, before the command's answer and any
`BatchFinished`, so no frontend goes on listing only the batches changed since.

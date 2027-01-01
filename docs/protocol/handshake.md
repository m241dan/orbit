---
type: concept
title: The handshake
description: How every stream opens with Hello, what Welcome and the Catalog carry, the Snapshot and the rest of the greeting a connection's first Attach gets, and how switching sessions resends them.
covers:
  - src/orbit/protocol/commands.py
  - src/orbit/protocol/events.py
  - src/orbit/protocol/names.py
  - src/orbit/agent/application/handshake.py
  - src/orbit/agent/application/views.py
  - src/orbit/agent/application/host_views.py
  - src/orbit/agent/domain/catalog.py
  - src/orbit/agent/application/control_plane.py
---

# The handshake

Every stream opens with a `Hello` command:

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"3f2a90","session":null,"payload":{"type":"hello","client":"orbit-tui 0.1.0","protocol_version":7,"since":null}}
```

`client` names the frontend, `protocol_version` is the major version it speaks
(`PROTOCOL_VERSION`, now `7`), and `since` is the last `seq` it saw, if it's reconnecting (see
[Sequencing and reconnecting](sequencing.md)). Version 3 removed proposals of checks: the
`ChecksProposed` and `ProposalDecided` events, the `DecideProposal` command and the Snapshot's
`proposals`. A `checks_proposed` or `proposal_decided` event a session logged before is skipped,
silently, whenever the log is read, as any event of a type this orbit doesn't know is.
Version 4 replaced `BatchesChanged`, which carried every batch kept whenever one changed, with
`BatchChanged`, carrying the one batch changed, and `BatchDeleted` (see
[Compatibility](compatibility.md) and [Batches on the wire](batches.md)). Version 5 added the
step status `reused`, and version 6 gave `VerificationFinished` one `result` in place of
`passed` and `run` (see [Verification events](verification-events.md)). Version 7 replaced
`TasksChanged`, the whole task list, with `TaskListChanged`, what changed in it, and removed
`StartupChecked` (see [Tasks](tasks.md) and [Compatibility](compatibility.md)). `brief_tasks`, false by
default, asks for finished tasks with their titles alone (see [Tasks](tasks.md)).

The backend publishes nothing but refusals before `Hello`: a command other than `Hello` sent
before it is refused with `invalid`, and so is a second `Hello`. A `Hello` naming a version the
server doesn't speak is refused with `incompatible`, its message naming the version asked for and
every version the server speaks, as `word_unsupported_version` in `orbit.protocol.names` words
it, and nothing more is sent on that stream. The server speaks its
own `PROTOCOL_VERSION` and the one before it, never older than version 7
(`OLDEST_PROTOCOL_VERSION`), so today only 7: `SUPPORTED_PROTOCOL_VERSIONS`, worked out by
`list_supported_versions` in `orbit.protocol.names`. The handshake remembers the version a welcomed
`Hello` named. An app newer than the server is refused.

Because a server speaks the version before its own, every change keeps the previous version's
apps working: it prefers additions, which need no new version, and raises `PROTOCOL_VERSION` only
when the plan being built says so, keeping the previous version working in the same change (see
[Compatibility](compatibility.md#supported-versions) for the reasons).

## Welcome and the Catalog

Otherwise the backend answers `Hello` with `Welcome`, which carries the Hello's `command_id`
and the backend's `server_version`. `Welcome` is Hello's outcome: it takes the place of
`CommandAccepted`. A `Catalog` follows it: what exists, namely the workspaces served, each with
its id, label, path, sessions and `read_only`, true when another orbit owns its repository (see
[Read-only orbits](read-only-orbits.md)) and `managed`, true for a clone the server made from a
URL, whose directory purging it deletes, then the agents' roles, the triggers (see
[Trigger tabs](trigger-tabs.md)) and the lanes, each listed if any workspace served has it: a
role that's disabled (`enabled = false`) is left out, as are the triggers that queue only
disabled roles' tasks (`super-review` once its three lens reviewers are) and its lane, unless an
enabled role shares it. An agent role is `conversational` when the user can message it: the
planner, and any other enabled role with `conversation = true`, whose lane is listed too. Each
agent role also carries its `lane`, the one its tasks run in: its own, but for an enabled
`prover`, which carries the review lane while another review role is enabled there (see
[Lanes](../configuration/lanes.md#the-review-lane)), and the defaults of a task in it, its `model`,
`workspace_level`, `web`, `tool_access` and `effort`, as a `Settings` holds them, from the first
workspace served that has a role of that name; these were added to version 2, defaulting to the
`work` lane, the backend's model, `restricted` and no effort, and `workspace_level` and `web`
later, mapped to and from `tool_access` as a `Settings`' are (see [Settings](settings.md)). It's
`personal` when the user's own config defines it, rather than orbit or the project (a personal
role), in that first workspace; this was added to version 2 too, defaulting to false. It carries
the `runtime` its agents run on, such as `claude`, in that first workspace; this was added to
version 2 too, defaulting to `claude` (`DEFAULT_RUNTIME`, the runtime a message naming none
means). Its `usage_known` is false when that runtime doesn't report what its agents' turns cost,
so a frontend shows their usage as unknown rather than as nothing spent; this was added to
version 2 too, defaulting to true. Its `skills` are those the role gives its agents, by name, in
order; this was added to version 2 too, defaulting to none, so a frontend joined to an older
backend shows a task's own skills alone. Each workspace also carries its own `agents`: the roles
enabled there, each with that workspace's lane, defaults, runtime, `usage_known` and
`conversational` and `personal` flags, so a frontend offers the task editor the roles of the
workspace it's on, with that workspace's defaults, rather than the catalog's merged list; this
was added to version 2, defaulting to none. Each workspace also carries its `mapped_skills`: the
skills its project's `[[skills]]` entries `use`, in entry order, each once; this was added to version 2 too, defaulting to none. Each session carries its
state (see [Session state](session-state.md)). Last, `batches` lists the batches the server
keeps, none on a local orbit (see [Batches on the wire](batches.md)); this was added to version 3,
defaulting to none. Each workspace also carries its `background_sets`, each a `BackgroundSetEntry`
of its `name`, its `switch` (`on` or `off`), its `state` (a `BackgroundSetState`, an open set whose
known values are the `BACKGROUND_*` constants of `orbit.protocol`) and, for a run asked for, the
time it runs until, `asked_until`; and the Catalog carries the server's `background` settings, a
`BackgroundSettings` of whether background tests are `enabled` and how many run at once,
`max_at_once`, 0 for any number (see
[Background sets](../verification/background-sets.md#whats-shown)). Both were added to version 7,
defaulting to none, so an older frontend ignores them and a newer one joined to an older backend
shows no background sets.

## The first Attach

`Hello` attaches the connection to nothing, and nothing more reaches it until its first
`Attach(workspace, session)` (see [Attaching](attaching.md)); every command but `Attach` and the
control plane's own, `AddWorkspace`, `RemoveWorkspace`, `ListDirectory`, `StartBatch`,
`StopBatch`, `ResumeBatch`, `DeleteBatch`, `BuildHabitat`, `ConfirmHabitat`, `ReadMemoryUse` and
`EditContract`
(see [Workspaces](workspaces.md), [Browsing the server's directories](browsing.md),
[Batches on the wire](batches.md), [Habitats on the wire](habitats.md) and
[Pairs on the wire](pairs.md)) and `Watch`
(see [The control-plane stream](control-plane-stream.md)), sent before then is refused with
`invalid`. The first `Attach` is answered in this order:

1. `Snapshot`: the session as it stands, with its settings (the planner's), each conversational
   role's settings by role in `role_settings` (the planner's among them; added to version 2, so
   an older peer's Snapshot has none), the planner's `model_choices` with their `model_ids` (see
   `UpdateSettings` under [Settings](settings.md)), busy lanes (a flag for each lane the Catalog
   lists, by name: the work lane, the conversational roles', a disabled planner's only while an
   enabled conversational role shares it, and every other lane of the enabled task roles), tasks,
   verification steps (`steps`, under `steps_title` when they aren't the current task's, such
   as a named set's run, as `VerificationChanged` has them live, and
   `steps_output`: while a named set's failed run has the panel, the failing step's output,
   trimmed, as `VerificationChanged`'s `output` carries it; empty otherwise, and for an older
   peer), review status, running agents (each `RunningAgent` with the `tab` its `AgentStarted`
   carried, see [Trigger tabs](trigger-tabs.md), and its last progress `note` and `started_at`;
   see [Turns and agent runs](turns-and-agent-runs.md#open-requests-in-the-snapshot)), the consultations held for approval
   (`approvals`; see [Consultations](consultations.md)), the agents' calls to MCP tools held for
   approval (`tool_calls`; see [Held tool calls](held-tool-calls.md)) and its `transcript`: the
   session's last 500 logged events but those of `UNREPLAYED_EVENT_TYPES`, or fewer when they
   pass 4 MiB of logged JSON, the newest always kept (see
   [Paging through history](history.md)), oldest first, in the envelopes they were sent in, their
   `seq`s included, and, while the session is halted because a write to
   the store failed, its `storage_halt`: the explanation the halting `ErrorOccurred` carried (see
   `storage_failed` under [Codes](codes.md)), and `read_only`, as the Catalog has it for the
   session's workspace, with `ownership_offered`, true while an offer of the repository is open
   (see [Read-only orbits](read-only-orbits.md)), and what the session spent: `role_spent`, each
   finished turn's usage by its agent's role (a task agent's under its task's role), and
   `caused_spent`, a consulted turn's usage again under the role that asked and its consultant
   (`caused_spent[asker][consultant]`), both saved with the session and empty for an older peer.
   The session's total counts each turn once. `merge_holds` and `waiting_to_merge` are as
   `SessionStateChanged` has them (see [Session state](session-state.md)); empty for an older
   peer. `planner_depth`, `planner_depth_in_effect` and `planner_depth_default` are as
   `PlannerDepthChanged` has them (see `SetPlannerDepth` under [Settings](settings.md)); an older
   peer's read as none picked and `behaviour`. `habitat` is the workspace's habitat, as
   `HabitatChanged` has it, or none (see [Habitats on the wire](habitats.md)). `pairs` are the
   pairs of tasks with a side in the workspace, as `PairChanged` has them, empty for an older
   peer (see [Pairs on the wire](pairs.md)). `scenarios` are the session's hidden scenarios,
   oldest first, as `ScenarioChanged` has them, empty for an older peer (see
   [Scenarios on the wire](scenarios.md)). Attaching to the open session after a `Hello`
   whose `since` orbit can catch up from gets the open session's events after it here instead,
   in their original envelopes (see [Sequencing and reconnecting](sequencing.md)).
2. The latest `UsageChanged`, if usage was fetched yet. It carries the `runtime` whose
   subscription's usage limits it reports, `claude` for Claude's; this was added to version 2,
   defaulting to `claude` (`DEFAULT_RUNTIME`).
3. One-off notices, such as the workspace note, a missing verification setup, the warnings for
   what the config in use skips, leftover work or notes on a resumed session.
4. The Attach's `CommandAccepted`.
5. Live events, as things happen.

`Welcome`, the `Catalog`, steps 1 to 3, and an `ErrorOccurred` coded `internal` for any of them
that fails, are the connection's greeting: they reach that connection alone, never the others
already connected, and aren't logged, so another frontend reconnecting isn't sent them again.
An `orbit serve` starts each workspace's background work, such as detecting its habitat, as it
serves it, at start or once it's added, with no connection needed; a local `orbit-tui chat` starts
it as the first connection attaches.

Each frontend shows its own session picker from the Catalog, kept current by
`SessionStateChanged`, and attaches to the workspace it opens on: connected to an `orbit serve`,
the web app opens its workspace picker and attaches to the session picked in the workspace
chosen (see [The pickers](../web/pickers.md)).

`Welcome` only says the Hello was accepted; it's the `Snapshot` that marks the frontend's state
as current. The Snapshot is one event holding the session's whole state, rather than a burst of
state events, so a frontend replaces its state from it rather than merging (see
[the join handshake](../plans/00003-feature-join-handshake.md)).

## Switching sessions

Switching sessions works the way joining does: activating, starting or picking a session sends
a `Catalog` and then a `Snapshot` of the session now open (see [Activation](activation.md)). A
rename or delete sends a `Catalog`, as does taking over a read-only workspace (see
[Read-only orbits](read-only-orbits.md)). Each of these Catalogs, after a new session, an
activation, a rename or a delete, reaches every listening connection, not just the one whose
command made the change, so every frontend's picker follows new, renamed and deleted sessions;
the connection that asked gets it once, before its `Snapshot`. Every listening connection also
gets a Catalog when a workspace's background sets or the background settings differ from those
the last Catalog sent to them all carried; that Catalog is the last one with only those and the
batches kept replaced, its sessions as they were listed then. Orbit sends no Catalog when only a
session's state changes.
A frontend replaces the conversation it shows with every Snapshot's transcript, so joining
shows where the session left off and a switch shows the session switched to.
When the log can't be read, the transcript is empty, the Snapshot's `transcript_unread` says why
(it's empty otherwise, and for an older peer), and an `ErrorOccurred` coded `internal` follows the
Snapshot, saying the conversation's events couldn't be read and why. When the workspace's
[pairs of tasks](pairs.md) can't be read, another `ErrorOccurred` coded `internal` follows, saying
so.

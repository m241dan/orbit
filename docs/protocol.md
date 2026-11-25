---
type: concept
title: The orbit protocol
description: How a frontend talks to orbit's backend by sending commands and reading events.
---

# The orbit protocol

A frontend talks to orbit's backend by sending commands and reading events. This document says how
that conversation goes. The models in `orbit.protocol` define every message, and the generated JSON
Schema in `schema/protocol.schema.json` says what each one looks like on the wire. The decisions
behind all this are recorded in `docs/plans/00002-feature-envelope-and-outcomes.md`,
`docs/plans/00003-feature-join-handshake.md`, `docs/plans/00004-feature-wire-contract.md`, for the
transport, `docs/plans/00009-feature-serve-and-connect.md` and, for attaching to sessions,
`docs/plans/00010-feature-attach-and-lifecycle.md`, for workspaces and version 2,
`docs/plans/00015-feature-many-workspaces.md` and, for version 3,
`docs/plans/00049-feature-verification-through-planner.md`.

## Envelopes

Every message travels in an envelope. The envelope's own fields come first, then `payload`,
which holds the command or event itself, with its `type` naming which one it is.

A command travels in a `CommandEnvelope`:

- `command_id`: a non-empty string the sender chooses, such as a random hex id. The backend
  doesn't check that it's unique; it copies it into the command's outcome, so the sender can
  match the two.
- `session`: the session the command is for. It's optional: `null` means the session the
  connection views (see [Attaching](#attaching)), the open session unless it attached to
  another. A command naming any other session is refused with `wrong_session`.
- `workspace`: the id of the workspace the command is for, as the `Catalog` gives it. It's
  optional: `null` means the workspace the connection is attached to. A command naming a
  workspace that isn't served is refused with `unknown`, and one naming a workspace served but
  not the one attached with `wrong_session`, naming both, but for `Attach`, which moves the
  connection there (see [Attaching](#attaching)). The control plane's own commands,
  `AddWorkspace`, `RemoveWorkspace`, `Watch` and `ListDirectory`, are for no workspace, and
  carry `null`.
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
  The store reserves them a block at a time, ahead of their being handed out, so a `seq` is
  never handed out twice, even once the events that had it are deleted, or when they were
  never logged, as the control plane's own aren't, and even while no workspace is served.
  `orbit serve`'s workspaces share one store, so each block is reserved in it once; should
  that fail, it's reserved with the next block, or as the server stops. A local orbit's
  store, while it's halted, reserves the block once it resumes.
- `session`: the session the event belongs to. The event's type decides it: the types in
  `SESSIONLESS_EVENTS` (`UsageChanged`, `Catalog`, `SessionStateChanged`, `WorkspaceCloning`,
  `AgentsChanged`, `UsageTotals`, `DirectoryListing`, `ReportsListed` and `ReportShown`)
  belong to no session, carry `null` and are never logged, and every other event carries the
  open session's id, but for the answers to a connection viewing another session (its
  `Snapshot`, `CommandAccepted` and `CommandRefused`), which carry that session's id and are
  never logged. Every event of a session is kept in the store's event log but for
  `CONNECTION_EVENTS` (`Welcome`, `Catalog`, `Snapshot`, `HistoryPage`, `AgentsChanged`,
  `UsageTotals`, `DirectoryListing`, `ReportsListed` and `ReportShown`), which answer one connection or the connections watching a stream, and a
  connection's greeting (see [The handshake](#the-handshake)).
- `workspace`: the id of the workspace the event belongs to, but for the control plane's own
  events, the types in `CONTROL_PLANE_EVENTS` (`Welcome`, `Catalog`, `UsageChanged`,
  `WorkspaceCloning`, `AgentsChanged`, `UsageTotals` and `DirectoryListing`), which carry `null`, as does the `ErrorOccurred` telling of a failed clone
  (see [Workspaces](#workspaces)), whose `session` is `null` too.
- `traceparent` and `tracestate`, as on commands. With telemetry on, every event carries the
  trace context of the span current as it's published, if there is one: a command's outcome, and
  what handling it published, that of the command's span.

```json
{"workspace":"4f1c2a9e","traceparent":null,"tracestate":null,"seq":42,"session":"20261018-0801","payload":{"type":"command_refused","command_id":"9c41e7","code":"busy","message":"Task t3 is running."}}
```

## The handshake

Every stream opens with a `Hello` command:

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"3f2a90","session":null,"payload":{"type":"hello","client":"orbit-tui 0.1.0","protocol_version":3,"since":null}}
```

`client` names the frontend, `protocol_version` is the major version it speaks
(`PROTOCOL_VERSION`, now `3`), and `since` is the last `seq` it saw, if it's reconnecting.
Version 3 removed proposals of checks: the `ChecksProposed` and `ProposalDecided` events, the
`DecideProposal` command and the Snapshot's `proposals`. A `checks_proposed` or
`proposal_decided` event a session logged before is skipped, silently, whenever the log is read,
as any event of a type this orbit doesn't know is.

The backend publishes nothing but refusals before `Hello`: a command other than `Hello` sent
before it is refused with `invalid`, and so is a second `Hello`. A `Hello` naming another major
version is refused with `incompatible`, its message naming both versions, and nothing more is
sent on that stream.

Otherwise the backend answers `Hello` with `Welcome`, which carries the Hello's `command_id`
and the backend's `server_version`. `Welcome` is Hello's outcome: it takes the place of
`CommandAccepted`. A `Catalog` follows it: what exists, namely the workspaces served, each with
its id, label, path, sessions and `read_only`, true when another orbit owns its repository (see
[Read-only orbits](#read-only-orbits)) and `managed`, true for a clone the server made from a
URL, whose directory purging it deletes, then the agents' roles, the triggers (see
[Trigger tabs](#trigger-tabs)) and the lanes, each listed if any workspace served has it: a role that's disabled (`enabled = false`) is left out, as
are the triggers that queue only disabled roles' tasks (`super-review` once its three lens
reviewers are) and its lane, unless an enabled role shares it. An agent role is `conversational`
when the user can message it: the planner, and any other enabled role with `conversation = true`,
whose lane is listed too. Each agent role also carries its `lane` and the defaults of a task in
it, its `model`, `workspace_level`, `web`, `tool_access` and `effort`, as a `Settings` holds
them, from the first workspace served that has a role of that name; these were added to version
2, defaulting to the `work` lane, the backend's model, `restricted` and no effort, and
`workspace_level` and `web` later, mapped to and from `tool_access` as a `Settings`' are. It's `personal` when the user's own config
defines it, rather than orbit or the project (a personal role), in that first workspace; this was
added to version 2 too, defaulting to false. It carries the `runtime` its agents run on, such as
`claude`, in that first workspace; this was added to version 2 too, defaulting to `claude`
(`DEFAULT_RUNTIME`, the runtime a message naming none means). Its `usage_known` is false when
that runtime doesn't report what its agents' turns cost, so a frontend shows their usage as
unknown rather than as nothing spent; this was added to version 2 too, defaulting to true. Its
`skills` are those the role gives its agents, by name, in order; this was added to version 2
too, defaulting to none, so a frontend joined to an older backend shows a task's own skills
alone. Each
workspace also carries its own `agents`: the roles enabled there, each with that workspace's lane,
defaults, runtime, `usage_known` and `conversational` and `personal` flags, so a frontend offers
the task editor the roles of the workspace it's on, with that workspace's defaults, rather than
the catalog's merged list; this was added to version 2, defaulting to none. Each workspace
also carries its `mapped_skills`: the skills its project's `[[skills]]` entries `use`, in entry
order, each once, none for a workspace without agents; this was added to version 2 too,
defaulting to none. Each session carries
its state (see [Session state](#session-state)).

`Hello` attaches the connection to nothing, and nothing more reaches it until its first
`Attach(workspace, session)` (see [Attaching](#attaching)); every command but `Attach` and the
control plane's own, `AddWorkspace`, `RemoveWorkspace` and `ListDirectory` (see
[Workspaces](#workspaces)) and `Watch` (see [The control-plane stream](#the-control-plane-stream)), sent before then is refused
with `invalid`. The first `Attach` is answered in this order:

1. `Snapshot`: the session as it stands, with its settings (the planner's), each conversational
   role's settings by role in `role_settings` (the planner's among them; added to version 2, so
   an older peer's Snapshot has none), the planner's `model_choices` with their `model_ids` (see
   `UpdateSettings` under [Tasks, settings and stopping work](#tasks-settings-and-stopping-work)), busy lanes (a flag for each lane the Catalog lists, by
   name: the work lane, the conversational roles', a disabled planner's only while an enabled
   conversational role shares it, and every other lane of the enabled task roles), tasks,
   verification steps (`steps`, under `steps_title` when they aren't the current task's, such
   as the startup check's or a named set's run, as `VerificationChanged` has them live, and
   `steps_output`: while a named set's failed run has the panel, the failing step's output,
   trimmed, as `VerificationChanged`'s `output` carries it; empty otherwise, and for an older
   peer), review status, running agents (each `RunningAgent` with the `tab` its `AgentStarted` carried; see
   [Trigger tabs](#trigger-tabs)), the consultations held for approval (`approvals`), the agents'
   calls to MCP tools held for approval (`tool_calls`; see [Held tool calls](#held-tool-calls))
   and its `transcript`: the session's last 500 logged events, oldest first, in the
   envelopes they were sent in, their `seq`s included (none without a store), and, while the
   session is halted because a write to the store failed, its `storage_halt`: the explanation
   the halting `ErrorOccurred` carried (see `storage_failed` under [Codes](#codes)), and
   `read_only`, as the Catalog has it for the session's workspace, with `ownership_offered`, true while an offer of the
   repository is open (see [Read-only orbits](#read-only-orbits)), and what the session spent:
   `role_spent`, each finished turn's usage by its agent's role (a task agent's under its
   task's role), and `caused_spent`, a consulted turn's usage again under the role that asked
   and its consultant (`caused_spent[asker][consultant]`), both saved with the session and
   empty for an older peer. The session's total counts each turn once. `merge_holds` and
   `waiting_to_merge` are as `SessionStateChanged` has them (see
   [Session state](#session-state)); empty for an older peer. `planner_depth`,
   `planner_depth_in_effect` and `planner_depth_default` are as `PlannerDepthChanged` has them
   (see `SetPlannerDepth` under
   [Tasks, settings and stopping work](#tasks-settings-and-stopping-work)); an older peer's read
   as none picked and `behaviour`. Attaching to the open
   session after a `Hello` whose `since` orbit can catch up from gets the open session's events
   after it here instead, in their original envelopes (see
   [Sequencing and reconnecting](#sequencing-and-reconnecting)).
2. The latest `UsageChanged`, if usage was fetched yet. It carries the `runtime` whose
   subscription's usage limits it reports, `claude` for Claude's; this was added to version 2,
   defaulting to `claude` (`DEFAULT_RUNTIME`).
3. One-off notices, such as the workspace note, a missing verification setup, leftover work or
   notes on a resumed session.
4. The Attach's `CommandAccepted`.
5. Live events, as things happen.

`Welcome`, the `Catalog`, steps 1 to 3, and an `ErrorOccurred` coded `internal` for any of them
that fails, are the connection's greeting: they reach that connection alone, never the others
already connected, and aren't logged, so another frontend reconnecting isn't sent them again.
An `orbit serve` starts each workspace's background work, such as its startup check, as it
serves it, at start or once it's added, with no connection needed; a local `orbit chat` starts
it as the first connection attaches.

Each frontend shows its own session picker from the Catalog, kept current by
`SessionStateChanged`, and attaches to the workspace it opens on: connected to an `orbit serve`,
the TUI opens its workspace picker, highlighting the workspace of the repository it runs in, and
attaches to the session picked in the workspace chosen.

`Welcome` only says the Hello was accepted; it's the `Snapshot` that marks the frontend's state
as current.

Switching sessions works the way joining does: activating, starting or picking a session sends
a `Catalog` and then a `Snapshot` of the session now open (see [Activation](#activation)). A
rename or delete sends a `Catalog`, as does taking over a read-only workspace (see
[Read-only orbits](#read-only-orbits)). Each of these Catalogs, after a new session, an activation, a
rename or a delete, reaches every listening connection, not just the one whose command made the
change, so every frontend's picker follows new, renamed and deleted sessions; the connection that
asked gets it once, before its `Snapshot`. Orbit sends no Catalog when only a session's state
changes.
A frontend replaces the conversation it shows with every Snapshot's transcript, so joining
shows where the session left off and a switch shows the session switched to.
When the log can't be read, the transcript is empty and an `ErrorOccurred` coded `internal`
follows the Snapshot, saying the conversation's events couldn't be read and why.

### Trigger tabs

The Catalog's `triggers` list each workspace's enabled triggers that queue a task for an enabled
role, in their order, named once across the workspaces served as the first workspace has each,
then the built-in triggers the user can fire there that aren't among them. Each `TriggerEntry`
has its `name` and `label`; `manual`, true only for a built-in trigger the user can fire with
`FireTrigger`; `tab`, the conversation tab its agents share, a plain name, or null for none; and
`roles`, the roles of the tasks it queues. `AgentStarted` and `RunningAgent` carry `tab` too: the
`tab` of the trigger the agent's task's `origin` names, when there's such a trigger and it has
one, else null. A frontend can pin a tab for each `tab` of the Catalog's triggers, keyed apart
from roles and agents, and place each agent whose `tab` the Catalog lists there, leaving out the
tab of a role only tabbed triggers queue. `tab` and `roles` were added to version 2, defaulting to
null and none, so an older frontend ignores them and an older backend's agents show as before.

## Attaching

A connection views one session at a time, of the workspace it's attached to. Its first
`Attach(workspace, session)` attaches it to the workspace `workspace` and views the session
`session` there, answered as [The handshake](#the-handshake) says; a later one views another
session of that workspace, answered with that session's `Snapshot`, then `CommandAccepted`. An
`Attach` for a workspace that isn't served, or a session there's none of, is refused with
`unknown`, and one for a saved session that can't be read with `invalid`. One for another
workspace served moves the connection there: it leaves the workspace it was attached to, whose
sessions' `viewers` count it no longer, and is answered as a first `Attach` is, with that
workspace's `Snapshot` and one-off notices; if the session is refused, the connection is
attached to no workspace, as before its first `Attach`. A connection viewing
the open session keeps viewing it, whichever that is, until another session is activated in its
place. From then on the connection gets the events
of the session it views, its workspace's events that belong to no session, the control plane's
own (the types in `CONTROL_PLANE_EVENTS`: its `Welcome`, the `Catalog`s, `UsageChanged`,
`WorkspaceCloning`, and, while it watches the control-plane stream, `AgentsChanged` and
`UsageTotals`, and its own `DirectoryListing`s), and the answers to its own commands; another session's
events don't reach it, nor do another workspace's. `Attach` with the open session's id views
the open session again, live.

Every `Snapshot` says which session is the workspace's open one, the one that runs work:
`active` is true for that session, `open_session` gives its `id` and `name`, and `viewers`
counts the connections viewing the session snapshotted, the one asking included.

### Read-only views

Attaching to a saved session that isn't the open one gives a read-only view. Its `Snapshot`
comes from the session's saved record and its last logged events: `active` false, its saved
settings (`role_settings` holding those of each role it saved settings for) and tasks, its `transcript`, nothing busy or running, no steps or review,
and `open_session` naming the open session. Nothing runs in a viewed session, and it publishes
no events while it isn't the open one. On a view, `History`, `RenameSession`, `DeleteSession`,
`Attach`, `ActivateSession` and `NewSession` work as usual, as does `ResumeStorage`, since a
storage halt is the workspace's rather than the session's; every other command is refused with `not_active`, its message
naming the viewed session and the open one, such as `Session 'old work' isn't the active
session; 'today' is. Activate it to work in it.` The answers to a viewing connection's
commands reach it alone.

A session another connection views can't be deleted: `DeleteSession` is refused with `busy`,
its message saying how many connections view it, such as `Can't delete "old work": 1 other
frontend views it.` A connection can delete the session it views itself: once the session is
deleted, every connection still attached to it, the one deleting it or one that attached while
it was being deleted, views the open session again and gets the open session's live `Snapshot`,
to it alone, as `Attach` does; a `SessionStateChanged` reports the deleted session with no
viewers. The delete's `CommandAccepted` follows.

A reconnecting `orbit.client.WebSocketSession` sends its `Hello` again and, if it had attached,
its last `Attach`: as it was while it's unanswered, so a switch the link dropped isn't lost;
otherwise for the workspace and session the last `Snapshot` it got showed, if it got one since,
so it views that session again, the one it viewed before a refused `Attach` included. Until
those are sent, it refuses other commands as not connected and doesn't report itself connected,
so none reaches the control plane before them.

## Workspaces

An `orbit serve` serves the workspaces added to it, and any connection, attached or not, can add
and remove them; each answer is a `Catalog` of the workspaces served now, to every listening
connection and the one that asked, then `CommandAccepted`. The other workspaces carry on as they
were.

`AddWorkspace(path)` serves the workspace at `path`, an absolute path on the server's host to a
directory: a repository's top level, which a path inside the repository stands for, or a plain
directory. It's registered, or found by its path with the sessions it had, opens its most
recently active session, takes its lock (or is read-only while another orbit holds it, see
[Read-only orbits](#read-only-orbits)) and starts its background work, such as its startup
check. Adding a workspace already served is accepted with nothing more done. It's refused with
`invalid` for a relative path, a file, a path outside the server's `browse_root` (see
[Browsing the server's directories](#browsing-the-servers-directories)), or a workspace whose configuration is invalid or whose
repository git has no identity for commits in, with `unknown` for a path there's nothing at, and
with `internal` when orbit fails to make its lock, or fails partway through opening it in the
store, importing its old sessions or recovering its fallback files, which may have changed them.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"a71c03","session":null,"payload":{"type":"add_workspace","path":"/home/me/src/orbit","url":null}}
```

`AddWorkspace(url)` serves a clone of the repository at `url`, which the server makes: an
`https://`, `ssh://` or `file://` URL, a scp-style `user@host:path`, or an absolute path on the
server's host (cloned, not served in place). An `AddWorkspace` is given `path` or `url`, never
both; both, neither, or a `url` of any other kind, such as `ftp://x`, is refused with `invalid`,
as is an absolute path or `file://` URL outside the server's `browse_root`, if it has one.
It's accepted at once, and git clones the repository in the background, so other commands carry
on meanwhile; a second `AddWorkspace` with the same `url` while it's being cloned is refused with
`busy`. The clone goes to the server's clone directory (`clone_dir` in `[server]`, by default
`workspaces` in its state directory), in a directory named after the URL's last part without
`.git` (`proj` for `https://github.com/o/proj.git`), or `proj-2`, `proj-3` and so on when that's
taken. Git runs as the server's account, with its credential helpers and SSH agent, and never
prompts: frontends never send credentials.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"b52d10","session":null,"payload":{"type":"add_workspace","path":null,"url":"git@github.com:o/proj.git"}}
```

As git clones, `WorkspaceCloning(url, name, phase, percent, workspace)` events report its
progress: the `name` its directory is given (`proj`, unnumbered), the `phase` git is in, such as
`Receiving objects`, and how far through it it is, `percent`, when git says (`null` when it
doesn't), with `workspace` `null`. Once the clone is made, it's served as one added by its path
is, marked in the registry as managed, a clone orbit made, a `Catalog` listing it follows, and
then a last `WorkspaceCloning`, with `phase` `Done` and `percent` 100, gives in `workspace` the
id it's served as. If the clone fails, an `ErrorOccurred` whose `url` names the repository (the
`url` the `AddWorkspace` gave; `null` on every other error) coded `git_failed` gives git's last
lines, such as `Couldn't clone git@github.com:o/proj.git: ERROR: Repository not found.`, with,
when they look like git lacked credentials, the hint `The server's account needs access to this
repository: an SSH key or a git credential helper.`, and what was cloned is removed; if the
clone can't be served, the `ErrorOccurred` carries the code adding its path would be refused
with. Either way, frontends tell which clone ended by its `url`, never by a workspace's label or
the message's wording. The progress, the end and that `Catalog` reach every connection that's listening and every one
welcomed but attached to no workspace, as whichever asked may not be attached yet; they carry
no workspace and no session, and aren't logged. A clone still under way when the server stops
is stopped, and what it cloned removed.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"seq":57,"session":null,"payload":{"type":"workspace_cloning","url":"git@github.com:o/proj.git","name":"proj","phase":"Receiving objects","percent":42,"workspace":null}}
{"workspace":null,"traceparent":null,"tracestate":null,"seq":60,"session":null,"payload":{"type":"workspace_cloning","url":"git@github.com:o/proj.git","name":"proj","phase":"Done","percent":100,"workspace":"7d2e91b4"}}
```

`RemoveWorkspace(workspace)` stops serving the workspace whose id is `workspace`: its host
closes, its lock is let go and its sessions are kept, so adding it again finds them. The
connection removing it, if it was attached there, is attached to no workspace again, and its
next `Attach` is answered as a first one is, with a snapshot, as the `since` its `Hello` gave
was of the workspace removed. It's refused with `unknown` for a workspace that isn't served, and
with `busy` while the workspace runs work, its message naming what runs, such as
`Can't remove /home/me/src/orbit: tasks are running.`, or while another connection views one of
its sessions, its message naming them. It's refused with `internal` if orbit fails to stop flagging it as
served in the store, before anything else is done, so it's still served, and served again by
a later `orbit serve`: `Can't remove /home/me/src/orbit, which is still served: …`.

`RemoveWorkspace(workspace, purge=true)` (`purge` defaults to `false`) removes the workspace in
the same way, under the same refusals, then deletes everything orbit keeps of it: its sessions,
their events and logs, its review count, its record moves, its turns' usage, its session locks, its fallback files
and its entry in the registry, so adding it again starts afresh, and, for a clone orbit made (see `url` above), the
clone's directory. A directory orbit didn't clone into is never deleted. Before anything is
removed, a clone is checked for work that exists nowhere else: uncommitted changes, stashes and
commits on any branch that none of its remotes has. If it holds any, the purge is refused with
`invalid`, listing it, and nothing is removed: `Can't purge /srv/orbit/workspaces/proj: deleting
its clone would lose 1 commit on main not on its remote.` Push the work, or drop it, and purge
again. If deleting fails once the workspace is removed, it's refused with `internal`: `Removed
/home/me/src/orbit, but couldn't purge it: …; run orbit db forget /home/me/src/orbit to finish.`
The workspace is no longer served, so purging it again can't finish the job, but `orbit db forget`
on the server's machine can.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"c83e52","session":null,"payload":{"type":"remove_workspace","workspace":"4f1c2a9e","purge":true}}
```

A local `orbit chat` serves its own repository alone, and refuses both with `invalid`: `A local
orbit works on one repository; run orbit serve to work on several.`

### Browsing the server's directories

`ListDirectory(path)` lists the directories in the directory at `path`, an absolute path on the
server's host, as the server's account sees them, so a frontend can find a repository to add.
Without `path` (`null`, the default), it lists the server's starting directory: the one holding
the served workspace added last (by its `added_at`, stamped each time a workspace is flagged
served, by `AddWorkspace`, `orbit serve --add` or a clone), if it's there and inside the
`browse_root`; else the `browse_root` if set, else its account's home. It's answered to the connection that asked alone
with a `DirectoryListing`, then `CommandAccepted`; the listing carries no workspace and no
session, and isn't logged. Any connection welcomed may send it, attached or not.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"d17a40","session":null,"payload":{"type":"list_directory","path":"/home/me/src"}}
```

`DirectoryListing(path, parent, entries, truncated, total)` gives the directory listed, `path`,
with its symlinks followed, and `parent`, the directory above it, `null` at the filesystem's root
or at `browse_root`. Its `entries` are the directories in it, files left out, symlinks to
directories included: repositories (those holding `.git`) first, then the rest by name, ignoring
case and a leading `.`. Each `DirectoryEntry` gives its `name`, whether it `is_repository`, the
id of the `workspace` served at it, if any, whether it's `hidden` (its name starts with `.`;
hidden entries are always listed, for the frontend to show or not) and, for a symlink, its
`target` as the link gives it. At most 2,000 entries are listed: with more, `truncated` is
`true`, and `total` counts them all.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"seq":61,"session":null,"payload":{"type":"directory_listing","path":"/home/me/src","parent":"/home/me","entries":[{"name":"orbit","is_repository":true,"workspace":"4f1c2a9e","hidden":false,"target":null},{"name":"notes","is_repository":false,"workspace":null,"hidden":false,"target":"/srv/notes"}],"truncated":false,"total":2}}
```

It's refused with `unknown` for a path there's nothing at, and with `invalid` for a relative
path, a file, or a directory the server's account can't read (`Permission denied: <path>`). A
local `orbit chat` refuses it with `invalid`: `A local orbit works on one repository; run orbit
serve to browse for others.`

`browse_root` in the server's `[server]` settings, an absolute directory, confines browsing and
adding to one tree: a `ListDirectory`, or an `AddWorkspace` with a `path`, whose path, with its
symlinks followed, is outside it is refused with `invalid`: `/srv/other is outside the browsable
root /srv/repos.` Symlinks are followed for the check, so a link inside the root leading out of
it is refused too, as is an `AddWorkspace` with a `path` inside it whose repository's top
level is outside it. So is an `AddWorkspace` whose `url` is an absolute path or a `file://` URL
to one outside it, before anything's cloned; remote URLs aren't confined. Clones are made in the
server's clone directory wherever that is. Without
`browse_root`, the server's account browses whatever it can read.

## The control-plane stream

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
  named it, the startup check and the planner included. It's sent whole again whenever an agent
  starts or exits in any workspace.
- `UsageTotals(workspaces, total)`: what turns have cost, each a `today` and a `lifetime`
  `Usage` with tokens of each kind, `cost_usd` and `credits` (`turns` and `duration_ms` aren't
  counted). A `Usage`'s `credits` are what a runtime that charges in credits, such as Kiro,
  reports, kept apart from its dollars rather than converted; they were added to version 2,
  defaulting to 0, as a Claude turn's always are. In the totals, `workspaces` has one
  `WorkspaceUsage(workspace, today, lifetime)` per workspace that recorded any, and `total`
  adds them up. Today starts at midnight in the server's local time; the
  lifetime counts every turn recorded, sessions since deleted included, and what sessions spent
  before turns were recorded. It's sent again after each turn finishes, once its usage is
  recorded, and after a `RemoveWorkspace` with `purge`, which deletes the workspace's turns and
  sessions. When the totals can't be read, an `ErrorOccurred` coded `internal` saying why is
  sent in their place.

Both reach only the connections watching the stream, carry no workspace and no session, and
aren't logged. Workspaces and sessions changing reach every connection as before, in the
`Catalog` and `SessionStateChanged`, whether it watches or not.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"seq":58,"session":null,"payload":{"type":"agents_changed","agents":[{"workspace":"4f1c2a9e","session":"20261018-0801","agent_id":"agent-3","role":"coder","task_id":"2"}]}}
```

## Activation

`ActivateSession(session)` makes the saved session `session` the workspace's open one, the one
that runs work: its tasks, review state, planner conversation and settings replace the open
session's, what was running when it was saved is marked interrupted, and nothing runs until
asked. It's refused with `busy` unless the open session is idle, its message naming what runs,
such as `Can't switch: tasks are running. Press ctrl+s to stop them.`; with `unknown`,
`invalid` or `locked` for a session there's none of, one that can't be read, or one another
orbit has open. Activating the open session attaches to it, as `Attach` does.

The activating connection then views the session activated, live, and gets its `Catalog` and
`Snapshot`, then `CommandAccepted`. Every other connection keeps viewing what it viewed: those
that viewed the session left keep it as a read-only view and get a fresh `Snapshot` of it, with
`active` false and `open_session` naming the session activated, and those attached to the
session activated get its `Snapshot`, now live. A session left that was never saved has nothing
to view, so its viewers view the session activated instead, live, and get its `Catalog`, which
no longer lists the session left, and its `Snapshot`. `SessionStateChanged` follows for
both sessions (see [Session state](#session-state)).

`NewSession(name)` creates a session, `name`d so or by the time it started, and activates it in
the same way, under the same rule; the creating connection views it.

## Session state

Each session in a `Catalog` carries its state as it is when the Catalog is sent:

- `active`: whether it's the workspace's open session, the one that runs work.
- `state`: `running` while a task run, a task in a lane of its own, a review or a planner turn
  is in progress, otherwise `idle`. The startup check runs on the base commit, not in a session, so it leaves the state
  `idle`.
- `viewers`: how many welcomed connections view it: the open session's, and, for another
  session, those attached to it (see [Attaching](#attaching)).
- `activity`: what's in progress in the open session, in this order, each an
  `Activity(kind, task_id, position, busy)`: a `task_run` of task `task_id`,
  `waiting_for_coder` while that task waits for a coder, a `task_run` of each task running in a
  lane of its own (a lane other than the work lane whose tasks start by themselves, such as a
  custom role's), a `review` of task `task_id`, the task
  whose work it reviews, a `planner` turn and the `startup_check`, whose `task_id` is null. A server runs at most
  `max_coders` tasks whose roles work in the worktree, such as the coder's,
  at once across its workspaces (see the README); a
  task run whose next such task waits for one has `waiting_for_coder` with `position`, its place
  in line, 1 next, across every workspace, and `busy`, how many coders hold the slots meanwhile;
  `position` and `busy` are null for every other kind. The session is `running` while it waits.
  A review of several tasks' work, such as a batch's, is one `review` per task, in task order;
  a super review reviews no particular task, so it's one `review` whose `task_id` is null. It's
  empty for any other session. The startup check shows here though it leaves the state `idle`.
- `paused_until`, `paused_for` and `paused_runtime`: while the open session's task run waits to
  start again by itself, because a runtime's usage limit or its API not answering stopped it,
  when it starts again (timezone-aware), why: `usage_limit` or `api_unavailable`, and on which
  runtime, such as `claude`: the runtime of the role whose agent hit it. `paused_for` is an open
  string, so later versions may add reasons; a frontend shows one it doesn't know as a pause
  without a reason. `paused_runtime` was added to version 2; a frontend takes a pause without
  one as on `DEFAULT_RUNTIME`, Claude, the only runtime before it. All three are set as the run
  stops and cleared once it starts again, once its wait is cancelled (`CancelTurn`), dropped (a
  switch to another session, or the server closing), or replaced by a run the user starts
  (`RunTasks`); a wait that ends while storage is halted
  keeps them until the halt lifts. All three are null for any other session. Meanwhile the work
  lane waits, keeping its order, and the lanes whose tasks start by themselves start none whose
  role runs on the paused runtime, running their tasks on other runtimes.
- `role_spent` and `caused_spent`, in `SessionStateChanged` only, not the Catalog: what the
  open session spent, as its `Snapshot` has them, updated as its turns end; null for any other
  session, whose spend a frontend keeps as that session's `Snapshot` said.
- `merge_holds` and `waiting_to_merge`, in `SessionStateChanged` and `Snapshot`, not the
  Catalog: the holds on merges into the user's branch, in the order they started, each a
  `MergeHold`, and the ids of the open session's tasks whose verified work waits in the coder's
  tree for the holds to lift, in the order it lands. A named set's hold has the `set`, the
  `commit` it failed on and its `reason`, such as `Stress tests failed`, and `finding` null. A
  blocking finding's hold, which a merge pass filing a task as `blocking` starts, has the lens
  role that raised it as `set` (`bugs-reviewer`), the `commit` reviewed, `reason` `blocking
  finding`, and `finding`, the title of the task it was filed as; `finding` is additive, absent
  from an older backend, which holds merges only for sets. Holds are kept per repository, so
  they outlive a restart; the waiting tasks aren't a task status, so an older frontend reads the
  task list as before. Both are additive, empty for an older peer and for any session that isn't
  open; they change as a hold starts, a hold's failure or fix changes, a hold lifts or is
  released (`ReleaseHold`), or work starts or stops waiting.

Whenever one of them changes for a session, every welcomed connection gets
`SessionStateChanged(session, active, state, viewers, activity, paused_until, paused_for,
paused_runtime, role_spent, caused_spent, merge_holds, waiting_to_merge)` with
the new values: a turn ending with usage, a task run, review, planner turn or the startup check starting or ending, a run
moving on to its next task, its place in line for a coder changing, joining the line or leaving
it as it gets one, a run pausing or its pause ending, a connection joining, closing or attaching
to another session, which sends one for the session it left and one for the session it views, and
another session activated, which sends one for the session left (inactive, idle, no viewers unless
connections attached to it) and one for the session activated. A connection joins once everything that follows its `Welcome` is sent, so the
change counting it comes after those. The event belongs to no session and isn't logged, and the
Catalog isn't re-sent for it.

## Read-only orbits

The first orbit to reach a repository, an `orbit serve` or an `orbit chat` running in-process,
owns it, and runs its work. Any other orbit on it is read-only: the workspace's entry in its
`Catalog`, and its `Snapshot`, have `read_only` true, and a `Notice` after the Snapshot names the owner. A read-only orbit accepts
`RunTasks`, `FireTrigger` and `ReleaseHold` with `CommandAccepted` and queues them, in order,
rather than running them, after refusing, as an owning orbit would, those that couldn't run here
(an unknown trigger, input to one, a run with a task still to run whose role is disabled, refused
with `not_configured` naming the role, a release with no set that holds merges, or work without
the agents, reviews or verification it needs), and starts no work by itself, such as reviews or the startup check; the planner, sessions,
drafts and settings work as usual. The queue is dropped when the orbit exits.

A read-only orbit tries the repository's lock every 5 seconds from its first `Welcome`. Once the
owner has gone, it takes the lock, holds it and publishes `OwnershipOffered()`, logged in the
open session, once until it's answered. `TakeOwnership(take)` answers it: with `take` true this
orbit owns the repository from then on, publishing `OwnershipTaken()` and a `Notice` ("This orbit
now owns the repository; queued work is running."), then a `Catalog` to every listening
connection, whatever workspace it's attached to, whose entry for the workspace has `read_only`
false, then reading again the super review count and the holds on merges the owner left, a hold
it lifted gone and one it started on, the session state re-sent, then running the work queued,
in order, a command refused now reported as an `ErrorOccurred` with the refusal's code, such as a
`ReleaseHold` once the owner left no hold on; the workspace's entry in later `Catalog`s, and later
`Snapshot`s, have `read_only` false too. Declining sends no `Catalog`, as nothing in it changes. With `take` false it lets the lock go, so another orbit can
take it, publishing `OwnershipDeclined()`, stays read-only and offers the repository again once
it has found another orbit holding the lock since and then finds it free, or, if it stays free,
after 5 minutes. While an offer is open, a `Snapshot` has `ownership_offered` true,
so a frontend that connects after `OwnershipOffered` went out can still answer it; once
`OwnershipTaken` or `OwnershipDeclined` settles it, from whichever frontend answered, the others
close the offer they show.
`TakeOwnership` is refused with `invalid` when no offer is open, as it always is for an owner.

## The user's messages

When the backend accepts a `SendMessage`, it publishes `MessageSent(command_id, agent, text)`
before the agent's turn on it, before the command's `CommandAccepted`. It's logged, so a
Snapshot's transcript and `HistoryPage`s hold what the user said along with what was answered. A
refused message publishes none.

It carries the `command_id` of the command it accepts, so a frontend can tell its own from
another frontend's. The TUI shows its user's prompt as soon as it's sent, and skips the echo of a
command it sent itself; it shows every other `MessageSent`, live or in a transcript, as it shows
its own: as a prompt under the agent's tab.

## Tasks, settings and stopping work

The task list is the session's. A change to which tasks it holds, or their order, or to several of
them at once publishes the whole list again in a `TasksChanged`; a change to one task alone, such
as to its status, prompt, attempt or what a turn cost, publishes just that task in a
`TaskChanged`, which takes the place of the task with its id, the rest of the list staying as it
is. Either comes before the command's `CommandAccepted`. Both are logged, so a frontend catching
up on what it missed applies them in order; the Snapshot carries the whole list. An older frontend
skips `TaskChanged`, as an event it doesn't know, and shows a task as the last `TasksChanged` left
it until the next. A command naming a task there's none of
is refused with `unknown`: `No task with id 't9'.`

- `AddTask(task)` appends `task`, a `TaskSpec` with its `prompt`, `settings`, `role` and
  `skills`, to the list as a pending task, with the next id. It's refused with `not_configured`
  for a disabled role: `coder is disabled in this project's configuration.`, with `invalid`
  for a model its role's runtime doesn't take, naming the runtime's aliases: `coder's model
  "sonet" doesn't resolve: the runtime claude takes the aliases fable, opus, sonnet, haiku or a
  full id starting with "claude-".`, and with `unknown` for a skill that isn't one, naming the
  first such and listing the skills in name order: `Task skills names pyton, which isn't a skill;
  the skills are application, code-style, cpp, python.`
- `EditTask(task_id, task)` replaces task `task_id`'s `TaskSpec` with `task` and makes it pending
  again, its attempts and the reason it last ended cleared; an edited task in a review batch has
  to finish again before the batch does. It's refused with `not_configured` for a disabled role,
  with `invalid` for a model its role's runtime doesn't take and with `unknown` for a skill that
  isn't one, as `AddTask` is, and with
  `busy` while the task runs or is
  verified (`Task 't3' can't be edited while it runs.`), and with `invalid` for a review orbit
  queued itself, a task whose `queued_as` is `review`, whatever its role, whose batch is spent:
  `Reviews can't be edited; remove it instead.`
- A `TaskSpec`'s `skills` are the skills its agent gets beyond its role's, by name, such as
  `["python", "application"]`: the agent is given its role's skills, then these, then the
  project's mapped skills, each once, where first named (`given_skills` in `orbit.protocol`
  combines them). It was added to version 2;
  a task without it names none.
- A `TaskState`'s `proposed_by` names the conversational role that proposed a draft, such as
  `planner` or `architect`, and is `null` for every other task, a draft orbit added itself
  included. It was added to version 2; a task without it reads as `null`.
- A `TaskState`'s `edited` says that role edited the draft since proposing it; accepting or
  editing the task clears it. It was added to version 2; a task without it reads as `false`.
- A `TaskState`'s `queued_as` says what orbit queued the task as: `review` for a review it booked
  into its review lane, reviewing work it picked (the commits that landed, or the codebase at
  one) and suggesting into a batch of its own, whatever the task's role, as each task a `commits`
  trigger queues is; `task` for every other, a review the user or the planner added, or a
  `reviewer`'s task from a trigger that books no review, included. A frontend follows the same
  rule as `EditTask`'s refusal: a `review` can't be edited. It was added to version 2; a task
  without it reads as `task`.
- `AcceptTask(task_id)` makes the draft task `task_id`, one the planner proposed, a pending
  task, to be run. It's refused with `not_configured` for a draft in a disabled role, as `AddTask`
  and `EditTask` are, leaving it a draft, and with `invalid` for a task that isn't a draft: `Task
  't3' isn't a draft.`
- `RemoveTask(task_id)` takes task `task_id` off the list, and out of its review batch, if any;
  the tasks fixing it fix what it fixed instead, or become tasks of their own. It's refused with
  `busy` while the task runs: `Task 't3' can't be removed while it runs.`

`UpdateSettings(settings, role)` replaces the session's settings for the conversational role
`role`, which apply from its next turn: it publishes `SettingsChanged(settings, model_choices,
role, model_ids)` and saves the session. The session keeps settings for each conversational role (see
`SendMessage` below), and a role's turns run with its own; the planner's are the ones the
`Snapshot`'s `settings` hold, and every role's are in its `role_settings`. `role` was added to
version 2 of both, defaulting to `planner`, so an older peer's settings are the planner's. It's refused with `unknown` for a role that isn't
conversational here (`Role 'coder' has no settings of its own; the roles with them are planner.`)
and with `not_configured` for a disabled one, as `SendMessage` to it is, but the planner: its
settings can still be set while it's disabled, as new tasks start with them. It's refused with
`invalid` for a model the role's runtime doesn't take, as `AddTask` is.

`SetPlannerDepth(depth)` picks the depth the planner asks at for the session, `technical`,
`behaviour` or `product`, or `null` for its role's, the config's; it applies from the planner's
next prompt. It publishes `PlannerDepthChanged(depth, in_effect, default)` to every connection on
the session, `depth` the pick, `in_effect` the depth the planner asks at (the pick, else its
role's, else `behaviour`) and `default` the one it would ask at with none picked (its role's,
else `behaviour`; an older peer's reads as `behaviour`), and saves the session, which keeps the pick. A change to the depth in
effect is told to the planner as a note with its next prompt, once it has had one; a newer change
replaces a note not yet sent, and a change back to the depth it was last prompted at drops it.
A `ResetConversation` of the planner keeps the pick and, as it reads the planner's role again,
publishes `PlannerDepthChanged` after `ConversationReset`. It's refused where `UpdateSettings`
is, and set, like the planner's settings, while the planner is disabled. Both were added to
version 3.

A `SettingsChanged`'s `model_choices` are the aliases of the models its role's runtime takes, in
order (`fable`, `opus`, `sonnet` and `haiku` for Claude, and those the user's `config.toml` adds
in `[runtimes.claude.models]`), and its `model_ids` give the id each resolves to, by alias, as
`{"fast": "claude-haiku-5-5"}`; a `Snapshot`'s are the planner's. A model may also be a full id
its runtime takes, such as `claude-sonnet-5-5` on Claude, which isn't among the choices. The
agent is launched with the id its model resolves to. `model_ids` was added to version 2 of both,
defaulting to none, so an older peer's choices show without their ids.

A `Settings`, the session's or a task's, holds the `model` (`null` for the backend's default), the
`workspace_level`, the `web` access, the `tool_access` and the `effort` (`low`, `medium`, `high`,
`xhigh` or `max`, the levels the Claude CLI offers, or `null` for its default). `effort` was added
to version 2, defaulting to `null`, so an older peer's settings read as having none.

The `workspace_level` says what the agent may do in its workspace, each level allowing what the
one before it does: `none`, nothing (orbit's tools only); `read`, read and search it (the
default); `write`, also edit files, but run no commands; `shell`, also run commands. `web` (`true`
by default) gives it web access, apart from its level, so `none` with `web` is allowed. Both were
added to version 2 in place of `tool_access` (`off`, `restricted` or `full`), which a `Settings`
still carries for older peers, mapped both ways:

| `tool_access` | `workspace_level` | `web` |
|---|---|---|
| `off` | `none` | `false` |
| `restricted` | `read` | `true` |
| `full` | `shell` | `true` |

A `Settings` given `tool_access` alone, as an older peer sends it, reads as the level and web
access the table gives it (a `web` given beside it is kept). A `Settings` given a
`workspace_level` takes its `tool_access` from it, whatever `tool_access` says, and is sent with
it, `write` as `full`, so an older peer reads it. A task at the level `none` isn't verified. Orbit saves it
with the session and its tasks, and the tasks it queues in a role carry the role's. An agent runs
with it as `--effort`, or with its role's effort when it's `null`, and with the CLI's default when
both are.

`CancelTurn(lane)` stops the work in `lane`, `work` unless given: in the work lane (the lane
whose roles merge their work, `work` for the built-in roles), the task run, or its wait to start
again, which holds the lane until the user asks for work again; in a conversational role's lane
(`planner` for the planner), the turn of the role answering there; in any other lane of the roles' (such as `review`), whose tasks start by
themselves, every task running there (the review lane runs up to `review_slots` at once), and the
lane goes on with the tasks still waiting; `CancelAgent` stops just one of them. Stopping a lane with
nothing running is accepted and does nothing more. It's refused with `unknown` for a lane there's
none of, naming those there are: it accepts the lanes the Catalog lists, so a disabled planner's
only while an enabled conversational role shares it.

`CancelAgent(agent_id)` stops agent `agent_id`'s work: the startup check, a named set's run, or the task of an agent
in a lane whose tasks start by themselves, such as a reviewer's review, on its own; a conversational role's turn, such as the planner's, as `CancelTurn` does for its lane; and any
other agent's, the task run it's in, as `CancelTurn` does for the `work` lane. It's refused with
`unknown` for an agent that isn't running: `No running agent 'agent-9'.`

`ReleaseHold()` releases every hold on merges into the user's branch by hand, the sets' and the
blocking findings', though the sets holding them haven't passed: the `merge_holds` in session
state go empty, a `Notice` says which sets haven't passed and which findings aren't fixed
(`Merges resumed by hand; stress hasn't passed.`, or `stress and soak haven't passed` for several,
`the finding from bugs-reviewer isn't fixed` for a finding's, joined with `and`), and the work
waiting (`waiting_to_merge`) lands, in order, as when the last
hold lifts by itself, a conflict handled as any merge's. A set that fails again afterwards starts
a new hold, with its notice and a fix of its own. It's refused with `invalid` while no hold is
on, as with no set that holds merges: `Merges aren't held.` A read-only
orbit queues it whether or not it knows of a hold, as the owner starts and lifts them, and runs
it on the holds the owner left once it takes the repository over. It was added
to version 2; an older backend refuses it as a command it doesn't know.

`SendMessage(agent, text)` starts a turn of the conversational agent `agent`: the planner, or
any other enabled role with `conversation = true`. Each has a seat of its own: its own
conversation, saved with the session and carried on when it's opened again, its own settings,
and its turns in its role's lane, so roles in different lanes answer at once. A lane runs one
turn at a time: a message to a role while it, or another conversational role in its lane, is
still answering is refused with `busy`, naming the role answering (`The planner is already
answering.`), and the lane's `BusyChanged(busy=false)` comes once no turn in it runs. It's refused with
`unknown` for an agent that isn't conversational, naming those that are (`Agent 'coder' can't
be messaged; the agents you can message are planner and architect.`), with `not_configured`
for a disabled conversational role (`architect is disabled in this project's configuration.`),
for the planner, without agents and a planner role (`Planning needs agents and a planner
role.`), and with `invalid` for a role whose saved conversation is from another runtime than the
one it now runs on, until it's reset (`The architect's saved conversation is from claude, and it
now runs on kiro; reset it (ctrl+n on its tab) to start one on kiro.`).

`ResetConversation(agent)` ends the conversation of the conversational agent `agent`, the
planner or another, so its next message starts a fresh one, leaving the others' as they are; a
saved conversation from another runtime than the agent's is dropped, so its next message starts
one on its runtime.
Resetting the planner also re-reads its role from the project's config, keeping the role it
has, with a `Notice` saying why, when the config is invalid. It publishes
`ConversationReset(agent)` and saves the session; with no conversation yet, a `Notice` says
there's nothing to reset (`The planner has no conversation to reset.`). It's refused as
`SendMessage` to it is, and with `busy` while the agent answers: `The planner is answering;
press ctrl+x to stop it first.`

## Consultations

A conversational role whose role has `consults` can ask the roles named there through the orbit
tool `consult(role, message)`, which agents of other roles are refused, as for any tool their
role lacks. It returns at once: `Asked the experimenter (consultation 1); its reply will arrive
as a message.`, the number unique in the session. It's refused for a role it doesn't consult, a
disabled one, or an empty message.

The consultation waits in the consulted role's line, in order with the user's messages to it, and
runs as one of its turns, one at a time. As it's asked, and each time its place changes, the
backend publishes `ConsultationAsked(consultation, asker, consultant, title, position)`: `title`
is the message's first line, and `position` is 1 once it runs next, or runs. A `SendMessage` to
a role busy with a consultation or a reply, or with turns waiting, joins its line rather than
being refused.

When the consulted turn ends, its last assistant message is the reply: the backend publishes `ConsultationAnswered(consultation, asker, consultant, title,
reply, interrupted)` and delivers it to the asking role as a message, `Experimenter's reply to
'Check X' (consultation 1):` and the reply. The asking role hears it in a turn of its own: at
once if it's idle, after its current turn otherwise, after any message of the user's waiting for
it, and several replies waiting together in one turn. `interrupted` says why a consultation didn't
run to its end; it's `null` for one answered. Both events are logged.

A consultation that can't reply is still answered: `ConsultationAnswered` has an empty `reply`
and `interrupted` saying why, and the asking role hears `The experimenter's consultation 'Check
X' was interrupted: <why>.` the same way. `<why>` is `it was cancelled` (a `CancelTurn` of the
consulted role's lane), `it failed: <error>`, `Claude's usage limit was reached` or `Claude's
API wasn't answering` (naming the runtime), `the session was switched` or `orbit restarted`.
Consultations pending are saved in the session record; those still pending as the session is
switched away from or orbit stops are answered so as the session opens again.

Each role's consultations count against its `consult_limit_per_hour` (6 by default; 0 means no
limit) over a rolling hour. One asked past it is held, rather than queued: `consult` returns
`Asked the experimenter (consultation 7), past your hourly limit, so it waits for the user's
approval; …`, and the backend publishes `ApprovalRequested(consultation, asker, consultant,
title, asked)`, `asked` counting the consultations the asker asked in the past hour. A frontend
asks the user about it, and answers with `DecideApproval(consultation, decision)`: `allow` queues
it; `allow_hour` queues it, and every other consultation held from the same asker, each with
its own `ApprovalDecided`, and lets its asker consult freely for an hour from then; `deny`
answers it as interrupted, `you declined it`. The first decision applies: the backend publishes
`ApprovalDecided(consultation, decision)`, at which every frontend still asking about it stops,
and refuses any later one with `unknown`. A consultation held for an hour with no frontend
viewing the session expires: it's answered as interrupted, `it expired waiting for approval`,
and `ApprovalDecided` says `deny`. The consultations held are in the `Snapshot`'s `approvals`;
they're saved with the session like any pending, and answered so as it opens again. As the
session is switched away from, the backend publishes `ApprovalDecided(consultation, deny)` for
each consultation held, so every frontend still viewing it stops asking; each is saved as pending,
interrupted by the switch, and its asker is told `the session was switched` as the session opens
again. The session switched to starts with no `approvals`. If the switch fails and the session
stays open, each consultation held is asked about again with its `ApprovalRequested`.

## Held tool calls

A call an agent makes to an MCP tool whose server's `approve` is `true`, or names the tool, is
held before it goes to the server, and the backend publishes `ToolCallHeld(call, agent_id, role,
server, tool, arguments)`: `call` numbers it in the session, from 1, never reused, as the session
record keeps the last (`last_tool_call`); `tool` is orbit's name for it, such as
`github__create_issue`, and `arguments` the call's, as JSON, whole (a frontend cuts long values
short for display). A frontend asks the user about it, in the same queue as consultations held,
and answers with `DecideToolCall(call, decision)`: `allow` sends the call to the server, whose
answer goes to the agent as usual; `deny` answers the agent with an error, `The user declined
github__create_issue.` The first decision applies: the backend publishes `ToolCallDecided(call,
decision)`, `decision` being `allowed` or `declined`, at which every frontend still asking about
it stops, and refuses any later one, or one for a call that isn't held, with `unknown`. A call
held for an hour with no frontend viewing the session expires: the agent gets the same error,
and `ToolCallDecided` says `expired`. When the agent's run ends, or it's cancelled, while its call
is held, `ToolCallDecided` says `withdrawn` and the call is answered with an error. Leaving the
session, or orbit closing, settles every call held as `declined`. The calls held are in the
`Snapshot`'s `tool_calls`; a read-only view refuses `DecideToolCall` with `not_active`, as it does
every command that would change the session. All three are additive: an older peer drops the
events and doesn't send the command, and an older backend's `Snapshot` has no `tool_calls`.

## Reports

Reports are findings agents keep, per workspace, with the orbit tools `save_report`,
`list_reports` and `read_report`; a body over 200 KB is refused. `ListReports()` asks for the
workspace's reports: the backend answers the asking connection alone with
`ReportsListed(reports)`, newest first, each a `ReportSummary(id, title, author, time)`, then
`CommandAccepted`; `id` counts from 1 in each workspace, `author` is the role that saved it and
`time` when. `ShowReport(id)` is answered the same way with `ReportShown(id, title, body,
author, time)`, `body` in Markdown. `DeleteReport(id)` deletes the report; only the user deletes
reports, never a tool, and purging a workspace deletes its reports. `ShowReport` and
`DeleteReport` for a report there's none of are refused with `unknown`. They work from a
read-only view of a session too, as reports are the workspace's.

## Paging through history

The Snapshot's transcript holds a session's last 500 events; `History` reads further back.
`History(session, before_seq, limit)` asks for the session's logged events before `before_seq`,
such as the oldest `seq` the frontend shows: the latest `limit` of them, 200 unless given, and
from 1 to 500. The backend answers with a `HistoryPage` and then `CommandAccepted`. The page
holds the `session`, its `events`, oldest first, in the envelopes they were sent in, and `more`,
whether older events remain, to ask for with the oldest `seq` of this page; `trimmed`, on the
page with no more before it, says whether older events were removed from the log because the
session's log grew past `session_log_mb`, and is false on every other page. A `History` for a session that isn't this workspace's is refused
with `unknown`, and one whose log can't be read, such as while the database stays locked, is
refused with `internal`, naming the database and the error, so the frontend can ask again;
without a store, the page is empty and `more` is false. The TUI asks for the
page before the oldest event it shows when the cursor moves up past the top of the
conversation, one request at a time.

## Resuming storage

While the session is halted because a write to the store failed (see `storage_failed` under
[Codes](#codes)), `ResumeStorage()` retries the writes that failed: the session record as it is
now, the review count, the turns' usage not yet recorded, the record moves not yet kept and appending to the event log. When they work, the events parked in the
fallback file and those still queued are appended in `seq` order, skipping any the log holds
already, the fallback file is deleted, the halt is lifted (commands are accepted again, and
later Snapshots' `storage_halt` is null) and the command is answered with `CommandAccepted`. For
each run of events that reached neither the log nor a fallback file, the backend publishes and
logs a `LogGap(first_seq, last_seq)` before that outcome, naming the first and last `seq` lost;
the Snapshot's transcript and `HistoryPage`s hold it in its place, like any logged event. While
a write still fails, `ResumeStorage` is refused with `storage_failed`, its message the
explanation made afresh for the failure now, and the session stays halted. While the session
isn't halted, `ResumeStorage` is accepted and does nothing.

## Command outcomes

The backend answers every command with exactly one outcome, `CommandAccepted` or
`CommandRefused`, carrying the command's `command_id` (`Hello` is answered with `Welcome` in
place of `CommandAccepted`). The outcome comes after the events the command's handling
published, such as a `TasksChanged`, so when a frontend sees it, it has seen what the command
did. `Hello` is the exception: `Welcome` comes first, and the handshake's events follow it, so a
frontend that has seen `Welcome` hasn't yet seen the `Snapshot`. If orbit fails to gather the
catalog, `Hello` is refused as `internal` with no `Welcome`; a step that fails after `Welcome` is
reported as an `ErrorOccurred` with code `internal`, not as a second outcome, and the handshake's
remaining events still follow it.

`CommandRefused` says why in `code`, one of the refusal codes below or `internal` when orbit failed
handling the command, and `message`, for people.
A refused command changed nothing, except one refused as `internal`: orbit failed partway
through handling it, so it may have changed something.

`ErrorOccurred` reports an error no command caused, such as an agent failing during a task
run, with `code`, one of the error codes below or a refusal code where it fits, and `message`;
`url` names the repository whose clone failed, when that's the error (see
[Workspaces](#workspaces)), and is `null` otherwise.

## Sequencing and reconnecting

Events arrive in `seq` order. The Snapshot's own envelope `seq` is the point it's current to:
it includes the effect of every event before it, and every later event applies on top of it.

A reconnecting frontend sends the last `seq` it saw as `Hello`'s `since`. Orbit replays what it
missed when the open session's logged events are all it missed: the last logged event at or
before `since` belongs to the open session (it has one there, newer than every other session's),
every logged event with a `seq` after `since` belongs to the open session, and `since` is no older
than that session's oldest kept event (`since` is at least that event's `seq` minus one). Events
still waiting to be written count as logged. Then, once the connection attaches to the open
session, its events after `since` are sent, oldest first and in their original envelopes, `seq`
and all, with no `Snapshot`; the latest usage, the one-off notices and the rest of the greeting
follow, then live events. Events no session owns, such as usage, aren't
logged, so aren't replayed.

Otherwise, or when the connection attaches to another session, orbit sends a fresh Snapshot, as
if `since` weren't given, and the frontend replaces
its state from it: when another session's events came after `since` (the user switched
sessions), when the open session has no event at or before `since` newer than every other
session's (the frontend's state is of another session, as when a new orbit opens a new or other
session), when `since` is older than what's kept, when it's ahead of the last event orbit
stamped, or when orbit keeps no event log. A session's events that were deleted, as when an
unsaved session is left or a session is deleted, count as another session's: a frontend that
last saw them gets a fresh Snapshot.

## Deprecated

Deprecated messages are listed in `DEPRECATED_MESSAGES` in `orbit.protocol`, to be removed at
the next major `PROTOCOL_VERSION`. There are none: version 2 removed `OpenSession`,
`ListSessions` and `SessionsListed`, which version 1 deprecated, along with the `"default"`
workspace id; `Attach` and `ActivateSession` replace `OpenSession`, and the `Catalog` and
`SessionStateChanged` say what `SessionsListed` did.

## Compatibility

A peer may be older or newer than the one it talks to, so changes to the protocol are additive:

- Decoding from the wire is tolerant. Fields a decoder doesn't know are ignored, and event types
  it doesn't know are skipped. Messages built in-process are strict, so a typo in a field name
  still fails there.
- Something is added only as a new field, with a default where older peers won't send it, or
  as a new message type.
- A new value in an existing `Literal` field, removing a field or a message, or changing what
  one means breaks older peers, and needs a new major `PROTOCOL_VERSION`.

Codes are plain strings rather than `Literal`s, so a new code doesn't break decoding; a
frontend should treat a code it doesn't know as a generic refusal or error.

## Wire format

On the wire, each envelope is JSON text, one message per frame. `encode` writes every field,
nulls and defaults included, as compact JSON, so a reader needn't know any defaults.
`decode_command` and `decode_event` read it back. Both raise `ProtocolError` for text that
isn't JSON, isn't an object, or holds an invalid message; its `command_id` is the envelope's
when it could be read. `decode_event` returns `None` for an event type it doesn't know, to be
skipped, while `decode_command` raises a `ProtocolError` marked `unknown` for a command type it
doesn't know.

## Transport

`orbit serve` serves the protocol over a WebSocket, at the URL it prints and writes to its run
file (`ws://127.0.0.1:7433/` by default). Each WebSocket is a connection of its own, with
its own handshake and stream: it starts with `Hello` like any other, and what it's sent follows
the rules above, so every connection gets every event of the session it views and of none,
outcomes of other connections' commands included, but for the events answering one connection
(`CONNECTION_EVENTS`: `Welcome`, `Catalog`, `Snapshot`, `HistoryPage`, `AgentsChanged`,
`UsageTotals` and `DirectoryListing`), which reach only it, or the connections watching a stream.

- **TLS**: with `tls = "off"` (the default) the server speaks plaintext `ws://` and listens on
  loopback alone. With `tls = "tls"` (`--tls tls`) it terminates TLS itself with the server
  certificate and key in `[server]` (`cert`, `key`), at a `wss://` URL, on any address; clients
  verify the certificate and its hostname. With `tls = "mtls"` the handshake also asks for a
  client certificate, and drops the connection if it shows one the CA in `client_ca` didn't
  sign; one that shows none gets through the handshake, for the health checks, and is answered
  HTTP 401 on the upgrade and every other path, with `WWW-Authenticate: ClientCertificate`.
  TLS changes nothing above the WebSocket.
- **Authentication** is on the upgrade: the request must carry `Authorization: Bearer <token>`,
  the token in the token file of the server's config directory. Without it, or with another
  token, the server answers HTTP 401 and no WebSocket opens. Under mutual TLS the client
  certificate is the identity instead and any token is ignored; one whose SHA-256 fingerprint is
  in `[server] revoked` is answered HTTP 403, naming the fingerprint.
- **Frames**: each envelope is one text frame, in the wire format below. A frame that can't be
  decoded but has a `command_id` is answered with `CommandRefused` coded `unknown` for a command
  type the server doesn't know, else `invalid`; the connection stays open. One without a
  readable `command_id`, such as text that isn't JSON, or a binary frame, closes the WebSocket
  with code 1008 and the decoding error as the reason.
- **The message limit** is the server's: 64 MiB each way by default (`max_message_mb` in
  `[server]` of the server's `config.toml`), enforced by the server both on the frames it
  accepts and on the events it sends. A larger frame from the frontend, or an event too large to
  send to it, closes the WebSocket with code 1009 and a reason saying how large it was. The
  frontend sets no limit of its own, taking any event the server sends, so a server with a
  raised limit is followed. A frontend doesn't reconnect after a 1009, as replaying what it
  missed would send the same event again.
- **Slow clients**: the server holds at most 10,000 events unsent to one connection. One more
  closes the WebSocket with code 1008 and the reason `too far behind`, and the session and its
  other connections carry on; the frontend reconnects with `Hello`'s `since` to catch up.
- **Shutting down**: as the server stops, after cancelling the work in progress, it closes every
  WebSocket with code 1001 and the reason `orbit serve is shutting down`. An upgrade that
  arrives as it stops is answered HTTP 503, with that reason as the body, and no WebSocket opens.
- A stream that ends otherwise, as an incompatible `Hello`'s does, closes the WebSocket with code
  1000. A frontend doesn't reconnect after it, as the same `Hello` would be refused again.
- **Health checks**: `GET /healthz` and `GET /readyz` answer on the same port without the token,
  in `application/health+json`, the IETF health-check draft's minimal form; the status code is
  the contract. `/healthz` answers 200 `{"status": "pass"}` while the server runs. `/readyz`
  answers 200 `{"status": "pass"}` once the store is open, the workspaces loaded and frontends
  accepted, with storage working; 200 `{"status": "warn", "output": "read_only"}` while another
  orbit owns the repository of any workspace served; and otherwise 503 `{"status": "fail", "output": <reason>}`, the
  reason `starting`, `shutting_down` or `storage_halted`. Neither says more: no version, paths or
  checks. Under mutual TLS neither needs a client certificate.

Work doesn't depend on any frontend: queued work goes on to the end with none connected.

## The schema

`schema/protocol.schema.json` is a JSON Schema (draft 2020-12) generated from the models. Its
top level accepts a command envelope or an event envelope, every message is under `$defs`, and
`x-protocol-version` records the protocol version.

It describes the wire: it keeps required fields, `Literal` value lists and the `type`
discriminator, and every object allows extra properties, so a message from a newer peer still
validates. It says what a message looks like, not how the conversation goes: the order of
messages, what each code means and which session an event carries are described here.

A test fails when the file differs from the models. To regenerate it after changing them, run:

```
uv run python -m orbit.protocol.schema
```

## Codes

The codes are gathered in `orbit.protocol` as `REFUSAL_CODES` and `ERROR_CODES`.

Refusals, in `CommandRefused`:

| Code | When |
| --- | --- |
| `not_configured` | What the command needs isn't set up, such as agents or verification. |
| `unknown` | The command names something there's none of, such as a task, a lane, a workspace or a stream. |
| `busy` | What the command acts on is running, so it can't be done now, such as a URL `AddWorkspace` is cloning already. |
| `invalid` | The command can't be done as given, such as a command before `Hello`, a task's or a role's settings with a model its runtime doesn't take, a command for a workspace before the connection is attached, a relative path to `AddWorkspace` or `ListDirectory`, a path outside the server's `browse_root`, a directory the server can't read, or both or neither of its `path` and `url`, or a `url` that's neither a URL it clones nor an absolute path, adding, removing or browsing on a local orbit, input to a trigger that takes none or `TakeOwnership` with no offer open. |
| `locked` | Another orbit holds what the command acts on, such as a session. |
| `wrong_session` | The command is for a session other than the one its connection views, or a workspace other than the one it's attached to. |
| `not_active` | The connection views a session that isn't the workspace's open one, and the command would change or run something there (see [Read-only views](#read-only-views)). |
| `incompatible` | A `Hello` named a protocol version this orbit doesn't speak; nothing more is sent on that stream. |
| `storage_failed` | The session is halted because a write to the store failed; the message is the halt's explanation. Every command but `Hello` and `ResumeStorage` is refused so until storage is resumed; `ResumeStorage` is refused so while the writes still fail (see [Resuming storage](#resuming-storage)). |

Errors, in `ErrorOccurred`:

| Code | When |
| --- | --- |
| `agent_failed` | An agent's run or turn failed, as when orbit's MCP server couldn't start, or it exited without doing its task. |
| `timed_out` | An agent ran out of time. |
| `git_failed` | A git command or a worktree failed, or cloning a repository `AddWorkspace` named by its URL did. |
| `save_failed` | Saving the session failed. |
| `storage_failed` | A write to the store (the event log, the session record, the review count, the turns' usage or the record moves) failed, so the session halted: its agents, the planner's turn and reviews are cancelled. The message explains which write failed, the database and its error, the likely cause and its fix, the unsaved events' `seq`s and the fallback file they were written to, and how to resume. |
| `checks_exhausted` | A check still failed after every fix attempt. |
| `internal` | Orbit itself failed unexpectedly. |

---
type: concept
title: Habitats on the wire
description: HabitatChanged, the event that carries a workspace's habitat record and the proposal awaiting the owner to frontends, the Snapshot's habitat, HabitatProgress, the lines of a habitat build's progress, BuildHabitat, the command asking for a build, ConfirmHabitat, the command confirming the proposal awaiting, with their refusals, ReadMemoryUse and MemoryUse, a workspace's memory use per role answered to the connection asking, and habitat_not_ready, the refusal of work before a habitat is proven.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/agent/domain/habitats.py
  - src/orbit/agent/application/views.py
  - src/orbit/agent/application/habitat_detection.py
  - src/orbit/agent/application/habitat_builder.py
  - src/orbit/protocol/commands.py
  - src/orbit/protocol/habitats.py
  - src/orbit/agent/application/control_plane.py
  - src/orbit/protocol/models.py
  - src/orbit/agent/domain/run_images.py
---

# Habitats on the wire

`HabitatChanged` carries a workspace's habitat record (see [Habitat records](../habitats/records.md))
to frontends:

- `workspace_id`: the workspace whose habitat it is.
- `state`: `none`, `building`, `proving`, `proven`, `broken` or `stale`, as the record has it.
- `source`: where its Dockerfile came from, `configured` (the project's `[habitat]` table),
  `repository` (the repository's root) or `builder` (the habitat builder).
- `dockerfile_path` and `target`: the Dockerfile, if one was found, and its build stage, none for
  the last.
- `digest`: the digest of the habitat's slice, the image runs at the `shell` level use, once it's
  built.
- `proven_at`: when it was last proven, and `failure`: why it last failed, if it did.
- `awaiting`: the habitat builder's proposal awaiting the owner's confirmation, if one does (see
  [Confirmation](../habitats/builder.md#confirmation)), a `HabitatAwaiting`: its
  `dockerfile_path` and `target`, the `verify` steps that would prove it while the repository
  configures no task checks (each a `HabitatStep`, `name` and `command`, its program first),
  empty when they're the record's already, the `allowed_hosts` it needs beyond the record's,
  only the new ones, and the builder's `notes`.

Every field but `workspace_id`, `state` and `source` defaults to `null`, so a peer may leave
them out. It's sent to the connections attached to the workspace whenever its record changes:
when a workspace opens and detection finds a record other than the one stored
(see [Habitat records](../habitats/records.md#detection)), and as a build moves the record to
`building`, `proving`, then `proven` or `broken` (see
[Building and proving habitats](../habitats/building.md)); reopening with nothing changed sends
none. It's sent too as a proposal starts or stops awaiting. It belongs to no session, so its envelope carries `session=null`. The backend makes it from a
record with `show_habitat`, in `orbit.agent.domain.habitats`.

A `Snapshot`'s `habitat` is the attached workspace's habitat as a `HabitatChanged`, or `null`
while it has no record, and for an older peer; every Snapshot carries it, a read-only view of a
saved session's included.

`HabitatProgress` carries a line of a habitat build's output: `workspace_id`, `phase` (`build`,
`slice` or `prove`) and `line`. At most one goes out each 500 ms, a phase's last line always
sent (see [Progress](../habitats/building.md#progress)). Like `HabitatChanged`, it belongs to no
session and goes to the connections attached to the workspace.

The web app and `orbit overview` accept both events and ignore them, `awaiting`
included, for now;
`orbit habitat` shows them (see [The habitat commands](../habitats/commands.md)).

## BuildHabitat

`BuildHabitat` (`workspace_id`) asks for the habitat of the workspace `workspace_id` to be built
and proven, as the owner asks. It's a control-plane command: its envelope's `workspace` is `null`,
and it may come before `Attach`, though only the connections attached to the workspace hear its
`HabitatProgress` and `HabitatChanged`. It gets exactly one outcome. Accepted, the build starts in
the background, for the reason `asked by the owner` (see
[Building and proving habitats](../habitats/building.md)). Refused:

| Code | Message | When |
|---|---|---|
| `unknown` | `No workspace '<id>'; …`, naming those served | The workspace isn't served, as every command naming a workspace is refused. |
| `not_configured` | `This repository has no habitat Dockerfile yet.` | No Dockerfile was found, nothing has been detected yet (as while another orbit owns the repository), or the workspace has no builder (no runner, checkouts or tree). |
| `busy` | `This habitat is already being built.` | A build of it runs, or was just started. |
| `invalid` | `Orbit is stopping.` | The workspace's host is closing. |

The reasons are `HabitatRefusal`s in `orbit.protocol.habitats` (`NO_HABITAT_DOCKERFILE` and
`HABITAT_BUILD_RUNNING`), worded by `word_habitat_refusal` and coded
by `find_habitat_refusal_code` in that one place; the backend's `check_build` and `refuse_build`,
in `orbit.agent.domain.habitats`, use them. Only the workspace host refuses a build: the builder
never does, queuing a build asked for while one runs in place of any already queued.

## ConfirmHabitat

`ConfirmHabitat` (`workspace_id`, `verify`, `allowed_hosts`) confirms the habitat builder's
proposal awaiting the owner in the workspace `workspace_id`, naming exactly the verify steps
(`HabitatStep`s) and new hosts its `HabitatChanged.awaiting` shows; either may be left out, or
`null`, for none. Like `BuildHabitat`, it's a control-plane command, its envelope's `workspace`
`null`, and it gets exactly one outcome. Accepted, the hosts join the habitat record's
`allowed_hosts`, the steps become its `verify`, a `HabitatChanged` without `awaiting` goes out,
and the proposal's build starts in the background, its progress told as any build's (see
[Confirmation](../habitats/builder.md#confirmation)). Refused:

| Code | Message | When |
|---|---|---|
| `unknown` | `No workspace '<id>'; …`, naming those served | The workspace isn't served. |
| `invalid` | `No habitat change is waiting for confirmation.` | No proposal awaits, as when the workspace has no builder to propose one. |
| `invalid` | `What you confirmed differs from the waiting change; look at it again.` | The steps, in order, or the hosts, in any, differ from those awaiting. |
| `invalid` | `Orbit is stopping.` | The workspace's host is closing. |

The reasons are `ConfirmRefusal`s in `orbit.protocol.habitats` (`NOTHING_AWAITING` and
`CONFIRMATION_DIFFERS`), worded by `word_confirm_refusal` and coded by
`find_confirm_refusal_code` there; the backend's `check_confirmation`, in
`orbit.agent.domain.habitat_proposals`, and `refuse_confirmation`, in
`orbit.agent.domain.habitats`, use them.

## ReadMemoryUse

`ReadMemoryUse` (`workspace_id`) asks for the memory each role's turns in the workspace
`workspace_id` used, as `orbit habitat memory` shows it (see
[The habitat commands](../habitats/commands.md#orbit-habitat-memory)). Like `BuildHabitat`, it's
a control-plane command, its envelope's `workspace` `null`, and it may come before `Attach`. It
only reads, so a read-only orbit answers it too, as does a host whose storage is halted. The workspace host lists the turns its store keeps of that workspace alone
(`list_turn_memory`) and answers with a `MemoryUse`, sent to the connection that asked alone,
then the command is accepted. Refused:

| Code | Message | When |
|---|---|---|
| `unknown` | `No workspace '<id>'; …`, naming those served | The workspace isn't served. |
| `invalid` | `Orbit is stopping.` | The workspace's host is closing. |
| `internal` | Why the store couldn't be read | The store's read of the turns failed. |

`MemoryUse` (`workspace_id`, `roles`) carries one `RoleMemoryUse` per role with turns, sorted by
role, and none when the workspace has none, in whole megabytes, as the field names say:

- `role`: the role whose turns they are.
- `turns`: how many it had, of the newest the store keeps.
- `typical_mb`: the median of each turn's highest `anon`, and `highest_mb`, the highest of them.
- `held_mb`: the size its latest turn's container held, `null` for no limit.
- `kills`: how many of its turns were killed for memory.

It belongs to no session and to no workspace's stream, so its envelope carries `workspace=null`
and `session=null`, and it's never logged. Only the connection that sent `ReadMemoryUse` gets it,
so an app a version older, which doesn't know the command, never does. The backend makes it with
`show_memory_use`, in `orbit.agent.domain.turn_memory`.

## Work before a proven habitat

A command that would start a role's work, but the planner's or the habitat builder's, is
refused while the repository's habitat has no proven slice (see
[The bootstrap image and work before a proven habitat](../habitats/bootstrap.md#work-refused-before-a-proven-habitat)):

| Code | Message | When |
|---|---|---|
| `not_configured` | `This repository has no proven habitat yet; build one first.` | `AddTask`, `AcceptTask` or `EditTask` for another role's task, `RunTasks`, `FireTrigger` but for a trigger queuing only the exempt roles' tasks that is neither a review's nor one that runs checks (`is_exempt_trigger`), or `SendMessage` to a conversational role other than the planner, while the habitat has never been proven. |
| `not_configured` | `Orbit runs agents only in git repositories; run git init here.` | The same commands, the planner's and the habitat builder's work included, in a workspace that isn't a git repository, which habitats can't work from a mirror of. Orbit refuses to serve such a workspace as it's added (see [Adding a workspace by its path](workspaces.md#adding-a-workspace-by-its-path)), so only a host built without a tree, as tests build one, answers so. |

The reasons are `HABITAT_NOT_READY` (`habitat_not_ready`) and `NOT_A_REPOSITORY`
(`not_a_repository`), `WorkRefusal`s in `orbit.protocol.habitats`, worded by `word_work_refusal`
and coded by `find_work_refusal_code` there; the backend's `refuse_workspace_work` and `refuse_work`,
in `orbit.agent.domain.run_images`, use them, and a verification step that can't run for want of
a proven habitat, or in a host without a tree, fails with the same words. `refuse_workspace_work` is the
one rule, taking the role, the habitat record, the workspace's kind (`repository` or
`directory`) and the first detection's `DetectionPhase`, in that order of precedence: a
`directory`, which no served workspace is, refuses every role, and a repository refuses nothing until its detection starts. The host only
gathers those, its workspace kind derived once from whether Entry gave it habitat checkouts,
which it does only in a git repository.

The habitat is judged by the record its detection holds, which the workspace's first detection
reads from the store as the orbit owning the repository opens it. A work command sent before that
detection has ended waits for it, so one sent as the workspace opens, as `orbit overview` sends
its task right after attaching, is judged by the habitat stored rather than refused for a record
not read yet. A read-only orbit detects no habitat, so it judges none: its work is taken, and
`RunTasks` queued until it owns the repository, its habitat judged only then. Taking the repository over
reads the super review count and the merge holds again, then starts the detection and waits for
its first to end before the work queued runs, which is judged then; it does so even when
announcing the ownership failed, so the queued work never runs unjudged. A detection that closing
stops, before or after it starts, ends those waits too. A work command whose wait ends once orbit
is closing is refused `invalid` with `Orbit is stopping.`, and one whose wait ends while a storage
halt is under way is refused `storage_failed`, as each would have been had it arrived then. A
takeover whose wait ends so is refused the same way, and runs none of its queued work, which stays
queued: the next work command handled, once a halt lifts, runs it first.

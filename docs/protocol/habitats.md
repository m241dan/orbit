---
type: concept
title: Habitats on the wire
description: HabitatChanged, the event that carries a workspace's habitat record to frontends, the Snapshot's habitat, and HabitatProgress, the lines of a habitat build's progress.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/agent/domain/habitats.py
  - src/orbit/agent/application/views.py
  - src/orbit/agent/application/habitat_detection.py
  - src/orbit/agent/application/habitat_builder.py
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
- `digest`: the digest of the habitat's slice, the image runs use, once it's built.
- `proven_at`: when it was last proven, and `failure`: why it last failed, if it did.

Every field but `workspace_id`, `state` and `source` defaults to `null`, so a peer may leave
them out. It's sent to the connections attached to the workspace whenever its record changes:
when a workspace opens with habitats on and detection finds a record other than the one stored
(see [Habitat records](../habitats/records.md#detection)), and as a build moves the record to
`building`, `proving`, then `proven` or `broken` (see
[Building and proving habitats](../habitats/building.md)); reopening with nothing changed sends
none. It belongs to no session, so its envelope carries `session=null`. The backend makes it from a
record with `show_habitat`, in `orbit.agent.domain.habitats`.

A `Snapshot`'s `habitat` is the attached workspace's habitat as a `HabitatChanged`, or `null`
while it has no record, and for an older peer; every Snapshot carries it, a read-only view of a
saved session's included. With habitats off, orbit detects nothing, sends no `HabitatChanged`,
and its Snapshots carry none.

`HabitatProgress` carries a line of a habitat build's output: `workspace_id`, `phase` (`build`,
`slice` or `prove`) and `line`. At most one goes out each 500 ms, a phase's last line always
sent (see [Progress](../habitats/building.md#progress)). Like `HabitatChanged`, it belongs to no
session and goes to the connections attached to the workspace.

The TUI, the web app and `orbit overview` accept both events and ignore them for now.

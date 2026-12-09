---
type: concept
title: The orbit protocol
description: How a frontend talks to orbit's backend by sending commands and reading events, where the messages are defined, and the plans behind it.
covers:
  - src/orbit/protocol/*.py
  - schema/protocol.schema.json
---

# The orbit protocol

A frontend talks to orbit's backend by sending commands and reading events. The concepts of this
area say how that conversation goes. The models in `orbit.protocol` define every message, and the
generated JSON Schema in `schema/protocol.schema.json` says what each one looks like on the wire
(see [The schema](schema.md)).

`orbit.protocol` also holds what both sides need to agree on about a project's docs bundle:
where it lives (`BUNDLE_ROOT`, `BUNDLE_FILES`, `BUNDLE_INDEX`), where its overview is written
(`OVERVIEW_PAGE`), and `has_bundle`, whether a project has a bundle given the files git tracks:
whether it tracks `docs/index.md`.

Commands flow from the frontend to the backend, and events from the backend to the frontend; each
travels in an envelope (see [Envelopes](envelopes.md)), every stream opens with a handshake (see
[The handshake](handshake.md)), and every command gets exactly one outcome (see
[Command outcomes](outcomes.md)).

The decisions behind all this are recorded in the plans:
[envelope and outcomes](../plans/00002-feature-envelope-and-outcomes.md),
[the join handshake](../plans/00003-feature-join-handshake.md) and
[the wire contract](../plans/00004-feature-wire-contract.md); for the transport,
[serve and connect](../plans/00009-feature-serve-and-connect.md); for attaching to sessions,
[attach and lifecycle](../plans/00010-feature-attach-and-lifecycle.md); for workspaces and
version 2, [many workspaces](../plans/00015-feature-many-workspaces.md); for version 3,
[verification through the planner](../plans/00049-feature-verification-through-planner.md); and,
for the batches whose messages version 4 changed, [batches](../plans/00059-feature-batches.md).
Commands became generic, with string lane and origin names, in
[generic commands](../plans/00001-refactor-generic-commands.md), and `seq` stopped being reused in
[seq reuse and forgotten replay](../plans/00014-bugfix-seq-reuse-and-forgotten-replay.md).

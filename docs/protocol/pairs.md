---
type: concept
title: Pairs on the wire
description: PairChanged, ContractChanged and PeerMessageSent, the events that carry a pair of tasks, its contract's changes and its sides' messages to frontends, and the Snapshot's pairs.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/protocol/models.py
---

# Pairs on the wire

Three events carry a [pair of tasks](../habitats/pairs.md) to frontends, each meant for the
connections of both of the pair's workspaces and logged in both sessions, so each envelope
carries its session:

- `PairChanged`: the pair as it now stands. `pair_id`; `state`, one of `draft`, `working`,
  `integrating`, `ready`, `landing`, `landed`, `escalated` and `given_up` (`PairState`);
  `provider_task` and `provider_workspace`, the side that lands first; `consumer_task` and
  `consumer_workspace`; `contract_version`, from 1; and `messages_used` and `revisions_used`.
  The last three default to 1, 0 and 0, so a peer may leave them out.
- `ContractChanged`: the pair `pair_id`'s contract reached `version`, from 1, with the `diff`
  from the one before, a unified diff of its text and each file it changed, empty by default.
- `PeerMessageSent`: the message `id` of the pair `pair_id`, from `from_task` in
  `from_workspace` to `to_task` in `to_workspace`, of `kind` `mail` or `contract_request`
  (`PeerMessageKind`), saying `text`.

A `Snapshot`'s `pairs` are the pairs with a side in the attached workspace, each as a
`PairChanged`; empty by default, and for an older peer.

Nothing sends them yet: orbit creates no pairs. The TUI, the web app and `orbit overview` accept
the three events and ignore them.

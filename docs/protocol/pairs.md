---
type: concept
title: Pairs on the wire
description: PairChanged, ContractChanged and PeerMessageSent, the events that carry a pair of tasks, its contract's changes and its sides' messages to frontends, the Snapshot's pairs, and EditContract, the command changing a draft pair's contract, with its refusals.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/protocol/models.py
  - src/orbit/protocol/commands.py
  - src/orbit/protocol/pairs.py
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
`PairChanged` as it now stands, its contract at its latest version, in the order they were
first kept; a pair only owned by the workspace, or between two others, isn't among them. Every
snapshot of the workspace fills them, the open session's and a saved one's read-only view alike,
read from the store just before the transcript, with their contracts' latest versions, in one
query (`find_versioned_pairs_of_workspace`), so a change made meanwhile is in the
transcript. They're empty by default, for an older peer, and without a store of pairs.

When the store can't be read, as when its database is locked or corrupt or a pair's row can't
be decoded, the snapshot's `pairs` are empty, the rest of it is published as ever, and an
`ErrorOccurred` coded `internal` follows it, after any saying the transcript couldn't be read,
to the attaching connection alone: `The pairs of tasks couldn't be read, so none are shown:
<why>`, worded by `word_unread_pairs` (`orbit.agent.domain.pair_proposals`). So a frontend
attaching to the open session or viewing a saved one knows its empty pairs may not be the
workspace's, where before it couldn't tell them from none.

`PairChanged` goes out, into the open session of each side's workspace, as a planner proposes a
pair, as the pair is accepted, given up or escalated, as its sides send mail, and as its
contract is edited or revised, which sends `ContractChanged` first. `PeerMessageSent` goes out
for each message a side sends, `mail` to the other side or a `contract_request` to the owning
planner, the latter's `to_task` empty (see [Paired tasks](../habitats/pairs.md#contract-changes)).
The TUI, the web app and `orbit overview` accept the three events and ignore them.

## EditContract

`EditContract` (`pair_id`, `text`, `files`, `services`, `steps`) changes the contract of a pair
while it's a draft: its prose, its files (relative path to text, none by default), the
`services` its integration check starts (`ContractService`: `workspace`, by id, `command`,
`port` and `ready`) and the `steps` it then runs (`ContractStep`: `workspace`, `command` and
`env`), none by default. It's a control-plane command, its envelope's `workspace` `null`, and it
gets exactly one outcome. Accepted, the contract is checked as a proposal's is and kept as its
next version, and both sides' connections get `ContractChanged`, with the diff from the version
before, then `PairChanged` at the new version; it doesn't count towards `revisions_used`, which
counts the changes made once the pair is working. Refused:

| Code | Message | When |
|---|---|---|
| `unknown` | `There's no such pair of tasks.` | No pair has the id, or no store keeps pairs. |
| `invalid` | `The pair is no longer a draft, so its contract can't be edited.` | The pair was accepted or given up. |
| `invalid` | `The contract isn't valid: <where and why>`, such as `steps.1.workspace: 'third' isn't either workspace of the pair` | The contract breaks a rule of `read_contract`'s (see [Its contract](../habitats/pairs.md#its-contract)). |

The reasons are `ContractEditRefusal`s in `orbit.protocol.pairs` (`UNKNOWN_PAIR`,
`PAIR_NOT_DRAFT` and `CONTRACT_INVALID`), worded by `word_contract_edit_refusal` and coded by
`find_contract_edit_refusal_code` there.

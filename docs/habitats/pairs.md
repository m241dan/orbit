---
type: concept
title: Paired tasks
description: Pairs of tasks in two workspaces that land together, their states, the contract each change makes a new version of and how a contract is checked, the peer messages their sides send, contract_revisions, and how pairs are stored in the SQLite store and deleted when either side's workspace is purged.
covers:
  - src/orbit/agent/domain/pairs.py
  - src/orbit/agent/external/sqlite_pairs.py
---

# Paired tasks

When one repository's change can't pass its checks without another's, such as an API and its
client, a pair of tasks splits the work between them, one task in each workspace, which land
together (see the [Paired tasks plan](../plans/00086-feature-paired-tasks.md)). So far orbit
keeps their records and has their rules; nothing creates a pair yet, and the planner can't
propose one. A pair's task on the board of the workspace that didn't propose it is to carry the
task origin `paired` (`PAIRED_ORIGIN`, in `orbit.protocol`).

## A pair

A pair (`TaskPair`, in `orbit.agent.domain.pairs`) holds:

- `id`, and `owner_workspace_id`: the workspace whose planner proposed it and decides on it.
- `provider` and `consumer`: its two tasks, each a `TaskRef` (`workspace_id`, `task_id`). The
  provider lands first, then the consumer (`choose_landing_order`).
- `contract_id`: its contract.
- `state`: `draft`, `working`, `integrating`, `ready`, `landing`, `landed`, `escalated` or
  `given_up` (`PairState`, in `orbit.protocol`).
- `messages_used` and `revisions_used`: the peer messages its sides sent and the changes made
  to its contract after the first version.

## Its contract

A contract (`Contract`) is versioned: each change makes a new `version` of the same `id`,
numbered from 1, kept beside the others. Each version has its prose, `text`; its `files`, by
path relative to the repository; the `services` its integration check starts
(`ServiceSide`: the `workspace_id` it runs in, its `command`, program first, its `port` and its
`ready` URL); and the `steps` it then runs, in order (`IntegrationStep`: `workspace_id`,
`command` and `env`).

`read_contract(arguments, workspaces)` reads a call's contract into its `ContractTerms` (`text`,
`files`, `services`, `steps`) or refuses it with a `ContractRefused`, naming the first argument
at fault and why:

- more than 64 files (`CONTRACT_FILES`), or more than 256 KB of them in all, in UTF-8
  (`CONTRACT_BYTES`): `files: Value error, 65 files are more than 64`;
- a path that's empty, absolute or has a `..` part: `files: Value error, '../x' isn't a
  relative path inside the project`;
- a port outside 1–65535: `services.1.port: Input should be greater than or equal to 1`;
- a `ready` URL that isn't `http://localhost` on the service's own port:
  `services.1: Value error, 'http://example.com:8000/health' isn't an http://localhost:8000/ URL
  for the service`;
- a service or step in a workspace that's neither of the pair's two: `steps.2.workspace:
  'third' isn't either workspace of the pair`;
- a command that's empty, a missing `text`, or an argument it doesn't know.

`diff_contracts(old, new)` is the unified diff from one version to another: of the text,
labelled `contract v<n>`, then of each file that changed, by path, labelled `v<n>/<path>`, one
added or removed diffed against `/dev/null`.

### contract_revisions

The project setting `contract_revisions` (default 3, at least 1, in
[`.orbit/config.toml`](../configuration/project-config.md)) counts a pair's contract changes
after the first version: the change that would reach it escalates the pair rather than being
applied. `is_spent(pair, contract_revisions)` is true once `revisions_used + 1` reaches the
limit, so by default two revisions apply and the third escalates; with 1, the first does.

## Peer messages

A peer message (`PeerMessage`) has an `id`, its `pair_id`, the task it's `from_task` and the
one it's `to_task` (each a `TaskRef`), its `kind`, `mail` to the other side or a
`contract_request` to the planner that owns the pair (`PeerMessageKind`), and its `text`.
`cut_message` keeps a text within 8 KB in UTF-8 (`PEER_MESSAGE_BYTES`), cutting a longer one at
a whole character and ending it `[… cut]`. A message waits for its task, not an agent, until
it's marked read.

## Storage

Pairs are kept in the [SQLite store](../storage/sqlite-store.md), in tables migration 22 adds:
`task_pairs`, one row per pair, each side's workspace and task in columns of their own;
`contracts`, one row per version, keyed by `(id, version)`, its files, services and steps as
JSON; and `peer_messages`, one row per message in the order sent, with a `read` flag. The
store, the `PairStore` port (`SqliteStore` implements it, with `sqlite_pairs`), saves and loads
a pair, finds the pairs with a side in, or owned by, a workspace, and the pair a task is a side
of, saves and loads a contract's version, and adds messages, lists a task's unread ones in the
order sent and marks them read. A row that isn't a valid record fails to read with
`ReadFailed`, naming it.

A pair belongs to no single workspace, so none of these tables has a `workspace_id` column.
Purging a workspace, as [`orbit db forget`](../storage/forgetting.md) or a server's purge does,
deletes by name, in the same transaction as its other records, every pair it owns or has a side
in, with that pair's contracts and messages; pairs between other workspaces stay.

Pairs go to frontends as `PairChanged`, `ContractChanged` and `PeerMessageSent` (see
[Pairs on the wire](../protocol/pairs.md)).

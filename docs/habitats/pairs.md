---
type: concept
title: Paired tasks
description: Pairs of tasks in two workspaces that land together, how the planner proposes one with propose_paired_task and its refusals, accepting and removing both drafts together, editing a draft's contract, their states, the contract each change makes a new version of and how a contract is checked, the peer messages their sides send, contract_revisions, and how pairs are stored in the SQLite store and deleted when either side's workspace is purged.
covers:
  - src/orbit/agent/domain/pairs.py
  - src/orbit/agent/domain/pair_proposals.py
  - src/orbit/agent/application/task_pairs.py
  - src/orbit/agent/external/sqlite_pairs.py
---

# Paired tasks

When one repository's change can't pass its checks without another's, such as an API and its
client, a pair of tasks splits the work between them, one task in each workspace, which land
together (see the [Paired tasks plan](../plans/00086-feature-paired-tasks.md)). So far the
planner proposes pairs, and they're accepted, removed and their contracts edited as drafts;
their agents get no contract or mail yet, and nothing integrates or lands them together.

## Proposing a pair

While habitats are enabled, the planner, alone among the conversational roles, has
`propose_paired_task(other_workspace, contract, this_task, other_task, provider)`; with them
off, no role is granted it. `other_workspace` is another workspace the same `orbit serve`
serves, by its id or its path; `contract` its text, files, services and steps, each service
and step naming its workspace as `this`, `other`, an id or a path; `this_task` and `other_task`
each a `title` and a `prompt`; and `provider`, `this` by default or `other`, the side that lands
first. `TaskPairs` (`orbit.agent.application.task_pairs`), one per control plane, keeps the
pairs: it finds each workspace served as a side through the control plane's hosts, loads, saves
and publishes, and asks `orbit.agent.domain.pair_proposals` for the rules: a proposal's
arguments, the names its contract may give each side (`alias_sides`), the pair it starts, a
draft pair accepted (`accept_pair`) or given up (`give_up_pair`), and its contract's next
version (`revise_contract`).

A proposal accepted adds a coder's draft to each side's board: the planner's own, from the
planner, with origin `planner`, and the other's, from orbit itself, with origin `paired`
(`PAIRED_ORIGIN`, in `orbit.protocol`). The pair is kept as a `draft`, its contract at version
1, both sides' open sessions get `PairChanged`, and the planner is told the pair's id and both
drafts (`Proposed pair <id>: added draft task 3 here and draft task 1 in workspace 'client';
accepting or removing either does the same to both.`). At the `auto` depth, the planner's own
draft is accepted as its other drafts are, and so the other side's with it.

It's refused with a tool error, adding nothing:

| When | Says |
|---|---|
| Habitats aren't enabled | `Paired tasks need habitats, and they aren't enabled on this orbit.` |
| The other workspace isn't served | `No workspace 'web' is served by this orbit.` |
| It's the planner's own | `'api' is your own workspace; pair with another one.` |
| It has no open session, as it's closing | `Workspace 'web' has no open session to add its task to.` |
| Either side's habitat has no slice proven, as `choose_run_start` would refuse its runs | `The habitat of workspace 'web' isn't proven yet; both sides need a proven habitat.` |
| The contract breaks a rule of `read_contract`'s | `The contract isn't valid: <where and why>` |
| A task lacks a title, or an argument isn't of its kind | such as `other_task: A task needs a title.` |
| Either side's coder is disabled | the coder's disabled note |
| No control plane keeps pairs, as in a test without a store | `Paired tasks need orbit serve, which keeps them, serving both workspaces.` |

The planner's instructions say to pair only when one side's checks can't pass without the
other's change, to split every other change into separate tasks, and to ask the user how to split
a change across more than two repositories.

## Accepting and removing a pair

Accepting either side's draft, with `AcceptTask` or as the `auto` depth accepts the planner's
drafts, accepts the other side's too, if it's still a draft, and the pair becomes `working`.
Removing either side's draft, with `RemoveTask` or the planner's `remove_draft`, removes the
other's, if it's still a draft, and the pair becomes `given_up`. Both sides' open sessions get
`PairChanged` each time. A pair that isn't a draft any more is left as it is.

Accepting either side's draft is refused, changing neither draft and leaving the pair a draft,
when the other side's draft couldn't be accepted in its own workspace: its coder is disabled
there, or its habitat isn't ready for it, as that workspace's own `AcceptTask` checks
(`check_role_work`, in `orbit.agent.domain.run_images`, which both use). The refusal keeps the
other side's code and names its workspace, as in `The paired task in workspace 'client' can't
be accepted: coder is disabled in this project's configuration.`, and the `auto` depth,
accepting the planner's drafts, meets it as any refusal and leaves both drafts for you.

That check comes before the accepting side's own draft is accepted, and the other side's gates
can change while that is saved and the pair looked up: its coder disabled, or its habitat
rebuilding. So they're checked again as the other side's draft is accepted. If that refuses,
the accepting side's draft stays accepted, as it already is, and its coder works, so the pair
is saved `working` all the same and both sides' open sessions get `PairChanged` saying so; but
the other side's draft stays a draft and its lane isn't kicked, and the accepting side's open
session also gets `ErrorOccurred` with the refusal's code and the same words, naming the other
workspace. The pair's contract can no longer be edited, as for any working pair. The other
side's draft can be accepted later in its own session, once its gates allow it, and its coder
then builds against the same contract; if its workspace opens another session first, the draft
is left in the saved one, and the pair still works.

The pair is the owner's planner's to decide on, so only the accepting side's depth counts: at
the `auto` depth, the owner accepts the other side's draft with its own, whatever depth the
other workspace's planner is at. The other side's draft is orbit's own, with origin `paired`, not
its planner's, so its autopilot never accepts it at any depth, and its workspace's own gates,
its coder enabled and its habitat ready, are still checked first.

A task's id is its session's own, and a fresh session numbers its tasks from 1 again, so each
side of a pair names the session its draft was added in. Only a task of that session is the
pair's side, and the other side's draft is accepted or removed only while its workspace still
has that session open; once it has opened another, its board is left alone, and the pair still
works or is given up.

While the pair is a draft, `EditContract` (see [Pairs on the wire](../protocol/pairs.md))
replaces its contract with a new version, checked as a proposal's is; it's refused once the pair
is working.

## A pair

A pair (`TaskPair`, in `orbit.agent.domain.pairs`) holds:

- `id`, and `owner_workspace_id`: the workspace whose planner proposed it and decides on it.
- `provider` and `consumer`: its two tasks, each a `TaskRef` (`workspace_id`, `session_id`,
  `task_id`). The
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

- a `text` of more than 64 KB in UTF-8 (`CONTRACT_TEXT_BYTES`): `text: Value error, 65537
  bytes are more than 65536`;
- more than 64 files (`CONTRACT_FILES`), or more than 256 KB of paths and contents in all, in
  UTF-8 (`CONTRACT_BYTES`): `files: Value error, 65 files are more than 64`, `files: Value
  error, 262145 bytes are more than 262144`;
- a path that's empty, absolute or has a `..` part: `files: Value error, '../x' isn't a
  relative path inside the project`. The check is lexical only: whoever writes the contract's
  files into a worktree must still resolve symlinks there and confirm each path stays inside
  it;
- more than 16 services (`CONTRACT_SERVICES`) or 32 steps (`CONTRACT_STEPS`): `services:
  Value error, 17 services are more than 16`;
- a service's or step's command of more than 64 arguments, its program included
  (`COMMAND_ARGUMENTS`), or with an argument of more than 4 KB in UTF-8 (`ARGUMENT_BYTES`):
  `services.2.command: Value error, 65 arguments are more than 64`, `steps.1.command: Value
  error, argument 2 has 4097 bytes, more than 4096`;
- a step's `env` of more than 64 entries (`STEP_ENV_ENTRIES`), or more than 16 KB of names and
  values in all, in UTF-8 (`STEP_ENV_BYTES`): `steps.1.env: Value error, 65 entries are more
  than 64`;
- a port outside 1–65535: `services.1.port: Input should be greater than or equal to 1`;
- a `ready` URL of more than 2 KB in UTF-8 (`READY_URL_BYTES`): `services.1.ready: Value
  error, 2049 bytes are more than 2048`;
- a service's or step's `workspace` of more than 256 bytes in UTF-8 (`WORKSPACE_BYTES`):
  `steps.1.workspace: Value error, 257 bytes are more than 256`;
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

Pairs are kept in the [SQLite store](../storage/sqlite-store.md), in tables migration 22 adds,
and migration 23 gives each side's session, of a pair and of a message, a column of its own:
`task_pairs`, one row per pair, each side's workspace and task in columns of their own;
`contracts`, one row per version, keyed by `(id, version)`, its files, services and steps as
JSON; and `peer_messages`, one row per message in the order sent, with a `read` flag. The
store, the `PairStore` port (`SqliteStore` implements it, with `sqlite_pairs`), saves and loads
a pair, finds the pairs with a side in, or owned by, a workspace, in the order first saved, and
the pair a task is a side of, the first created if there are more (saving a pair again updates
its row in place, so it keeps its place), saves and loads a contract's version and loads its latest, and adds messages, lists a task's unread ones in the
order sent and marks them read. A row that isn't a valid record fails to read with
`ReadFailed`, naming it.

A pair belongs to no single workspace, so none of these tables has a `workspace_id` column.
Purging a workspace, as [`orbit db forget`](../storage/forgetting.md) or a server's purge does,
deletes by name, in the same transaction as its other records, every pair it owns or has a side
in, with that pair's contracts and messages; pairs between other workspaces stay.

Pairs go to frontends as `PairChanged`, `ContractChanged` and `PeerMessageSent` (see
[Pairs on the wire](../protocol/pairs.md)).

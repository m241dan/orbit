---
type: concept
title: Paired tasks
description: Pairs of tasks in two workspaces that land together, how the planner proposes one with propose_paired_task and its refusals, accepting and removing both drafts together, editing a draft's contract, their states, the contract each change makes a new version of and how a contract is checked, the contract in each paired coder's brief and mounted read-only, the peer mail its coders send with send_to_peer and read with check_peer, the line saying mail waits, the contract changes a coder asks for with request_contract_change and the planner makes with revise_contract, each side told the diff, contract_revisions and the escalation that stops both sides, the pair-integration hold that parks each side's verified work, the integration check in a pod of both sides' containers, the fixes a failing check gives both sides, the landing order, provider first, what re-arms a refused landing or a failed check or landing, and how pairs are stored in the SQLite store and deleted when either side's workspace is purged.
covers:
  - src/orbit/agent/domain/pairs.py
  - src/orbit/agent/domain/pair_proposals.py
  - src/orbit/agent/domain/peer_mail.py
  - src/orbit/agent/domain/contract_changes.py
  - src/orbit/agent/application/task_pairs.py
  - src/orbit/agent/domain/pair_integration.py
  - src/orbit/agent/application/pair_landings.py
  - src/orbit/agent/application/integration_pod.py
  - src/orbit/agent/application/pair_parking.py
  - src/orbit/agent/application/workspace_pairs.py
  - src/orbit/agent/external/sqlite_pairs.py
---

# Paired tasks

When one repository's change can't pass its checks without another's, such as an API and its
client, a pair of tasks splits the work between them, one task in each workspace, which land
together (see the [Paired tasks plan](../plans/00086-feature-paired-tasks.md)). The planner
proposes pairs, and they're accepted, removed and their contracts edited as drafts; while a pair
works, its coders get its contract, send each other mail through orbit and ask the planner to
change the contract, which it revises until the pair's changes run out and it's escalated. Each
side's verified work waits, parked, until both sides' has, then an integration check runs both
habitats together, and the pair lands, provider first.

## Proposing a pair

The planner, alone among the conversational roles, has
`propose_paired_task(other_workspace, contract, this_task, other_task, provider)`.
`other_workspace` is another workspace the same `orbit serve`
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
  provider lands first, then the consumer (`choose_landing_order`). `name_side(pair, task)`
  says which side a task is (`PairSideName`), `find_other_side(pair, task)` gives the other, and
  `find_owner_side(pair)` the side in the owner's workspace.
- `contract_id`: its contract.
- `state`: `draft`, `working`, `integrating`, `ready`, `landing`, `landed`, `escalated` or
  `given_up` (`PairState`, in `orbit.protocol`). Only a `working` pair (`is_working`) carries
  its sides' mail and their requests to change its contract; an `escalated` one (`is_escalated`)
  can't be revised and queues no fixes.
- `messages_used` and `revisions_used`: the peer messages its sides sent and the changes made
  to its contract after the first version.

## Its contract

A contract (`Contract`) is versioned: each change makes a new `version` of the same `id`,
numbered from 1, kept beside the others. Each version has its prose, `text`; its `files`, by
path relative to the repository; the `services` its integration check starts
(`IntegrationService`: the `workspace_id` it runs in, its `command`, program first, its `port` and its
`ready` URL); and the `steps` it then runs, in order (`IntegrationStep`: `workspace_id`,
`command` and `env`).

`read_contract(arguments, workspaces)` reads a call's contract into its `ContractTerms` (`text`,
`files`, `services`, `steps`) or refuses it with a `ContractRefused`, naming the first argument
at fault and why:

- a `text` of more than 64 KB in UTF-8 (`MAX_CONTRACT_TEXT_BYTES`): `text: Value error, 65537
  bytes are more than 65536`;
- more than 64 files (`MAX_CONTRACT_FILES`), or more than 256 KB of paths and contents in all, in
  UTF-8 (`MAX_CONTRACT_BYTES`): `files: Value error, 65 files are more than 64`, `files: Value
  error, 262145 bytes are more than 262144`;
- a path that's empty, absolute or has a `..` part: `files: Value error, '../x' isn't a
  relative path inside the project`. The check is lexical only: whoever writes the contract's
  files into a worktree must still resolve symlinks there and confirm each path stays inside
  it;
- more than 16 services (`MAX_CONTRACT_SERVICES`) or 32 steps (`MAX_CONTRACT_STEPS`): `services:
  Value error, 17 services are more than 16`;
- a service's or step's command of more than 64 arguments, its program included
  (`MAX_COMMAND_ARGUMENTS`), or with an argument of more than 4 KB in UTF-8 (`MAX_ARGUMENT_BYTES`):
  `services.2.command: Value error, 65 arguments are more than 64`, `steps.1.command: Value
  error, argument 2 has 4097 bytes, more than 4096`;
- a step's `env` of more than 64 entries (`MAX_STEP_ENV_ENTRIES`), or more than 16 KB of names and
  values in all, in UTF-8 (`MAX_STEP_ENV_BYTES`): `steps.1.env: Value error, 65 entries are more
  than 64`;
- a port outside 1–65535: `services.1.port: Input should be greater than or equal to 1`;
- a `ready` URL of more than 2 KB in UTF-8 (`MAX_READY_URL_BYTES`): `services.1.ready: Value
  error, 2049 bytes are more than 2048`;
- a service's or step's `workspace` of more than 256 bytes in UTF-8 (`MAX_WORKSPACE_BYTES`):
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
limit, so by default two revisions apply and the third escalates; with 1, the first does. The
owning workspace's setting counts (`Limits.contract_revisions`). See [Contract
changes](#contract-changes).

## Paired coders

A coder whose task is a side of a `working` pair, or fixes one, is that side's coder. Its
task's place in the pair (`Pairing`, in `orbit.agent.domain.peer_mail`: the pair, its task, its
side, `provider` or `consumer`, and the contract's latest version) is found as each agent is
launched (`find_pairing`). A fix's place is that of the task its chain of fixes started from
(`find_root_id_even_removed`, in `orbit.agent.domain.fix_chains`, the one walk up a chain of fixes, which the
workspace host gives the board's tasks), so a fix's agent works to the same contract and reads the
same mail. A cycle of fixes ends at the last task before it repeats. A pair keeps its sides by
task id, and removing a task that's no longer a draft leaves its pair as it is, so a fix whose root
was removed from the board still finds the root's pairing by the removed root's id, where a merge
hold's `find_root_on_board` stops at the last task still on the board.
`WorkspacePairs` (in `orbit.agent.application.workspace_pairs`), one per workspace host, finds it
through the control plane's `TaskPairs`, in the workspace's open session; the desk keeps it for
the agent while it runs. The same facade carries the planner's proposals and revisions, the
board's accepted and removed drafts and the session's pairs read to the control plane's pairs,
each as a task of the open session; with none given, as before a control plane serves the host,
it refuses proposals and revisions with `PAIRS_UNAVAILABLE`, mail with `PAIR_GONE` and change
requests with `REQUEST_GONE`, finds no pairing and reads no pairs (`NO_WORKSPACE_PAIRS`).

Its `get_task` brief ends with a section on the pair (`word_pair_brief`, appended by
`task_brief`): which side it works on and which lands first, the contract's text and version,
that the contract's files are at `/work/.orbit-contract/`, read-only, the peer tools, to call
`check_peer` before `complete_task`, and to send questions about the interface itself to the
planner with `request_contract_change` rather than settle them with the other side. Its turn's
container, and each of its steps' containers, bind the contract's files read-only at
`/work/.orbit-contract`, written once per version to `<state>/contracts/<contract-id>/<version>/`
(see [A run's mounts](mounts.md)); neither side can change them, and neither container binds
the other side's checkout or mirror. The contract a run and its recheck after a rebase bind is
found apart from the pairing (`find_contract`), for a pair from `working` until it has landed
(`is_bound`), so a side landing while its pair is `landing` rechecks with the same latest version
its run's checks had.

A coder whose task is in no working pair has none of this: its brief, tools and replies are as
they were.

## Peer mail

A paired coder is granted `send_to_peer(text)` and `check_peer()`, besides its role's other
tools; every other agent goes without them, its launch, its tool listing and its calls alike
(`AgentDesk.grant_tools`). Neither waits for the other
side.

- `send_to_peer` stores a `mail` message for the other side's task, cut at 8 KB
  (`write_mail`), adds one to the pair's `messages_used`, and tells both workspaces'
  connections with `PeerMessageSent` and `PairChanged`, each logged in both sessions. It
  replies `Sent; the other side reads it with check_peer.`, adding `It was over 8 KB, so only its
  start was kept.` for a cut one. A blank text is refused (`send_to_peer needs a text to send.`),
  as is mail once the pair, as loaded at sending, no longer works (`Your task's pair no longer
  works, so the message wasn't sent.`, decided by `write_mail` with the same working check as
  `find_pairing`); neither is kept or counted. Messages are counted one at a time, so two sides
  sending at once both count, and each is kept with its count in one store write
  (`add_counted_message`): when the store fails, neither the message nor its count is kept,
  nothing is told, and the coder's call fails, so sending again leaves no second copy.
- `check_peer` returns the messages waiting for its task, oldest first, each headed with its
  side and when it was sent (`From the provider side, at 2026-12-18 09:30:05 UTC:`), and marks
  them read; `No peer messages.` when none wait.

Every Orbit tool reply to a paired coder, `check_peer`'s aside, ends with a line while mail
waits for its task: `1 peer message waiting: call check_peer.`, `2 peer messages waiting: call
check_peer.` (`add_mail_waiting`, in `AgentDesk._handle`). The mail is counted in the store
(`PairStore.count_unread_messages`, one `COUNT(*)` in SQLite), without loading it. When the mail
can't be counted, the reply goes without it.

Mail waits for the task, not the agent: a fix of the task, or a fresh agent on it, reads what
an earlier agent left unread.

## Contract changes

Neither side settles the interface with the other: a paired coder that needs the contract
changed asks the planner that owns the pair, and only that planner changes it. The rules are in
`orbit.agent.domain.contract_changes`; `TaskPairs` loads, asks, saves and publishes.

- A paired coder is also granted `request_contract_change(change, reason)`, both needed
  (`request_contract_change needs the change you ask for and the reason for it.` otherwise). It
  stores a `contract_request` message from its task to the owning workspace and no task (an
  empty session and task id), cut at 8 KB, tells both workspaces with `PeerMessageSent`, and
  replies `Sent to the planner; carry on with what you can.` It doesn't count in
  `messages_used`, and it's refused once the pair no longer works (`Your task's pair no longer
  works, so the request wasn't sent.`). The owning workspace's open session gets a `Notice`, and
  its planner a turn of its own, as a consultation's reply reaches its asker (`PlannerSeat.deliver`,
  waiting while the session is halted), both saying: `The consumer side (task 1 in workspace
  'client') asks to change the contract of pair <id> (version 1): <change> Because: <reason>.
  Answer with revise_contract, or tell the owner.`
- The planner, alone among the conversational roles, has
  `revise_contract(pair_id, text, files, services, steps)`: the whole new contract, its services
  and steps naming their workspace as `this` (the owner's), `other`, or an id. It's refused for a
  pair the planner's workspace doesn't own or there's none of (`You own no pair 'p9'.`), one that
  isn't `working` or `integrating` (`Pair <id> isn't being worked on or integrated, so its
  contract can't be revised.`), one escalated (`Pair <id> is escalated, so its contract can't be
  revised; the owner decides how to go on.`), and a contract `read_contract` refuses (`The
  contract isn't valid: <where and why>`). Otherwise it saves the next version and adds one to
  the pair's `revisions_used` in one store write (`save_counted_contract`), so when the store
  fails neither is kept, nothing is told and the planner's call fails, and a retry makes that
  same version; then it tells both workspaces with `ContractChanged` (its `diff_contracts`
  from the version before) and `PairChanged`, writes the version's files where each side's runs
  mount them (a failure there is reported as an `ErrorOccurred` and the next run that mounts them
  tries again), and replies `Revised the contract of pair <id> to version 2; each side is told
  the change on its next call to orbit.` Revisions of a pair and its mail are counted one at a
  time.
- Each side's running agent is told on its next Orbit tool call: the desk looks its task's place
  in the pair up afresh before answering (`AgentDesk._renew_pairing`), so a `get_task` then
  briefs on the new version, and the reply ends, after the mail line if any, with `The contract
  changed to version <n>:` and the diff from the version the agent last knew
  (`word_contract_change`). That's once per side per version: the next reply goes without it,
  and an agent launched after the change knows the new version from its brief. Its turn's
  container keeps the files of the version it was launched with; the next run of the task mounts
  the new one. If the pair can't be read, the reply goes on as the agent last knew it.

### Escalation

The revision `is_spent` says reaches `contract_revisions` isn't applied: the pair is saved
`escalated`, its contract staying at the version before, and both workspaces get `PairChanged`.
Each side whose workspace is served with the pair's session open has its task given up
(`PairSide.give_up_pair`) with the reason `The pair's contract changed too often; the owner
decides how to go on.`: first the task and each fix of it waiting to run in its lane, pending or
cut short, end `gave_up` on the board (`TaskBoard.give_up_waiting`), their waits for the habitat
dropped, so none starts later unpaired; then each running agent on the pair or on one of those
tasks, a fix's included and one not yet launched (`AgentDesk.give_up_pair`), has its task given
up as orbit decides (`AgentRun.end_given_up`): its run ends as its own `give_up` would, the agent
given `exit_grace` to exit and then stopped, and its work kept as a given-up task's is. An agent
whose work orbit is already verifying is left to finish that. Should that verification fail, or
any later one in a chain of fixes that started at a side of an escalated pair (`is_escalated`,
`WorkspacePairs.find_escalated`), the lane queues no fix, as one would run unpaired, and the workspace
gets a `Notice` instead (`word_fix_withheld`): `Task 3 failed its verification, but no fix of it
is queued: pair <id> is escalated, so a fix would run without its contract. Decide how to go
on.` The lane asks again as it starts a fix, before its agent launches, as the pair may have
escalated while the fix was being queued: a fix of such a chain then ends `gave_up` with the
escalation's reason, and the workspace gets the same notice, naming the task it fixes.

How each side ended (`SideEnd`, `find_side_end`, from the task's chain of fixes on the board and
whether giving it up `stopped` a run or a waiting task, `SideStop`) is `given_up`; `verifying`,
while orbit verifies the work of its task or a fix of it; `idle`, with nothing running or waiting to run; or
`not_served`, its workspace not served or with another session open. `revise_contract` replies,
as an error, `Pair <id> is escalated: its contract changed too often, so this change wasn't
applied.` and, when both sides' tasks were given up, `Both sides' tasks are given up with their
work kept, and the owner decides how to go on.` (`word_escalated`). Otherwise it names each side,
`The provider's task 3 in workspace 'api' is given up with its work kept; the consumer's task 1
in workspace 'client' isn't given up, as orbit is verifying its work. The owner decides how to go
on.`, the reason being `orbit is verifying its work`, `it had nothing running or waiting to run`
or `its workspace isn't served with the pair's session open`. Both workspaces then get a `Notice`
(`word_escalation_notice`): `Pair <id>'s contract changed too often, so the pair is escalated:
the provider's task 3 in workspace 'api' and the consumer's task 1 in workspace 'client' were
given up with their work kept. Decide how to go on.`, or, when not both were, each side named as
the reply names it, `the provider's task 3 in workspace 'api' was given up with its work kept,
and the consumer's task 1 in workspace 'client' wasn't given up, as orbit is verifying its work.
Decide how to go on.` A later run on an escalated pair's task, as the user runs it again, works
as an unpaired one, without its contract or the peer tools, and the pair's contract can't be
revised.

As a pair's contract can be revised while it's `integrating`, a revision can escalate it while
its check runs. Its check and landing then move it no further (`move_pair` refuses any move out
of `escalated` or `landed`, or one the check and landing don't make): a failing check gives
neither side a fix, a passing one lands nothing, and the pair stays `escalated`. A revision loads
and saves the pair holding the same lock as the check and landing's moves
(`PairLandings.moving`), as mail counted on the pair does, so neither loses the other's change.

## Integration and landing

### The hold

When a coder's task that's a side of a `working` pair, or a fix of one, passes its own
verification, its work lane doesn't land it: it commits the work and parks it, taking its
commits off the coder's branch under a set-aside ref (`WorkLane`'s parking, as `CoderTree`'s
`set_aside` does for refused work), so the next task in that workspace starts without it and
lands alone. The hold is the task's alone: unpaired tasks land as before, and the workspace's
own [merge holds](../verification/merge-holds.md) are unchanged. While it's parked, the session's
`merge_holds` show it with the pair's id as its `set`, the parked tip as its `commit` and the
reason `pair-integration` (`describe_parked_hold`; `PAIR_INTEGRATION` in `orbit.protocol`), which
a frontend can word as the pair waiting on its integration check, not as merges held (see
[Merge holds](../verification/merge-holds.md#paired-tasks-holds)), and the review lane hears of the task only
once it lands. Parked work is the open session's, saved with it (each side's task, the pair,
the parked commits' start, tip and subjects, the base it parked on and its set-aside ref):
switching sessions leaves it with the session it belongs to, under its ref, and opening that
session again, or restarting orbit, parks it again.

### The integration check

Once both sides' work is parked (or, after a landing that failed partway, the provider's has
landed), the pair is `integrating` (`start_integrating`), and `PairLandings` runs its check in
the background, one at a time per pair:

1. The pair takes its check place once, before either side enters the pod: both sides'
   containers' memory as one hold (the sum of their limits, `count_pod_memory`, none held when
   neither is limited), waiting ahead of scenario writers, arbiters and hidden sets' runs as a coder
   does, then one check slot, through the provider's open session's `CheckSeat`,
   asked for as the provider's task, so its wait shows on the provider's row only; both are kept
   until the check ends, however it ends, cancelled too. A side whose workspace isn't served or
   that runs no steps in containers is refused before anything is waited for. Removing the
   provider's workspace or switching its session while the pair waits drops the wait, and the
   check is refused as the provider not served; a consumer removed meanwhile is found gone once
   the place is granted, refusing the check the same way and giving the place back. Then each
   side holds the digest of its habitat's slice and makes the copy of its work
   (`PairParking.enter_pod_side`), taking no slot or memory of its own.
2. A pod with no network is started (`HabitatRuntime.start_pod`, labelled `orbit.pair` with the
   pair's id) with one container per side, provider first: from its slice, as the mapped user,
   its parked work copied out of its tree (`CoderTree.copy`) and mounted as an overlay, its
   mirror read-only, and the contract's files read-only at `/work/.orbit-contract`
   (`build_pod_spec`). Neither container mounts the other side's checkout.
3. Each of the contract's services is spawned in its side's container and kept running, then
   asked, every second up to 120 times, from inside that container, whether its `ready` URL
   answers 2xx: through `curl -fsS`, else `wget -q -O-`, else Python's `urllib`, the URL passed
   as an argument (`build_ready_probe`), through `orbit.execution`'s `wait_until_ready`. A service
   that exits first, or never answers, fails the check.
4. The steps run in order, each in its side's container through the workspace's step runner, its
   `env` set through `env --` (`build_step_command`), named `step <n> (<command>)`.
5. The pod is removed however the check ends, cancelled too; a removal that fails is recorded on
   the pair's `orbit.pair.integration` span.

A side whose workspace isn't served with the pair's session open, whose steps don't run in
containers or whose habitat isn't proven, or whose contract files or copy can't be made, fails
the check at `the pod's start`, as a pod that can't start does.

### Fixes

A failing check sends the pair back to `working` and gives each side still parked a fix of its
parked task, queued as a fix is and its lane kicked if it starts by itself, with the failing
step's or service's output, worded for the side (`word_integration_fix`): `The integration
check failed at step 1 (npm test), run in client (your side): <output>`, or `(the other side)`,
then asking it to fix its own part. As the fix starts, Orbit records the tree's head, the base
the fix's tree was prepared at, as the fix's start, which its verification diffs from, for the
spec folder (see [Finding proofs](../reviews/proofs.md#verifying-a-claim)) as for
`ORBIT_CHANGED_SINCE`, and which a fallback fix of it keeps; a spec file the base gained since the
work parked, or a rebase of the parked work before the fix started, is so no change of the fix's.
Then its lane brings the parked work back onto
the tree (`CoderTree.restore_aside`) for it to fix: its commits replayed as they were, or, where
they conflict, as when the base moved since it parked, their changes applied by a three-way
merge, not committed, the conflicts marked in the files for the fix to resolve. The work stays
parked until it's back on the tree: if git can't bring it back either way, the fix gives up
before its agent starts, saying the work stays parked and the ref it's kept on
(`word_parked_work_kept`). Its verified work parks again, with the work it fixed, and both sides
stay held until both have parked again, when the check runs again.

### Landing

A passing check makes the pair `ready`, then `landing` (`PairChanged` each time): the provider's
work is brought back onto its tree and lands as work waiting for merges does, rechecked after a
rebase with a copy of Orbit's spec folder built from the new base bound (see
[A run's mounts](mounts.md#making-them)); once it has, the consumer's lands the same way. If the consumer's base moved since its
work parked, as when an unpaired task landed in its workspace meanwhile, its work is first moved
onto the base and parked again there (`WorkLane.rebase_parked`), and the pair goes back to
`integrating` for the check to run again before it lands. When both have landed, the pair is
`landed`.

A side that doesn't land sends the pair back to `working`, and both workspaces get a `Notice`:
`The paired work in api didn't land, so the pair works on: <reason>`. The reason is the merge's
(its work parked again), a landing refused (its work set aside, as refused work is), `Merges are
held in this workspace, so the paired work waits.`, `The session is halted, so nothing lands.`,
for work that no longer applies on the base, `The paired work no longer applies cleanly on
the base, so it stays parked under its ref.`, or, for work carrying a recipe proven over a base
recipe that moved since, `The base's habitat recipe changed since the recipe the paired work
carries was proven, so the work stays parked while the forge smith rebases its recipe.`; the
side's rerun then starts with that parked work brought back onto the coder's tree and parks it
again with its own (see [Landing the recipe](needs.md#landing-the-recipe)). If the provider didn't land, the consumer stays
parked; once the provider has landed it stays landed, as landings in two repositories aren't
atomic, and the next check after the consumer parks again lands only the consumer.
`PairLandings` remembers each pair's landed sides, and what its running check and landing
were told (a `PairJob`: whether a side was noted parked meanwhile, and whether its landing was
refused for a hold or a halt), by its id only until the pair is over
(`is_pair_over`: `landed`, `given_up` or `escalated`), as its check and landing save it so, are
refused a move because it is, or find it so as it would integrate, or a contract revision
escalates it (`TaskPairs.revise` calls `PairLandings.forget` as it saves the pair escalated, its
given-up sides never parking again), so a long-running orbit keeps nothing for pairs that
stopped moving.

What re-arms a refused landing depends on its reason (`is_mended_by_fix`):

- A hold on merges, a halt or a recipe to rebase needs no fix. When the side's lane is released,
  as the last hold on merges lifts, the session's halt does or its habitat wait clears
  (`WorkLane.release`), and its work may land, it tells the pair again of each paired task
  whose work is parked, while the pair works
  (`WorkspacePairs.note_parked`), so the check runs again and the pair lands. A pair whose
  check and landing still run when it's told so is left as it is, as one job runs per pair;
  the job remembers it, and if its landing was refused for a hold or a halt, however late it
  was told, as while the refusal's notice goes out or before the pair is back at `working`, it
  takes the pair to `integrating` again once it's `working` and runs the check again itself,
  so a release that comes in between isn't lost. The job stops taking notes under the same
  lock as it decides it's done (`PairLandings.moving`), so a release told after that, even
  before the job has quite ended, takes the pair to `integrating` and starts its job itself.
- Any other reason that leaves the side's work parked, such as a conflict on the base or a
  recheck that failed there, gives that side a fix, queued as a failing check's is, worded
  with the reason (`word_landing_fix`): `The paired work didn't land: <reason>`, then asking it
  to fix its work so it lands on the base as it is now. A conflict's fix starts with the
  conflicts left in the tree, as above, so it resolves them. Its verified work parks again, and
  the check runs again.

A side's work that's parked no more by the time its tree is free to land it, as when its
session was switched meanwhile, doesn't land, for `The paired work is no longer parked here, as
its session was switched.`, and isn't moved onto a moved base.

### Failures and restarts

A check or landing that fails on the way, as when git or the store fails, sends the pair back to
`working`, the failure recorded on the `orbit.pair.integration` span each check and landing runs
in, which starts its own trace and carries the pair's id (see
[Spans](../telemetry/spans.md)), and both workspaces get a `Notice`: `The
pair's integration check or landing failed, so the pair works on: <error>`
(`word_pair_job_failed`); a pair that was back at `working` already, as when the store fails to
keep it `integrating` again after a hold or a halt lifted, stays there and is told the same. A
side's work that fails to land stays parked, even once its commits
were brought back onto the tree, and the check runs again by itself, in the same job, after a
backoff of 10 seconds, then 30, then 2 minutes (`PAIR_JOB_RETRY_DELAYS`), once both sides' work
is still parked, or landed. A store or git failure during a retry's own steps, as when the
store can't load the pair after the backoff or keep it `integrating` again, counts as one more
failed try, told and backed off the same way. When the last of those tries fails too, the pair stays `working`
and both workspaces are told so: `The pair's integration check or landing failed 4 times, so the
pair works on; its check runs again once a side's work parks again: <error>`
(`word_pair_job_given_up`); its check runs again once its lane tells the pair it's parked again,
as when the side's lane is released. If the store fails even as that last notice would go
out, the failure is recorded on the span and the job ends, the pair left as it is. A pair that may no longer move back to `working`, as once
it's escalated meanwhile, isn't told and doesn't run again. A cancelled check or landing, as
when orbit closes, ends as it is, its backoff included.

A restart stops every check and landing, so a pair can be saved `integrating`, `ready` or
`landing`, which nothing would move it out of. Once the control plane has opened every
workspace's session, each such pair with a side in a workspace served works again
(`TaskPairs.reopen`, `reopen_pair`), read from the store in those states alone
(`REOPENED_STATES`) and once though both its sides are served, told to both sides, and, as its sides' parked work was
saved with their sessions, its check runs again once both sides' work is parked, or landed: a
side served with no work parked while the other side's is counts as landed, as the provider
that landed before the restart does, so it isn't landed again. A store that can't read the
pairs as the plane starts is recorded on the `orbit.pair.reopen` span reopening them runs in, and
leaves them as they are.

## Peer messages

A peer message (`PeerMessage`) has an `id`, its `pair_id`, the task it's `from_task` and the
one it's `to_task` (each a `TaskRef`), its `kind`, `mail` to the other side or a
`contract_request` to the planner that owns the pair (`PeerMessageKind`), its `text`, and
when it was sent, `sent_at`.
`cut_message` keeps a text within 8 KB in UTF-8 (`MAX_PEER_MESSAGE_BYTES`), cutting a longer one at
a whole character and ending it `[… cut]`. A message waits for its task, not an agent, until
it's marked read.

## Storage

Pairs are kept in the [SQLite store](../storage/sqlite-store.md), in tables migration 22 adds;
migration 23 gives each side's session, of a pair and of a message, a column of its own, and
migration 24 gives each message when it was sent, `sent_at`, and migration 25 indexes each
pair by each side (`task_pairs_provider`, `task_pairs_consumer`) and contracts and messages by
their pair (`contracts_pair`, `peer_messages_pair`), so finding a task's pair and deleting a
workspace's pairs read no other rows, and migration 26 indexes each pair by the workspace that
owns it (`task_pairs_owner`), so finding a workspace's pairs searches the three indexes and
never scans `task_pairs`:
`task_pairs`, one row per pair, each side's workspace and task in columns of their own;
`contracts`, one row per version, keyed by `(id, version)`, its files, services and steps as
JSON; and `peer_messages`, one row per message in the order sent, with a `read` flag. The
store, the `PairStore` port (`SqliteStore` implements it, with `sqlite_pairs`), saves and loads
a pair, finds the pairs with a side in, or owned by, a workspace, in the order first saved,
in the states given (`find_pairs_of_workspace`, which `TaskPairs.reopen` asks for
`REOPENED_STATES`), or in any state, each with its contract's
latest version, none if none is kept, in one query (`find_versioned_pairs_of_workspace`, a
`VersionedPair` each), and
the pair a task is a side of, the first created if there are more (saving a pair again updates
its row in place, so it keeps its place), saves and loads a contract's version, alone or with the pair counting it in one transaction,
and loads its latest, and adds messages, alone or with
the pair counting them in one transaction, lists a task's unread ones in the
order sent and marks them read. A row that isn't a valid record fails to read with
`ReadFailed`, naming it.

A pair belongs to no single workspace, so none of these tables has a `workspace_id` column.
Purging a workspace, as [`orbit db forget`](../storage/forgetting.md) or a server's purge does,
deletes by name, in the same transaction as its other records, every pair it owns or has a side
in, with that pair's contracts and messages; pairs between other workspaces stay.

Pairs go to frontends as `PairChanged`, `ContractChanged` and `PeerMessageSent` (see
[Pairs on the wire](../protocol/pairs.md)).

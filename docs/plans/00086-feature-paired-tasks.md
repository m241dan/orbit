---
type: plan
title: Paired tasks requirements
status: in-progress
date: 2026-12-18
---

# Paired tasks requirements

The requirements for step 10 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code; this record stands without the design. Paired tasks need habitats: everything here runs only with `[habitats] enabled`.

## Goal

When one repository's change can't pass its checks without another's (an API and its client, a schema and its reader), the planner writes a contract, gives one agent per repository a task in its own habitat, lets the two talk only through Orbit, and holds both landings until an integration check runs both habitats together (design decisions 25 and 26). Changes that can pass alone keep splitting into separate tasks, as today.

## Definition of done

With scripted agents and a fake habitat runtime:
- An API task and a client task each pass their own checks, exchange mail through Orbit (a question one way, a reply the other), pass an integration pod where the client's test calls the API on `localhost`, and land provider first.
- With the default `contract_revisions` of 3, the third contract change escalates the pair and stops both agents with their work kept.
- A failing integration step returns a fix turn to both sides and holds both landings.
- Neither container mounts the other repository.

## Proposing a pair

1. The planner gets `propose_paired_task(other_workspace, contract, this_task, other_task)`: `other_workspace` a workspace this `orbit serve` serves (by id or path), `contract` its text, files, services and steps, and each task a title and prompt. `this_task` is the provider when the contract says so; by default the planner's own side provides. It's refused when habitats are off, when the other workspace isn't served or has no open session, or when either side's habitat isn't proven.
2. It adds a draft on each side's board: the planner's own with origin `planner`, the other's with origin `paired`, a new `TaskOrigin` constant. Accepting either draft accepts both and starts the pair; removing either removes both and the pair. Over accepting each side apart: one side can't land without the other.
3. While the pair is a draft, the owner can change its contract with `EditContract(pair_id, text, files, services, steps)`; refused once the pair is working.

## The contract

4. A contract has prose, files (relative path to text, at most 64 files and 256 KB in all), `services` (`workspace`, `command`, `port`, `ready` URL) and `steps` (`workspace`, `command`, `env`). Every change makes a new version, numbered from 1.
5. Each side's `get_task` brief carries the contract's text and says where its files are; the files are mounted read-only at `/work/.orbit-contract/` in both sides' containers, from `<state>/contracts/<contract-id>/<version>/`. Neither agent can change it.

## Mail

6. Paired coders get `send_to_peer(text)`, `check_peer()` and `request_contract_change(change, reason)`. `send_to_peer` stores the message for the other side's task and returns at once; `check_peer` returns and marks read the messages waiting for the caller's task; `request_contract_change` goes to the owning planner, never to the peer. Nothing blocks. Messages are cut at 8 KB. Mail waits for the task, not the agent, so a fix turn or rerun reads it.
7. Every Orbit tool reply to a paired agent ends with one line when mail waits: "<n> peer message(s) waiting: call check_peer." Paired agents' instructions say to check before finishing, and to send interface questions to the planner, not settle them with the peer.
8. Each message is a `PeerMessageSent` event sent to the connections of both workspaces and logged in both sessions.

## Contract changes

9. A `request_contract_change` reaches the owning planner as a message in its conversation, shown to the owner too. The planner answers with `revise_contract(pair_id, text, files, services, steps)`, making a new version; each side is told on its next Orbit tool call, with the diff of its text and files.
10. A project setting `contract_revisions` (default 3, at least 1) counts contract changes after the first version: the change that would reach it escalates the pair instead of being applied, so by default two revisions apply and the third escalates (`is_spent(pair, limit)` is true once `revisions_used + 1 >= limit`). Escalating: both sides' runs end given up with the reason, their work kept as a given-up task's work is today, the pair `escalated`, and a notice in both workspaces asks the owner to decide. No cap on messages; each agent's own turn and fix limits bound a chatty pair.

## Integration

11. When both sides have passed their own verification, their landings wait: a per-task merge hold, reason `pair-integration`, that holds only the paired tasks, never the rest of either workspace. The pair is `integrating`.
12. The integration check runs in a Podman pod with no route out: one fresh container per side from its own slice digest, each with its side's verified tree as an overlay and the contract files read-only, as the mapped user. Services start first, each waited on until its `ready` URL answers 2xx (polled from inside the pod, up to 120 seconds); then the steps run, in order, each in its side's container. It holds one check slot per side and the container memory for both.
13. A failing step (or a service that never gets ready) returns a fix turn to both sides with the failing step's output, worded per side, and the pair goes back to `working`; both landings stay held. A pass makes the pair `ready`, then `landing`: the provider lands first, then the consumer; when the consumer's landing rebases onto a moved base, the integration check runs again before it lands. If the provider's landing fails, nothing lands and the pair goes back to `working`. Landings in two repositories aren't atomic: once the provider has landed, it stays landed.
14. The runner gains `start_pod(specs)` and `stop_pod(pod_id)`, with the same refusals as `start`, and the pod's network is none.

## Events and storage

15. `PairChanged` (pair id, state, both task ids and workspaces, contract version, messages used, revisions used) goes to both workspaces' connections and into both snapshots; `ContractChanged` (pair id, version, diff) likewise. Both are additive within protocol version 6; the TUI and the web app accept and ignore them for now, as for habitat events.
16. Tables `task_pairs`, `contracts` (one row per version) and `peer_messages`, in migration 22. They belong to no single workspace; purging a workspace deletes the pairs either side of which is in it, with their contracts and messages.

## How it will be built

1. Write this record.
2. Add `orbit.agent.domain.pairs` (`TaskPair`, `Contract`, `PeerMessage`, `ServiceSide`, `IntegrationStep`, `is_spent`, `choose_landing_order`), migration 22 and the store's pair methods, `PAIRED_ORIGIN`, `contract_revisions`, and `PairChanged`, `ContractChanged` and `PeerMessageSent`.
3. Add `propose_paired_task`, the paired drafts on both boards, accepting and removing them together, and `EditContract` (`orbit.agent.application.task_pairs`, `TaskPairs`).
4. Give paired coders the contract (brief and mount) and the mail tools, with the mail-waiting line.
5. Add `request_contract_change`, `revise_contract`, versions and escalation.
6. Add the runner's `start_pod` and `stop_pod`.
7. Hold paired landings, run the integration pod, return fix turns, land provider first, and mark this record done.

## Out of scope

- Pairs of more than two repositories; the planner asks the owner how to split them.
- Showing pairs in the TUI and the web app beyond accepting their events.

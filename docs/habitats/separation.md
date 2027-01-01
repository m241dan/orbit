---
type: concept
title: Keeping agent roles apart
description: What is kept from whom among agents, by what each container mounts under the one identity orbit-agent with one login per runtime, a role's conversations its own per workspace, each other run's its own until it ends, the gaps accepted, and the rules later features follow to keep it so.
covers:
  - src/orbit/agent/domain/mounts.py
  - src/orbit/agent/application/turn_containers.py
  - src/orbit/agent/domain/step_images.py
  - src/orbit/agent/application/pod_commands.py
---

# Keeping agent roles apart

No agent can read or change another role's saved conversations, another workspace's, or another
run's. Every
agent turn runs in a fresh container of its own (see [How a turn runs in a container](runs.md)),
so this is done by what is mounted into each container, all under the one identity
`orbit-agent`: a container can't open what isn't mounted. All agents share one login per
runtime (see [An identity's runtime state](identity.md)).

| What | Kept from | How |
| --- | --- | --- |
| Orbit's database, tokens and certificates | Every agent | Never mounted ([How a turn runs in a container](runs.md)) |
| Your real checkout and your own files, except uploads, which the planner reads | Every agent | Never mounted ([A run's mounts](mounts.md)) |
| The commit under review | Reviewers, from writes | Read-only mount, or, for a reviewer whose role's `workspace` is `copy`, a throwaway writable copy at that commit, dropped after the run, so the mirror and the commit are never changed ([A run's mounts](mounts.md)) |
| A role's saved conversations | Every other role and workspace | Mounted only for that role in that workspace, from `<state>/homes/orbit-agent/conversations/<workspace-id>/<role>/<runtime>/` ([Conversation folders](identity.md#conversation-folders)) |
| A task run's conversation | Every other run, role and workspace | Kept in a private folder of its own, `<state>/homes/orbit-agent/runs/<orbit-id>/<workspace-id>/<run-id>/<runtime>/`, apart from every other orbit's runs sharing the state directory, mounted only into that run's containers, so the next task can carry on after a kill, and deleted when the run ends, however it ends, by the same orbit as it starts again, or, for a chat's run its killed process left, such as a read-only chat's, by the next `orbit serve` or lock-holding chat to start once no live process holds it ([Conversation folders](identity.md#conversation-folders)) |
| Your Kiro shell history and conversations | Every agent on Kiro | Left out of the login copy as it's seeded ([Seeding](identity.md#seeding)) |
| The spec folder, which every agent with a writable checkout and every check reads | Every agent, from changes | Orbit's copy, the folder of the commit the task's work starts on, the base or the work waiting to merge beneath it, with the proofs the task carries, mounted read-only over the folder in the agent's container and its check containers, and built afresh from the rebased base for a landing's recheck; the `prover`'s and `experimenter`'s throwaway copies stay writable. Changes reaching it through git are refused at the claim and at the landing, the habitat builder's proposals included ([A run's mounts](mounts.md), [Finding proofs](../reviews/proofs.md#at-the-landing)) |
| A proof's hidden variant, a test of the same case its fix mustn't see | Every agent | Kept in Orbit's store, never written into a checkout, Orbit's copy of the spec folder, a commit, a prompt, a note, a finding or an event; only the container running it gets its files, in a copy of the spec folder bound read-only over the folder there, with no network, no test Podman and none of the run's variables, and a failure tells the coder only that a hidden variant fails ([Finding proofs](../reviews/proofs.md#hidden-variants)) |
| A hidden set's files, its scenarios | Every agent, and the project's setup | Never in git, a plan record, a report, a finding or a prompt, and sent only to the owner's frontend that asks, in reply to its `ShowScenario` with `test`, never logged ([Showing a scenario](../protocol/scenarios.md#showing-a-scenario)); written per step into a workroom of its own and bound read-only only into that step's own sealed container, at `<checkout>/.orbit-hidden`, with no network, no test Podman, none of the run's variables (a scenario's step gets only its seed, `ORBIT_SCENARIO_SEED`, and a project's own hidden set's none) and no lasting writable directory, the set's kept directory included, so nothing a step runs can leave them where the next run's setup would read them, and dropped when the step ends ([Check sets](../verification/check-sets.md#a-hidden-sets-run)) |
| The login, the agent's token and home folder, and the test Podman | An agent's commands | A command's Forge pod gets a check's binds, its checkout, the mirror, the contract and the spec copy, and its run's `/tmp`, never a login, the agent's token or home folder, the test Podman or a hidden test Orbit keeps; what it starts ends with it ([A run's mounts](mounts.md#a-commands-forge-pod)) |

## Accepted

- Every agent can read the shared login, which it needs to run.
- Runs in one workspace share a run network (see [The gateway](gateway.md#networks)); hidden
  checks get none.
- Every run can read every branch and tag of the mirror (see [Mirrors and checkouts](mirrors.md)),
  so hidden files never go in git.
- The old shared folders `claude/projects`, `kiro/sessions` and `kiro/session-index` under
  `<state>/homes/orbit-agent/` are kept for analysis, mounted nowhere and deleted by nothing.
- The Kiro login seeded before this change keeps what it held until the owner clears it.

## Rules for later features

1. A new role needs no identity or login. Its `conversation` setting decides whether it keeps
   conversations for good or only for each run, and they are its own.
2. A file a role may read but not change is kept in Orbit's store, written out by Orbit and
   mounted read-only, in the agent's container and its check containers, as paired tasks do for
   contracts (`ContractMount`, `find_contract_binds` in `orbit.agent.domain.mounts`; see
   [Paired tasks](pairs.md)). If it's mounted outside the working directory, add its folder to
   `HANDED_TARGETS` in `domain/mounts.py`, which lets a role at the `read` or `write` level open
   it; without it Claude Code refuses, though the file is mounted. The mounted copy is for
   reading; verification still takes the file from the store.
3. A file a role may not see is mounted only into the check containers that need it. It never
   goes in git, a plan record, a report, a finding's title or a prompt, since agents can read all
   of those; the lessons writer reads past findings and fix-task prompts with `list_findings` and
   may quote them in a lesson every agent reads (see [The lessons writer](../reviews/lessons.md)).
4. A hidden check's container gets no network (`network="none"`) and no access to the test
   Podman (see [The test Podman](runner.md#the-test-podman)), since the code under test could
   pass on what it sees to another run. A check that needs a network can't be hidden.
5. A new thing to guard adds a row to the table above.

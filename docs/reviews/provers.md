---
type: concept
title: Provers
description: The built-in prover role, which reproduces one review finding in a writable copy at the reviewed commit, its lane, time limit and instructions, and the cannot_prove tool that ends its task.
covers:
  - src/orbit/agent/domain/proving.py
  - src/orbit/agent/external/instructions/prover.md
---

# Provers

A prover reproduces one review [finding](findings.md), the one its task names, so that only a real
bug goes on to be fixed: with a lint rule, when a linter the project already has can catch the
bug, or else with a test that fails on an assertion. Nothing queues a prover yet, so reviews run
as they did; the plan [Proven findings](../plans/00106-feature-proven-findings.md) records what
comes next.

## The role

The `prover` (see [Roles](../configuration/roles.md)) is a review role: its tasks run in the
`review` lane, beside the lens reviewers, and a prover task booked as a review runs at the commit
the review reviewed (see [Reviews orbit queued](booked-reviews.md#the-review-lane)). Its
`workspace` is `copy`, so it works in a throwaway writable copy of the repository at that commit,
dropped when its run ends, and never touches the coder's checkout. It has shell tools and the web,
gets `code-style`, is unverified and never merges, has no conversation, and is stopped after 30
minutes (`timeout_minutes = 30`). Its orbit tools are `get_task`, `report_progress`, `give_up` and
`cannot_prove`, with `read_skill` as every role has. While the prover is the only review role
enabled, there's no review lane, as there are no lenses whose findings it could prove.

Its instructions, `prover.md`, tell it to work alone, to show the bug rather than fix it and to
change nothing it isn't asked to; to ask first whether a linter the project already has could
catch the bug, and otherwise to write a test that fails on an assertion, never one that fails to
import or start; and to call `cannot_prove` when it can't reproduce the finding.

## Saying a finding can't be proven

`cannot_prove(finding, reason)` takes the finding's id, such as `F2`, and why it couldn't be
reproduced. Both are stripped: an empty finding is refused with `Name the finding, such as F2.`,
and an empty reason with `Say why you couldn't prove it.` (`read_cannot_prove` in
`orbit.agent.domain.proving`). Only a role granted the tool may call it; another is told
`Your role (coder) can't use cannot_prove.`

A prover's task ends its own way, the `"proof"` task end, chosen for a role granted
`cannot_prove` but not `complete_task` (a role granted `propose_habitat` without `complete_task`
still ends by proposing). Its brief ends with `If you can't reproduce the finding, call
cannot_prove with its id and the reason; that ends your task.` in place of the coder's sentence
about `complete_task`.

The call is handed to the desk's `cannot_prove` hook with the task's id. Until something sets the
hook, every call is refused with `Orbit isn't taking proofs.` and the task keeps working. A call
before `get_task`, or after the task has finished, is refused as the task's phase says, without
the hook. A refusal from the hook is returned to the prover, which keeps working; an accepted
reply ends the task completed, the reply followed by `End your turn now.`

A prover that exits without calling `cannot_prove` ends as a habitat builder that exits without
proposing does: in error, as an agent that stopped before finishing its task. One that calls
`give_up` ends given up.

---
type: concept
title: Provers
description: The built-in prover role, which reproduces one review finding in a writable copy at the reviewed commit; when provers are queued and the cap on them, what ends one and what that makes of its finding, and the cannot_prove tool.
covers:
  - src/orbit/agent/domain/proving.py
  - src/orbit/agent/external/instructions/prover.md
  - src/orbit/agent/external/triggers/prove-finding.md
  - src/orbit/agent/application/review_lane.py
---

# Provers

A prover reproduces one review [finding](findings.md), the one its task names, so that only a real
bug goes on to be fixed: with a lint rule, when a linter the project already has can catch the
bug, or else with a test that fails on an assertion. Provers run after a review's lenses and
before its merge pass; nothing confirms a proof yet, so a finding a prover reproduces stays
`pending` until its prover ends. The plan
[Proven findings](../plans/00106-feature-proven-findings.md) records what comes next.

## When provers are queued

Once every lens of a commit's or a batch's review has ended, the review lane chooses the findings
to prove (`choose_findings_to_prove` in `orbit.agent.domain.proving`). A finding is provable when
the role that reported it is `provable` (see [A role's fields](../configuration/role-fields.md))
and its kind isn't one of `misplaced_rule`, `duplicate_rule`, `stale_docs` or `weak_test`
(`PROOF_SKIPPED_KINDS`), whose code still behaves, unless it was reported as blocking, which always
goes to a prover; a finding with no kind is provable. The provable findings are taken blocking
first, then in the order they were reported, and the first `proofs_per_review` of them (in
`.orbit/config.toml`, default 10; 0, none) are proved; the rest are past the cap. Super, knowledge,
own and set reviews prove nothing.

For each finding chosen, the lane raises `findings_reported` (see
[Events](../triggers/events.md)), with the finding's id, title, body, lens, severity and kind, the
reviewed commit and the spec folder as variables (see
[Template variables](../triggers/variables.md#a-reported-findings)). The shipped `prove` trigger
(see [The built-in triggers](../triggers/built-in.md)) queues one `prover` task for it from
`prove-finding.md`, which names the finding, the commit, that a test goes in `{spec}/bug-regression/`
and a rule's files in `{spec}/lint/`, and that it calls `cannot_prove` when it can't reproduce it.
The task is booked into the review as one of its provers, for that finding, and marked as
reviewing the review's tasks, as a merge pass is. Its `checks-configured` guard holds it back in a
project with no task checks (see [Guards](../triggers/guards.md)).

If at least one prover was queued, the review is `proving` and its findings are given their proof
states (see [Findings](findings.md#proof)). If none was, because no finding is provable, the
`prove` trigger or the `prover` role is disabled, the guard held it back or the cap is 0, every
finding keeps no proof state and the review raises `reviews_finished` at once, as it did before
provers.

## The role

The `prover` (see [Roles](../configuration/roles.md)) is a review role: its tasks run in the
review lane, beside the lens reviewers, whichever lane that is and whatever the prover's own
`lane` says (see [Lanes](../configuration/lanes.md#the-review-lane)), and a prover task booked as a review runs at the commit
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

## What ends a prover

Once every prover of a `proving` review has ended, however it ended, proving finishes: every
finding still `pending` becomes `unproven`, its note saying how its prover ended
(`word_prover_ending`), and the review raises `reviews_finished`, so the
[merge pass](merge-pass.md) follows the provers:

| The prover | The finding's note |
|---|---|
| called `cannot_prove` | the reason it gave (the finding was made `unproven` then) |
| ended in error, a timeout or a crash included | `The prover's task ended in error: <reason>.` |
| gave up | `The prover gave up: <reason>.` |
| was stopped | `The prover's task was stopped: <reason>.` |
| was taken off the board | `The prover's task was removed.` |
| completed without proving it | `The prover's task ended without proving it.` |

A prover stopped by a runtime's usage limit or an outage hasn't ended: it runs again once the
pause ends, and its finding stays `pending`, the merge pass unqueued, until it does and ends. A
restart that interrupted a prover leaves it stopped (`The prover's task was stopped: Interrupted:
orbit stopped while it ran.`); a review restored `proving` whose provers have
all ended or were interrupted finishes proving as the session opens, and one with provers still to
run waits for them. A review restored `merging` with its merge pass unqueued, because orbit stopped
after proving finished, fans in again and queues the merge pass, never a second round of provers:
its findings keep their proof states and notes.

`choose_review_step` in `orbit.agent.domain.proving` decides what a due review does next, from its
proof choice and provers: queue provers when findings were chosen and it has none yet, finish
proving once its provers have all ended, and otherwise merge. `is_review_due` says when a review is
due: its lenses have all ended, or its provers have.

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

The call is handed to the desk's `cannot_prove` hook with the task's id, which the review lane
answers (`ReviewLane.cannot_prove`); in a workspace with no review lane every call is refused with
`Orbit isn't taking proofs.` and the task keeps working. The lane refuses it with `Only a prover
booked for that finding can say it can't prove it.` unless the task is the prover booked for that
finding, in a review still `proving`, and the finding is still `pending`: a prover of another
finding, a lens, a task of no review, or a second call for a finding already `unproven`, is
refused and changes nothing. Accepted, the finding becomes `unproven` with the reason as its note,
its lens task's findings are published, and the reply is `Recorded: F2 is unproven.` A call
before `get_task`, or after the task has finished, is refused as the task's phase says, without
the hook. A refusal from the hook is returned to the prover, which keeps working; an accepted
reply ends the task completed, the reply followed by `End your turn now.`

A prover that exits without calling `cannot_prove` ends as a habitat builder that exits without
proposing does: in error, as an agent that stopped before finishing its task. One that calls
`give_up` ends given up.

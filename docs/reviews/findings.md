---
type: concept
title: Findings
description: How finding roles report findings against a review, when a review finishes, set reports, and the outcomes each finding is recorded with.
covers:
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/domain/merge_pass.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/application/review_trace.py
---

# Findings

A role granted `report_finding` is a finding role, whose agents report findings rather than filing
tasks, as the shipped lens reviewers do (see [Lens reviews](lens-reviews.md)).
`report_finding(title, body, severity, kind)`, with `severity` `blocking` or `normal`, is taken only from
a task orbit booked into a review (`Only reviews orbit queued itself can report findings.`; see
[Reviews orbit queued](booked-reviews.md)), and records the finding against that review under an id
numbered within it, `F1`, `F2` and so on, with the reporting task's role, its title (kept to one
line), body, severity and kind, and the review task it was reported in; the reply names it
(`Recorded as F3.`).

A finding's `kind` is the kind of mistake behind it, its cause rather than its symptom, one of
`FINDING_KINDS` in `orbit.protocol`: `unhandled_failure` (stuck, leaking or racing after a
failure, restart or cancel), `untested_wiring` (no test that a setting or part is wired in),
`misplaced_rule` (a rule decided outside Domain), `missed_user` (a rule changed and its other users
missed), `stale_docs` (docs left untrue), `weak_test` (a test that can't fail), `duplicate_rule`
(the same rule written twice), `unchecked_input` (an untrusted path, name, git config or tool
argument used unchecked) and `other`. A missing, empty or unknown kind is refused, and nothing is
recorded: `A finding's kind is one of unhandled_failure, untested_wiring, misplaced_rule,
missed_user, stale_docs, weak_test, duplicate_rule, unchecked_input or other, not 'bug'.` A finding
saved before kinds were kept (session format 46 and older) has none.

Only a role with `blocking_findings = true` may report a blocking finding (`Only a role with
blocking_findings = true may report a blocking finding; report it as normal.`), and one lens may
report at most `lens_findings` findings in one review (default 10; the next is refused with `This
review has already reported 10 findings, the most allowed.`).

A background set's findings are always normal: in the set report of a set whose `background` is
`on` or `off` in the workspace's current config, a finding reported as blocking is recorded as
normal rather than refused (`cap_report`, with `find_review_background` and `cap_set_severity` in
`orbit.agent.domain.reviews`), whatever the lens's `blocking_findings`, so the merge pass can't
file its fix as blocking and it never holds merges (see [Set reports](#set-reports)). An ordinary
set's report keeps the severity its lens gave.

## Coders' concerns

A commit or batch review's findings start with its coders' concerns (see
[Lens reviews](lens-reviews.md#what-a-lens-reviewer-reads)): as its group starts
(`start_review_group` in `orbit.agent.domain.reviews`, used wherever `choose_review_group` starts
one), each concern its job carries becomes a finding reported by `coder` (`CONCERN_REPORTER`),
severity `normal`, of no kind, titled the concern's text and reported in the task whose coder
raised it, its body saying it's a concern that task's coder raised as it finished, its claim to
check against the code and not a fact. They're numbered `F1`, `F2`, … before any lens reports, a
lens's findings after them. `coder` isn't a provable role, so a concern is never proved, it's never
blocking, and no lens gives it a verdict in a later round; a fix filed for one lands in a batch
reviewed by the lenses that review every batch, and is recorded `fixed` as any filed finding. A
review that books no group, its lens roles all disabled, drops its concerns with it, and a group
saved before concerns became findings has none.

## Proof

Each finding has a proof state, one of `not_applicable`, `pending`, `proven` or `unproven`
(`PROOF_STATES` in `orbit.protocol`), with the note its prover left, the id of the prover task
proving it, the kind of proof that proved it (`test` or `rule`) and whether it was past
`proofs_per_review`, and each review keeps its prover tasks; a review's stages are `reviewing`, `proving`
and `merging`. A role's `provable` field marks the lenses whose findings a prover reproduces (see
[A role's fields](../configuration/role-fields.md)).

A proof state of none means proving didn't run for the finding, and the review goes from
`reviewing` straight to `merging`, as a review did before provers: so it is for every finding of a
review that queued no prover (see [Provers](provers.md#when-provers-are-queued)), because no
finding was provable, the `prove` trigger or the `prover` role is disabled, the project configures
no task checks, or `proofs_per_review` is 0, and of every super, knowledge, own or set review.
When at least one prover is queued, the review is `proving`, and each of its findings is given a
state at once: `pending` for one a prover is proving, with that prover's task id; `unproven`, with
the note `Past proofs_per_review (10): not proved.`, for a provable finding past the cap, marked as over it, which telemetry counts apart but every
view shows as `unproven`; and
`not_applicable` for every other one, a finding of a lens that isn't provable, or of a kind that
skips the prover. A `pending` finding becomes `unproven` when its prover can't prove it or ends
any other way, its note saying why (see [Provers](provers.md#what-ends-a-prover)). It becomes `proven`
when orbit confirms its prover's proof, its note saying what proved it (see
[Provers](provers.md#attaching-a-proof)). A finding saved before proof states were
kept (session format 48 and older) has none. The merge pass reads each finding's proof state and
note in its prompt, and only a `proven` blocking finding, or one of no proof state, can be filed
as `blocking` (see [The merge pass](merge-pass.md#proof-lines)).

## When a review finishes

Once every finding role's task of a review has ended, however it ended (finished, gave up, failed,
stopped or removed), the review chooses the findings to prove and raises `findings_reported` for
each (see [Provers](provers.md)). If no prover was queued, it raises `reviews_finished` at once;
otherwise once every prover has ended too, however it ended, so the merge pass follows the
provers. It raises `reviews_finished` once (see [Events](../triggers/events.md)): `findings = "some"` if they reported any, else `"none"`, and
`review` saying what it reviewed. A trigger on it, such as a [merge pass](merge-pass.md), queues its
task into the review, so its `suggest_task` files into the review's batch under the same cap, and
the batch keeps filling until those tasks have ended too, or closes at once if none was queued, as a
review that suggested nothing does. A review with no finding role's task raises nothing, and a
disabled lens role's trigger queues nothing, so the review waits only for the tasks queued.

The findings are saved with the session, so a review a restart interrupted fans in once its
remaining tasks end, or as the session opens if they were all interrupted. A review restored while
`proving` finishes proving and raises `reviews_finished` as the session opens if its provers have
all ended or were interrupted, and otherwise waits for those still to run; a review fanned in again
after a restart doesn't queue provers a second time.

## Set reports

A **set report** is a review too: the finding roles' tasks one `set_finished` firing queues are
booked into one review of kind `set`, read in a fresh snapshot of the commit the set ran on, which
fans in as any review does, its merge pass capped by `review_suggestions` and its batch at round 1;
a task of another role queued on `set_finished` is an ordinary task (see
[Check sets](../verification/check-sets.md)). A set report's findings never go to a prover, and a
background set's are recorded normal, so a fix of one is an ordinary task (see
[Background sets](../verification/background-sets.md#reporting-findings)).

## Outcomes

The merge pass records each finding `filed`, `merged`, `dismissed` or, left undecided as it ends,
`unanswered` (see [The merge pass](merge-pass.md)). When a task filed with findings lands, they're
recorded `fixed`, or, if it or a fix of it gives up, `given_up`; one that ends otherwise leaves them
`filed`. A task whose carried proofs already pass at the base ends without landing and records them
`fixed` all the same, with its reason (see [Finding proofs](proofs.md#already-fixed)). A filed
finding whose proof's test the planner removes on a coder's appeal stays `filed`, its proof
retired, and is recorded `fixed` when its fix lands, its lens deciding at the fix's review whether
it's fixed (see [Appeals](appeals.md#answering)). When the batch that fixed a finding is reviewed, the last
round's verdict-only check included, the lens that raised it gives it a verdict with `verify_finding` (see
[Lens reviews](lens-reviews.md#verdicts-on-your-own-findings)): `resolved` records it `verified`,
and `unresolved` records it `reopened`, each with the lens's note as its reason, the reopened one
coming back as a new undecided finding of the batch's review. A finding whose landed proof fails
when it runs again before that review is recorded `reopened` the same way, its reason saying so,
without a lens (see [Finding proofs](proofs.md#after-the-batch-lands)). These lifecycle outcomes are kept
apart from the finding's proof state, which they leave as it was. Each review keeps its findings until the batches they were filed into, its own and a
blocking finding's batch of its own (see [Blocking findings](blocking-findings.md)), have been
reviewed, closed or dropped, and no review still kept gives one of them a verdict, then forgets
them, so the saved session doesn't grow. The outcomes are
counted on spans (see [Task spans](../telemetry/task-spans.md) and
[Review spans](../telemetry/review-spans.md)).

## On the review task that reported them

Findings reach frontends on the review task that reported them, as its `TaskState`'s `findings`
(see [Tasks](../protocol/tasks.md)): each with its id, title, lens, whether it blocks, its outcome,
the task filed for it, a dismissal's reason, its kind and its proof state, a proven one's kind of
proof and an unproven one's reason cut to 200 characters, but not its body, which, with its
proof's note, the store keeps apart and `ShowFinding` sends on request (see
[Finding proofs](proofs.md#whats-kept-of-a-finding-and-shown)). Whenever a finding is reported or
its outcome changes, orbit sets that task's findings through the board, so its `TaskChanged` goes
out, the next `Snapshot` carries them, and they're saved with the task. They stay there once the
review forgets its findings, so frontends keep the history. A finding saved before orbit kept the
task it was reported in (session format 41) shows on no task. An agent granted `list_findings` reads them back,
from every session of the workspace (see [Reading past findings](finding-list.md)).

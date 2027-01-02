---
type: concept
title: The merge pass
description: The reviewer task that checks, groups and files a review's findings under one cap, and must decide every one of them.
covers:
  - src/orbit/agent/domain/merge_pass.py
  - src/orbit/agent/domain/suggestions.py
  - src/orbit/agent/external/triggers/merge-pass.md
  - src/orbit/agent/external/instructions/reviewer.md
  - src/orbit/agent/domain/reviews.py
---

# The merge pass

Once all its lenses have ended (see [Lens reviews](lens-reviews.md)), and every
[prover](provers.md) queued for their findings has ended too, the `merge-pass` trigger queues the
**merge pass**, a `reviewer` task handed every finding of the review and the reviewed
commits' messages, whose bodies are the prompts their coders were given (`merge-pass.md`), but only
if they reported at least one (`when = { findings = "some", review = ["commit", "batch", "set"]
}`): a review whose lenses all came back clean queues no merge pass and files nothing, unless its
coders raised a concern: each concern is a finding of the review reported by `coder` (see
[Findings](findings.md#coders-concerns)), so a review with one gets a merge pass, which must file
or dismiss it as any other finding, even when every lens came back clean. A finding
a batch review's lens reopened with an `unresolved` verdict, `Reopened: <title>`, counts as one
the review reported, so its merge pass is queued even when the lenses reported nothing new (see
[Lens reviews](lens-reviews.md#verdicts-on-your-own-findings)), as does one reopened because its
proof failed again before the review (see [Finding proofs](proofs.md#after-the-batch-lands)).

## Proof lines

The merge pass's prompt gives each finding as its heading (`F1 · bugs-reviewer · blocking: <title>`)
and its body, and, when [provers](provers.md) ran for the review, a line between them with the
finding's proof state: `Proof: proven.` followed by the proof's note, `Proof: unproven.` followed
by the note saying why, or `Proof: not applicable (this lens's findings, or this kind, aren't
proved).`. A finding of no proof state, as every finding of a review proving didn't run for is,
gets no proof line, and is shown exactly as before.

## Checking and filing

The reviewer checks each finding against the code, what the task asked, the tasks queued and the
commits landed since, reading the plan's record and the concepts covering the code a finding
names when the finding touches them, found by searching the concepts' `title:` and `description:`
lines (see [Finding concepts](../planning/plan-records.md#finding-concepts)), and groups related
ones, such as a bug and the test that would have caught it, into one task, keeping each task that changes behaviour as small as it logically can be
(one change that makes sense on its own), ranks them by severity, and files the most severe within the cap with
`suggest_task` (a title, kept to one line, and a prompt in four parts: Where, with the reviewed
task's `Plan:` line, Change, Keep and Done), naming the findings each covers and its severity,
`blocking` only for a blocking finding that holds up and is proven or has no proof line; an
unproven blocking finding it files as `normal` or dismisses, and a not-applicable one it judges by
reading and files as `normal`. It dismisses every other finding with
`dismiss_finding` and a reason (`over the cap`, `covered by task 12`, `doesn't hold: <why>`), as it
must decide every finding before it completes (below). Each task it files is a suggestion of the
review (with the `coder` role's default settings), placed where its trigger's `place` says (see
[Where fixes go](fix-placement.md)), and once the review ends orbit runs them, unless you pressed
`ctrl+s` since your last `ctrl+r`.

A fix that stores something, waits for something, compares with the base branch, reads a file an
agent wrote, or changes a message or who may use a tool gets a case table in its Done, with the
same seven rows the planner gives a task (**Held or stacked**, **Fix chain**, **Base moved**,
**Stopped at a wait**, **Never comes**, **Another user** and **Untrusted text**; see
[How the planner plans](../planning/how-the-planner-plans.md)), each giving the expected result,
or "can't happen, because" and the reason, and the coder writes a test for each expected result.
A fix that does none of these gets none.

It puts all of the review's small findings, those that aren't blocking and whose fix changes no
behaviour (tests, docs, or moving a rule to its right place), into one task, with a Where, Change
and Done entry for each, naming every finding it covers. A test or docs finding about a bug goes
with that bug's task instead, and a blocking finding never goes into the small-fix task. It titles
the small-fix task by the reviewed change or the places its fixes touch, such as "Tidy tests and
docs of <change>", never a generic label such as "Tidy the small fixes": a later review's
suggestion with the same title as an earlier one's would be refused as a repeat (below), and its
small findings dismissed as covered. As with
any task naming several findings, the first is recorded `filed` and the rest `merged` into it, and
when that task lands all of them are recorded `fixed`.

## Deciding every finding

A task a trigger queues on `reviews_finished` is the review's merge pass, and it must decide every
finding its review's lenses reported (see [Findings](findings.md)).
`suggest_task(title, prompt, findings, severity)` files the findings it names by id, at least one,
as one task: the first is recorded `filed` and the rest `merged` into it, each with the new task's
id, and the task's `severity`, `blocking` or `normal` (the default), is kept with it. Each named
finding that is `proven` gives its stored proof the new task's id, so the task, and any fallback
fix of it, carries the proof in its brief (see
[Finding proofs](proofs.md#carried-by-the-fix-task)).
`dismiss_finding(finding, reason)` dismisses one, with a reason, which is required (`Dismissed
F2.`).

A merge pass's suggestion naming no finding is refused, as is one naming an id that isn't one of
its review's undecided findings (`F9 isn't an undecided finding of this review.`), and so is one
filed as `blocking` when none of the findings it names is blocking (`File as blocking only when a
blocking finding is among findings.`), or when some are but none of them is `proven` or of no
proof state (`File as blocking only when a proven blocking finding is among findings; file an
unproven one as normal or dismiss it.`); a finding decided once isn't decided again (`F1 is already
filed.`, or `dismissed`, and so on), and a suggestion refused for any reason, a repeated title or
the cap included, decides nothing. `complete_task` from a merge pass is refused while any finding
is undecided (`Decide every finding first: F2, F5 have no outcome. File them with suggest_task or
dismiss them with dismiss_finding.`), and the findings it leaves undecided as it ends otherwise, by
giving up, failing, being stopped or removed, are recorded `unanswered`.

A review task that isn't a merge pass, such as a project's own single reviewer (see
[Reviewing your own way](own-review.md)), suggests with a title and prompt as before: naming
findings is refused (`Only a merge pass files findings; suggest the task without them.`), as is
`dismiss_finding` (`Only a merge pass can dismiss findings.`), and so is a `blocking` severity.

A task the merge pass files as `blocking` holds merges until its fix is reviewed (see
[Blocking findings](blocking-findings.md)).

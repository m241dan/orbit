---
type: concept
title: Review spans
description: The orbit.review span of each review the review lane runs, a reviewer's, a lens's, a prover's or a merge pass's, with its counts and cost.
covers:
  - src/orbit/agent/application/review_trace.py
  - src/orbit/tracing/names.py
---

# Review spans

## `orbit.review`

One span for each review the review lane runs, a reviewer's or a super review lens's, each
finding role's (a lens's) task booked into a review that runs there, and each prover's task
proving a finding (see [Provers](../reviews/provers.md)), from when it starts until
it's followed up: its batch's review queued, if that's due, or the work lane asked to run its
suggestions. Each starts its own trace: it's a root span, linked to what queued it (see
[How traces connect](traces.md)). The span is current while the review runs and is followed up; the reviewer's
`orbit.agent.process` span is its child.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.workspace.id` | string | The workspace's id (`unregistered` for one no store registers). |
| `orbit.session.id` | string | The id of the session open as the review started. |
| `orbit.role` | string | The review's role: `reviewer`, or a lens's role, such as `bugs-reviewer`, or `drift-reviewer` for a lens of a super review. |
| `orbit.lens` | string | For a lens's task, its role, such as `bugs-reviewer`; absent for any other review. |
| `orbit.trigger` | string | Who queued the review, its origin: the trigger that queued it, by name, `review` or `super-review` for those of orbit's shipped triggers and a project's trigger, such as a `commits` one, for its own; or `manual` or `planner`. |
| `gen_ai.request.model` | string | The model the review's agent is launched with; absent when the task names none (the CLI's default). |
| `orbit.review.commits` | int | How many commits the review reads: 1 for a commit's own review or a super review (of the codebase at one commit), the batch's for a batch's review. |
| `orbit.review.round` | int | The round of the work reviewed: 0 for a commit of the user's or the planner's task, and for a super review; one more for each round of review-suggested work. |
| `orbit.review.batch` | string | The batch the review's suggestions join, such as `batch-2`. |
| `orbit.review.cap` | int | The most suggestions the review may make. |
| `orbit.review.suggestions` | int | How many of the review's suggestions were queued as tasks. |
| `orbit.review.refused` | int | How many were refused: over the cap, repeating a task or an earlier suggestion, once the review's batch was closed, or made by a review the user queued, which can't suggest. |
| `orbit.review.findings` | int | For a lens's task, how many findings it reported (`report_finding`); absent for any other review. |
| `orbit.findings.filed` | int | For a merge pass, a task queued on `reviews_finished`, how many of its review's findings stood `filed` as it ended; absent for any other review. |
| `orbit.findings.merged` | int | For a merge pass, how many stood `merged` into another finding's task. |
| `orbit.findings.dismissed` | int | For a merge pass, how many stood `dismissed`. |
| `orbit.findings.unanswered` | int | For a merge pass, how many it left undecided as it ended, recorded `unanswered`. |
| `orbit.turn_memory.minutes`, `orbit.turn_memory.held_mb`, `orbit.turn_memory.highest_anon_mb`, `orbit.turn_memory.highest_swap_mb`, `orbit.turn_memory.times_at_limit`, `orbit.turn_memory.killed` | double, int, string | The memory the review's agent turn used, set as its container is removed, the last turn's when a run was restarted after a kill for memory (see [Spans](spans.md)); `held_mb` is absent for no limit, and all are absent when the runner's figures couldn't be read. |
| `orbit.proof.lens` | string | For a prover's task, the lens that raised the finding it proves, such as `bugs-reviewer`; absent for any other review. |
| `orbit.proof.finding_kind` | string | For a prover's task, its finding's kind, such as `unhandled_failure`; absent when the finding has none. |
| `orbit.proof.kind` | string | For a prover's task whose finding it proved, the kind of proof Orbit confirmed: `test` or `rule`; absent while it isn't proven. |
| `orbit.proof.ending` | string | For a prover's task, how its finding stood as it ended: `proven`, or `unproven` (it said it can't, or ended without proving it). |
| `orbit.proofs.<lens>.proven_test` | int | For a merge pass of a review that proved findings, how many of that lens's findings, such as `orbit.proofs.bugs-reviewer.proven_test`'s, a test proved; absent for a review that proved none. |
| `orbit.proofs.<lens>.proven_rule` | int | For that merge pass, how many of the lens's findings a lint rule proved. |
| `orbit.proofs.<lens>.unproven` | int | How many of them its prover couldn't prove, or had no prover queued. |
| `orbit.proofs.<lens>.not_applicable` | int | How many weren't to be proved: of a lens that isn't `provable`, or of a skipped kind. |
| `orbit.proofs.<lens>.over_cap` | int | How many were past `proofs_per_review`, left unproven. |
| `gen_ai.usage.input_tokens` | int | Input tokens over every turn of the review's agent. |
| `gen_ai.usage.output_tokens` | int | Output tokens over those turns. |
| `gen_ai.usage.cache_creation.input_tokens` | int | Input tokens written to the cache over those turns. |
| `gen_ai.usage.cache_read.input_tokens` | int | Input tokens read from the cache over those turns. |
| `orbit.cost.usd` | double | What those turns cost, in US dollars. |
| `orbit.cost.credits` | double | What those turns cost in credits, for a runtime that charges in them, such as Kiro; absent when they cost none. |

A review the user queued, rather than orbit, reviews no particular commits: it has no
`orbit.review.commits`, `orbit.review.round`, `orbit.review.batch` or `orbit.review.cap`. The
findings' counts carry no finding's title, body or reason. The
usage is the task list's as the span ends; a review removed from it by then has none.

A prover's span carries its finding's lens and kind and its proof's kind, never the finding's
title or body, the proof's files, its command or output, or the prover's note. Each lens of a
review that proved findings has all five of its `orbit.proofs.<lens>.*` counts on the merge pass's
span, as its `orbit.findings.*` are. Each finding keeps the kind of proof that proved it and
whether it was over the cap, saved with the session, so the counts and a prover's
`orbit.proof.kind` and `orbit.proof.ending` hold across a stop or a restart: a prover run again
after attaching its proof, as after a usage pause, ends its new span `proven`. Only a finding
proven in a session saved before format 52, which kept neither, counts as neither `proven_test`
nor `proven_rule`, and one over the cap then counts as `unproven`.

A review that ends in error, or whose run breaks on a bug, has the span's error status with its
reason as the message, and an `exception` event with that message.

Events:

| Event | Attributes | Meaning |
| --- | --- | --- |
| `orbit.task.gave_up` | | The review's agent gave up. |
| `orbit.task.spec_appeal_answered` | `appeal`, `orbit.appeal.kind` (string: `behaviour` or `repair`), `orbit.appeal.verdict` (string: `keep`, `change` or `remove`), `orbit.appeal.answered_by` (string: `planner` or `prover`), `orbit.appeal.lens` (string) | An appeal of a spec test was answered, recorded on the span current as it's answered: a prover's confirmed repair under its task's review span, a planner's `keep` or `remove` under its turn, and a `change` once its repair is confirmed; `orbit.appeal.lens` is the lens that raised the finding whose proof holds the test, empty when that isn't known, so appeals and answers can be counted by lens and verdict (see [Appeals](../reviews/appeals.md)). |
| `exception` | `exception.type`, `exception.message` | The review ended in error. |

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.

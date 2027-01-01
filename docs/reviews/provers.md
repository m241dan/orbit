---
type: concept
title: Provers
description: The built-in prover role, which reproduces one review finding in a writable copy at the reviewed commit; when provers are queued and the cap on them, how orbit confirms a proof attached with attach_proof and why it refuses one, what ends a prover and what that makes of its finding, the cannot_prove tool, and repairing an appealed spec test with repair_proof or passing it to the planner with refer_appeal.
covers:
  - src/orbit/agent/domain/proving.py
  - src/orbit/agent/application/proof_runs.py
  - src/orbit/agent/external/instructions/prover.md
  - src/orbit/agent/external/triggers/prove-finding.md
  - src/orbit/agent/external/skills/prove-finding/SKILL.md
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/application/appeal_repairs.py
  - src/orbit/agent/domain/repairs.py
---

# Provers

A prover reproduces one review [finding](findings.md), the one its task names, so that only a real
bug goes on to be fixed: with a lint rule, when a linter the project already has can catch the
bug, or else with a test that fails on an assertion. Provers run after a review's lenses and
before its merge pass. Orbit, not the prover, confirms each proof: it runs the proof itself at the
reviewed commit before the finding counts as `proven`. The plan
[Proven findings](../plans/00106-feature-proven-findings.md) records what comes next.

## When provers are queued

Once every lens of a commit's or a batch's review has ended, the review lane chooses the findings
to prove (`choose_findings_to_prove` in `orbit.agent.domain.proving`). A finding is provable when
the role that reported it is `provable` (see [A role's fields](../configuration/role-fields.md))
and its kind isn't one of `misplaced_rule`, `duplicate_rule`, `stale_docs` or `weak_test`
(`PROOF_SKIPPED_KINDS`), whose code still behaves, unless it was reported as blocking, which always
goes to a prover; a finding with no kind is provable. The provable findings are taken blocking
first, then in the order they were reported, and the first `proofs_per_review` of them (in
`.orbit/config.toml`, default 10; 0, none) are proved; the rest are past the cap. A finding whose
proof state is decided already, such as one a lens reopened with its proof state (see
[Lens reviews](lens-reviews.md#verdicts-on-your-own-findings)), is left out of the choice and keeps
that state. Super, knowledge, own and set reviews prove nothing.

For each finding chosen, the lane raises `findings_reported` (see
[Events](../triggers/events.md)), with the finding's id, title, body, lens, severity and kind, the
reviewed commit and the spec folder as variables (see
[Template variables](../triggers/variables.md#a-reported-findings)). The shipped `prove` trigger
(see [The built-in triggers](../triggers/built-in.md)) queues one `prover` task for it from
`prove-finding.md`, which names the finding, the commit, that a test goes in `{spec}/bug-regression/`
and a rule's files in `{spec}/lint/`, with its `flag.<ext>` and `accept.<ext>` examples, that it
attaches its proof with `attach_proof`, which orbit runs at the commit, and that it calls
`cannot_prove` when it can't reproduce it.
The task is booked into the review as one of its provers, for that finding, and marked as
reviewing the review's tasks, as a merge pass is. As it's booked, its task's `proves` names the
finding, a `ProvedFinding` of the lens task that reported it and the finding's id
(`link_proved_finding`), so a frontend tells which finding a prover works on without reading its
title (see [Tasks](../protocol/tasks.md)). Its `checks-configured` guard holds it back in a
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
gets `code-style` and `prove-finding`, is unverified and never merges, has no conversation, and is
stopped after 30 minutes (`timeout_minutes = 30`). Its orbit tools are `get_task`,
`report_progress`, `give_up`, `attach_proof`, `cannot_prove`, `repair_proof` and `refer_appeal`,
with `read_skill` as every role has; a prover proving a finding is granted the first five, and one
repairing an appeal `get_task`, `report_progress`, `give_up` and the last two (see
[Repairing an appeal](#repairing-an-appeal)). While the prover is the only review role
enabled, there's no review lane, as there are no lenses whose findings it could prove.

Its instructions, `prover.md`, tell it to work alone, to show the bug rather than fix it and to
change nothing it isn't asked to; to ask first whether a linter the project already has could
catch the bug, and otherwise to write a test that fails on an assertion, never one that fails to
import or start; to attach its proof with `attach_proof`, saying what orbit runs and checks; and
to call `cannot_prove` when it can't reproduce the finding. Both tell it, when something outside
the files it may change blocks a repair or a proof, such as another spec test that fails to
collect or a change the coder's work doesn't have yet, to call `give_up` straight away naming
what blocks it, rather than wait for it to change. The `prove-finding` skill says how: a
rule from a linter the project already has first, its settings in the spec folder's `lint/`
folder, its command ignoring suppression comments and skipping the folder's examples over the
project while still checking a path given to it, with its two examples; a test instead when the
rule would flag more than ten other places or correct code it can't be narrowed from, written to
pass on the buggy behaviour first and then inverted so it fails for the right reason, and run
through the project's quick checks before it's attached; one finding, one rule or test; and a
missing linter suggested in the note, never added.

## What ends a prover

Once every prover of a `proving` review has ended, however it ended, proving finishes: every
finding still `pending` becomes `unproven`, its note saying how its prover ended
(`word_prover_ending`), and the review raises `reviews_finished`, so the
[merge pass](merge-pass.md) follows the provers:

| The prover | The finding's note |
|---|---|
| had a proof confirmed | the finding was made `proven` then, with the proof's note |
| called `cannot_prove` | the reason it gave (the finding was made `unproven` then) |
| ended in error, a timeout or a crash included | `The prover's task ended in error: <reason>.` |
| gave up | `The prover gave up: <reason>.` |
| was stopped | `The prover's task was stopped: <reason>.` |
| was taken off the board | `The prover's task was removed.` |
| completed without proving it | `The prover's task ended without proving it.` |

Each note is saved with the finding's body in the store's `finding_details` as it's set, so it
outlasts the review, and an unproven finding's task shows it as its `proof_reason`, cut to 200
characters, a proven one's what proved it as its `proof_kind` (see
[Finding proofs](proofs.md#whats-kept-of-a-finding-and-shown)).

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

Each prover's task is traced on an `orbit.review` span with its finding's lens and kind, the kind
of proof Orbit confirmed and how it ended, and the merge pass's span counts the review's findings
by lens and how proving left them, `count_proofs` in `orbit.agent.domain.proving` counting them
(see [Review spans](../telemetry/review-spans.md)).

## Attaching a proof

`attach_proof(finding, kind, files, command, place, note, folder_command, hidden)` hands orbit a proof of the finding
named by its id: its `kind`, `test` or `rule`; the new `files` it adds, by their paths from the
repository's root; its `command`, a list of arguments run from the root; for a rule, the `place`,
the path it must flag; an optional `note` for the merge pass; and, only when orbit asks for it,
`folder_command`, the command that runs every proof in the kind's subfolder of the spec folder
(see [Finding proofs](proofs.md#the-marker)); and, for a test only and optional, `hidden`, the
files of a hidden variant of the same case, a boundary or a paraphrase, which orbit runs with the
proof's command in place of the proof's files and keeps from every agent (see
[Finding proofs](proofs.md#hidden-variants)). `read_proof_attachment` in
`orbit.agent.domain.proving` refuses, saying why, an empty finding, another kind, no files or
files that aren't a list of strings, a file that isn't a relative path inside the repository
(absolute, with `..`, `.`, an empty part or a backslash), more than 20 files (`MAX_PROOF_FILES`),
an empty command or one with an argument that isn't a string, a rule without a place, or one
outside the repository, and a test with one, a `folder_command` that is given but isn't a
non-empty list of strings, a rule given `hidden` (`A rule has no hidden variant; leave hidden
out.`), a `hidden` that isn't a non-empty list of strings, and a variant's file that isn't a
relative path inside the repository or would take the proof's and its variant's files past 20.
The cap counts every name given, a file named twice twice; repeats are dropped only in the stored
proof (`dict.fromkeys`), so 21 names with one repeated are refused.

The call is handed to the desk's `attach_proof` hook with the task's id and the root of the
prover's copy, which the review lane answers (`ReviewLane.attach_proof`); in a workspace with no
review lane, or none of orbit's checkouts, it's refused with `Orbit isn't taking proofs.` While
orbit confirms a proof the task is verifying, so a second `attach_proof`, or `cannot_prove`, is
refused with `Orbit is already verifying your work; wait for that reply.`; a refusal puts it back
to working, and a cancelled call too. The lane refuses with `Only a prover booked for that
finding can attach a proof of it, while it's pending.` unless the task is the prover booked for
the finding, in a review still `proving`, and the finding is still `pending`: another finding's
prover, a lens, a task of no review, or a call after its proof was confirmed, changes nothing.

Then orbit confirms it (`ProofRuns` in `orbit.agent.application.proof_runs`), first from the
files git tracks at the reviewed commit alone: `refuse_proof_paths` refuses a file outside the
kind's folder of the spec folder (see [Finding proofs](proofs.md#the-spec-folder)),
`<spec>/bug-regression/` for a test and `<spec>/lint/` for a rule, so never the marker
`<spec>/orbit.toml` nor a directory such as `node_modules`; a file the reviewed commit already
tracks; a rule's files without exactly one example named `flag.<ext>` and one named
`accept.<ext>`; and a rule whose place is one of its own files, or isn't a file the reviewed
commit tracks, each saying why and that `place names the project file your rule must flag.` A
hidden variant's files are held to the same folder and to being new, and none may be one of the
proof's own (`<path> is one of your proof's own files; a hidden variant's files are its own.`).
Against the session's other proofs, of which only the file paths of the confirmed and landed
ones (the store's `list_kept_proof_paths`) and the commands they offer (`list_offered_commands`)
are read, and the marker at the reviewed commit,
in the spec folder listed there and read as Orbit's copy reads it (`read_folder_marker`, below):
`refuse_proof_reuse` refuses a file, a variant's included, another confirmed or landed proof
already has, with `<path> is
another proof's; pick another name.`, and `refuse_folder_command` refuses a proof without
`folder_command` while nothing runs its subfolder (`No command runs <spec>/bug-regression/ yet,
so give folder_command: …`) and one with it while that marker or another proof gives a
command for it (`The spec folder already runs bug-regression with <command>; leave folder_command
out.`); a session whose proofs can't be read refuses the proof with `Orbit couldn't read the
session's other proofs: <error>` (`word_prover_proofs_unread`), recorded on the span. Only
an attachment whose paths pass is read from the copy, so naming a directory full of untracked
files is refused before git lists any of them. Of the copy's changed and untracked files, orbit then reads only the
proof's own, compared through the mirror (`Checkouts.read_files`): git lists only those paths,
taken literally and leaving out any that is a directory in the copy, such as
`<spec>/bug-regression/node_modules`, which is then refused as not among the copy's new files
without git listing what's under it; each file's size is checked on disk before it's read and none is read past
256 KB in all, the variant's counted with the proof's, so other files in the copy, however large, binary or odd, are neither listed nor
read, and files past the cap are refused with the size wording below without being read whole.
Git failing to read either, or one of the proof's files that isn't a regular file of the copy's
own or UTF-8 text, refuses with `Git failed reading your proof:` and its message. `check_proof`
then refuses a file that isn't among the copy's changes and files of more than 256 KB in all
(`MAX_PROOF_BYTES`), through `pick_copy_files`, the rule a scenario's files are read by too, its
size refusal (`word_copy_size`) naming the proof: `Your proof's files hold <size>, over the 262 KB
a proof may hold.`, and goes on, for a rule, to its command:
`refuse_rule_command` refuses a rule's command that runs Ruff without
`--ignore-noqa`, or ESLint without `--no-inline-config`, so a suppression comment can't hide the
bug, and a rule's folder command the same way.

The proof's command never runs in the prover's copy: orbit makes a fresh checkout of the reviewed
commit named `proof-<task id>`, writes only the proof's files into it, holds its containers'
memory and then one check slot from the project's setup, if it has one, to the last run, and drops the checkout however the runs end,
a refusal, a failed setup or a cancelled call included. The runs ask for that memory as the
prover's task, the id its turn container holds its own limit under, so they borrow it rather than
waiting behind it (see [Taking turns](../tasks/taking-turns.md#containers-memory-limits)). Each run is a step in a container of the
habitat, as a named set's run is (see [Check sets](../verification/check-sets.md)), without
`ORBIT_CHANGED_SINCE`, and a step the system killed runs again. A setup that fails refuses the
proof with its output, and a workspace whose steps are refused, such as one with no habitat
ready, refuses it with why.

A test runs three times (`TEST_RUNS`), and `check_test_runs` confirms it only when every run
failed on an assertion; else it refuses with the first failing run's reason:

| A run | The refusal |
|---|---|
| passed, as every run did | `The test passed at <commit>, so it doesn't show the bug.` |
| passed, where another failed | `The test passed on run <n> of 3: it's flaky.` |
| was killed | `The test was killed.` |
| couldn't start | `The test couldn't start:` and its output |
| failed with output holding a marker that no test body ran | `The test failed before any test body ran: <marker>.` |
| exited with a status other than its runner's for failing tests | `The test exited with status <n>, not <runner>'s status for failing tests.` |

The markers, matched case-insensitively, are `error collecting`, `ImportError`,
`ModuleNotFoundError`, `SyntaxError`, `no tests ran`, `collected 0 items`, `no test files found`,
`Failed to load`, `Cannot find module` and `could not compile` (`NOTHING_RAN_MARKERS`). When the
output holds pytest's collection errors, lines such as `ERROR collecting <path>` and their
`___ ERROR collecting <path> ___` headers, the refusal names those files in place of the marker,
as `error collecting <path>, <path>`: each once, in order, five at most and then `and <n> more`,
each path cleaned of control characters, trailing underscores and surrounding spaces, and cut
to 200 characters (`find_collection_errors`, read in time linear in the output); a line naming
no path is skipped, and no other output goes in. Repairs
and new proofs both word it this way, through `check_test_ran` and `check_test_runs`. The runner
is the first of the command's words, by its last path part, that the table knows: `pytest`,
`vitest`, `jest`, `npm` and `go` fail tests with status 1, and `cargo` with 101
(`TESTS_FAILED_STATUSES`); any other program may fail with any status but 0.

A rule runs once over the project, once with the flag example's path appended and once with the
accept example's, and `check_rule_runs` confirms it only when the run over the project failed
with output naming the place as a whole path (`is_path_named`: as it is, after `./`, or after the
checkout's root and `/`, the path the steps ran in, which the checkout is mounted at inside their
containers too, with no path character, a word character, `.`, `/` or `-`, just before or after
that, so `api.py` isn't named by `tests/test_api.py:3:1:` or `src/api.pyi:1:1:`, nor `src/api.py`
by `/other/src/api.py`, while `src/api.py` is by `src/api.py:3:1:` at the start of a line or after
whitespace, a quote or `:`, by flake8's `./src/api.py:3:1:` and by ESLint's
`/…/proof-<task id>/src/api.py`), the flag example's failed and the accept example's passed; else
it refuses saying which: `The rule passed over the project, so it doesn't flag <place>.`, `The
rule failed over the project without naming <place>.`, `The rule passed its flag example, which
it must flag.`, `The rule flagged its accept example, which it must pass.`, or that a run was
killed or couldn't run.

A given folder command runs once more in the same checkout, after the proof's own runs, as the
step `Proof run of the folder command`, and only a proof that passed its own runs is judged by
it: `refuse_folder_run` requires it to fail as the proof does, for a test as `check_test_runs`
judges one run, for a rule failing and naming the place, and refuses otherwise with `Your
folder_command doesn't fail as your proof does:` and the reason, so a command that passes on the
proof, or runs no test, is refused.

A hidden variant runs only once the proof and its folder command pass: three times, in a fresh
checkout of its own at the reviewed commit named `hidden-<task id>`, after the project's setup,
holding its containers' memory, borrowed from the prover's turn as the proof's runs borrow it, and
then one check slot, with none of the proof's files and the variant's files never written into
it; each run is a container sealed as verification seals the variant's (see
[Finding proofs](proofs.md#hidden-variants)), with no network, no test Podman and none of the
run's variables, the variant's copy of the spec folder bound read-only over the folder there
alone. The copy is written once, after the setup, for all three runs and a killed run's retry, and
dropped however the runs end (`ProofRuns.run_variant`, `StepImages.enter_variant`). `check_test_runs` judges the three runs as the proof's, and a refusal
says it's the variant's: `Your hidden variant doesn't fail as your proof must:` and the reason, so
a variant that passes at the reviewed commit is refused with `… The test passed at <commit>, so it
doesn't show the bug.` A variant whose copy of the folder can't be written is refused with why.

A refused proof is answered with its reason, the finding stays `pending`, and the prover may fix
it and attach again until its time limit. A confirmed one is saved to the store (`ProofStore.keep`, see
[Finding proofs](proofs.md)), with the session, the review's batch, the finding, the reviewed
commit, its kind, files with their text, command, place, note, folder command, failing output
and its hidden variant's files, if any; then, if the
finding still waits for that prover, it becomes `proven`, keeping its proof's kind, with the note
`word_proof_note` writes,
`Proved by a test: <command>.` or `Proved by a lint rule flagging <place>: <command>.`, the end of
the failing output and `The prover's note: <note>` when it left one, nothing of a hidden variant,
and its lens task's findings
are published. The reply, `Orbit confirmed your proof: F2 is proven. End your turn now.`, ends the
task completed. A finding that stopped waiting for the prover while its proof ran is refused as
above and nothing is saved. A store that fails to save the proof halts the session as any failed
write does (see [Storage failures](../storage/storage-failures.md)), and the prover is told
`Orbit confirmed your proof but couldn't store it; the session halted.`, its finding still
`pending`; nothing is saved while the session is halted.

## Saying a finding can't be proven

`cannot_prove(finding, reason)` takes the finding's id, such as `F2`, and why it couldn't be
reproduced. Both are stripped: an empty finding is refused with `Name the finding, such as F2.`,
and an empty reason with `Say why you couldn't prove it.` (`read_cannot_prove` in
`orbit.agent.domain.proving`). Only a role granted the tool may call it; another is told
`Your role (coder) can't use cannot_prove.`

A prover's task ends its own way, the `"proof"` task end, chosen for a role granted
`attach_proof`, `cannot_prove`, `repair_proof` or `refer_appeal` but not `complete_task` (a role
granted `propose_habitat` without `complete_task` still ends by proposing). Its brief ends with `When your proof is ready, call
attach_proof; orbit runs it at the reviewed commit and replies, and the task is done once a proof
is confirmed. If you can't reproduce the finding, call cannot_prove with its id and the reason.`
in place of the coder's sentence about `complete_task`.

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

A prover that exits without a confirmed proof or calling `cannot_prove` ends as a habitat builder
that exits without proposing does: in error, as an agent that stopped before finishing its task. One that calls
`give_up` ends given up.

## Repairing an appeal

A coder that appeals a spec test as `repair`, and a planner that answers an appeal `change`, queue
a prover task of their own to repair the test (see [Appeals](appeals.md)): origin `appeal`, first
on the board, in the review lane but booked into no review. Its prompt (`word_repair_prompt`, in
`orbit.agent.domain.appeals`) names the appeal, the appealing task, the test, its text in Orbit's
copy of the spec folder, the coder's reason and, for `change`, the planner's note, and says it may
edit only that test, or for a rule only that rule's files in the `lint/` folder
(`list_repair_files`): the carried rule proof's files, or for a file of the base's `lint/` folder
no proof holds, every file the base tracks beside it, when they hold a `flag.<ext>` and an
`accept.<ext>` example (`list_folder_rule_files`). Its brief ends with `When the test is repaired, call repair_proof; orbit
confirms the new version and replies, and the task is done once it's confirmed. If the repair
would change what the test means, call refer_appeal with the appeal and why.`, and it's granted
`repair_proof` and `refer_appeal` in place of `attach_proof` and `cannot_prove`; a call to
`attach_proof` or `cannot_prove` is refused with `You repair an appeal, not a finding: hand your
repair in with repair_proof, or pass the appeal to the planner with refer_appeal.`, and a finding's
prover calling `repair_proof` or `refer_appeal` with `Only a prover repairing an appeal can call
repair_proof or refer_appeal.`

The review lane runs it through `AppealRepairs` (in `orbit.agent.application.appeal_repairs`), not
in its role's workspace at the base. A `repair` appeal queues its task while the appealing coder's
run is still going, so the run first waits for that run to end (`is_appealing_run_going`), and no
prover starts meanwhile; then Orbit commits the appealing coder's kept changes, everything it wrote
before its run ended, its tree's `HEAD` with every change in it, untracked files included, to a
ref of its own, `refs/orbit/appeals/<id>`, through an index of its own, leaving the coder's tree,
index and branch as they were (`CoderTree.save_work`), and fetches it into the mirror. Before it
saves, Orbit deletes every ref under `refs/orbit/appeals/` that keeps work for no appeal waiting
on a repair (`Appeals.drop_stale_work`, `find_stale_work_refs`), such as those an earlier session
left, whose ids a new session hands out again from A1. Once the appeal no longer waits on its
repair, agreed, referred to the planner or its task ended without an answer or removed, Orbit
deletes its ref from your repository and the mirror (`CoderTree.drop_work`), after the appeal's
answer is saved, so git failing to delete it is recorded on the span and loses nothing; the
stale-ref sweep deletes it before the next repair. A repair stopped by a usage limit keeps its
appeal waiting, and saves its ref again when it runs again. The prover works in a
writable `copy` checkout at that commit, Orbit's copy of the spec folder for the coder's task, its
carried proofs and agreed changes, written into it. A run that finds its appeal no longer waiting
on it ends at once, completed, with `Nothing to repair: the appeal no longer waits for this task's
repair.`

`repair_proof(appeal, files, note, hidden)` takes the appeal's id, the files the prover edited, by their
paths from the repository's root, at most 20, and a note, which may not be empty
(`read_repair_request`, in `orbit.agent.domain.repairs`). It's refused unless the task repairs that
appeal and the appealing task is still on the board (`refuse_repair`), for a file other than
the appealed test's (`refuse_repair_files`), and for one the copy didn't change, read from the copy
as a proof's files are, at most 256 KB in all (`check_repair_texts`). Orbit then confirms the new
version in a fresh checkout named `repair-<task>`, never in the prover's copy, its runs holding
their containers' memory, borrowed from the repairing prover's turn, and then one check slot, by what the test is
(`choose_repair_subject`), judged against the same copy of the spec folder the prover was given,
built at the commit Orbit kept by one rule (`read_base_spec_copy`, `build_spec_folder_copy`): its
files, and each subfolder's command from the marker at that commit and the session's and carried
proofs. The test is the proof among the coder's task's that holds it, run by its own command; or
else a test of the folder, run by its subfolder's command, refused with `Nothing runs the spec
folder's <subfolder> folder, so Orbit can't confirm a repair of <test>.` when none does; or else
a rule of the spec folder's `lint/` folder, refused for a file without both examples beside it
with `No flag.<ext> and accept.<ext> examples sit beside <test> in the lint folder, so Orbit can't
confirm a repair of it.` A base rule is never run by the marker's `[lint]` command, which runs
every rule over the project, so its examples wouldn't test the appealed rule alone: it's run by
the command of the newest of the session's rule proofs, landed or confirmed, whose files hold it
(`find_rule_command`, over the session's proofs holding the test, the store's
`list_path_proofs`, never every proof the session holds), as a carried rule proof is run by its own, and refused when none does, with
`No rule proof of this session holds <test>, so Orbit knows no command running only that rule,
and the lint folder's command runs every rule over the project; Orbit can't confirm a repair of
it.` (`word_no_rule_command`). When the store fails listing the session's proofs holding it, such a repair
is refused with `Orbit couldn't read the session's proofs, so it doesn't know the command running
only this rule and can't confirm your repair now; try repair_proof again: <error>`
(`word_repair_proofs_unread`), the failure recorded on the span, and nothing runs; a repair of a
test a carried proof holds, or of a test of the folder, doesn't need them and is judged as ever,
and the copy it's judged against holds the commands the session's proofs offer, read on their
own, or the task's own proofs' alone when those can't be read:

- a test whose proof hasn't landed yet, `confirmed`, must still fail on an assertion three times
  at its reviewed commit, judged as a proof's runs are (`check_test_runs`), with the proof's files
  and the edited ones written;
- a test already in the folder must, run once on the coder's work, at the commit Orbit kept, pass
  or fail on an assertion (`check_test_ran`), never fail before a test body runs, exit with a
  status other than its runner's for failing tests, be killed or fail to start;
- a rule must still fail on its flag example and pass on its accept example
  (`check_rule_examples`), its command run with each example's path appended, at the reviewed
  commit while its proof hasn't landed and on the coder's work, at the commit Orbit kept, once it
  has or when it's in the base's `lint/` folder.

Every run on the coder's work, the test's, the rule's and a hidden variant's, holds the repairs
already agreed for the appealing task and the tasks it fixes (`Appeals.collect_agreed`, read once
per confirmation) beneath the repaired test's own files, whose new texts win on the same path
(`choose_run_files`, `lay_over_agreed`), so the old version of a test whose repair is agreed
doesn't break the folder's command there. Runs at the reviewed commit hold the test as it was
reviewed, without them: they run only the proof's own command, before any of the coder's work.

When a carried proof holding the test has a hidden variant, the repair task's prompt says so
(`find_repair_scope`, `word_repair_prompt`), with nothing of the variant, and asks for a new one.
`repair_proof` then takes an optional `hidden`, the files of a new variant of the same case, in
the form `attach_proof` takes them: beside the repaired test, in `bug-regression/`, under new
names, a non-empty list of repository paths. It's refused as a new proof's variant is
(`refuse_repair_variant`, `refuse_variant_paths`): for a rule (`A rule has no hidden variant;
leave hidden out.`), for a test no proof holds (`No proof holds <test>, so it has no hidden
variant; leave hidden out.`), for a file that isn't new at the commit Orbit kept, isn't in
`bug-regression/`, is one of the proof's own or another proof's, or isn't among the copy's
changes, the repaired test's files, the proof's with the edited ones over them, and the variant's
counted in the same 20 files and 256 KB, as a new proof's are (`pick_variant_files`). Once the
repaired test confirms, the variant runs as the test did (`ProofRuns.check_variant`,
`check_variant_ran`), in a fresh checkout named `hidden-<task>`, sealed as a proof's variant runs:
three times at the reviewed commit, failing on an assertion each time, for a proof not yet landed;
once on the coder's work, at the commit Orbit kept, with the repaired files written, passing or
failing on an assertion, for a test already in the folder, a refusal there saying `Your hidden
variant doesn't pass or fail on an assertion on the coder's work, as a repaired test there must:`
and why. Once both are confirmed, the new variant replaces the proof's old one in the store
(`choose_variant_change`, `Appeals.agree_repair`, the store's `set_proof_hidden`), before the
appeal is answered, so a restart keeps it. A repair given no `hidden` drops the old variant as it's
agreed, and the repaired test stands without one. The stored variant changes only so, as a repair
is agreed: a variant refused, for any reason, the session's proofs unread or its runs unstarted
among them, refuses the repair and leaves the old variant as it was, its reason followed by `Your
repair isn't agreed, and the test keeps its old hidden variant; fix the variant, or leave hidden
out to drop it, and try again.` when there was one (`word_variant_refusal`). The prover may hand
the repair in again, and a repair never agreed, referred and kept by the planner, or its task
cancelled, leaves the old variant stored. When the store can't change the variant, the repair is
refused with `Orbit couldn't change the test's hidden variant; try repair_proof again: <error>`
(`word_variant_unsaved`) and isn't agreed. No variant, old or new, reaches the coder: the agreed
change holds only the repaired test's files.

A refused repair is answered with why, and the prover may hand one in again. A confirmed one is
the appeal's agreed change (see [Appeals](appeals.md#repairs)), and the reply is `Orbit confirmed
your repair of <test>: appeal <id> is answered, and task <task> carries on.`, which ends the task.

`refer_appeal(appeal, reason)` passes a `repair` appeal whose repair would change what the test
means to the planner: refused as `repair_proof` is for another appeal, and with `The planner asked
for this change on appeal <id>; make it and call repair_proof, or give up.` for a `change` the
planner asked for. Accepted, it ends the task completed, the appeal open again for
`answer_appeal`.

A repair task that ends any other way, giving up, in error, stopped, or exiting without an answer,
or that's taken off the board, passes the appeal it still repairs to the planner too, open again,
its message saying `The prover's repair ended without an answer: <reason>.`, the reason being the
first line of the task's ending detail, else its ending reason, or `The task was removed.`
(`word_repair_ending`). One stopped by a runtime's usage limit hasn't ended, and runs again with its appeal still waiting on it.

---
type: concept
title: Finding proofs
description: What a stored proof of a review finding holds, how the store keeps proofs per workspace, how a proof follows its finding into the fix task and its fallbacks, and starts a hidden scenario there, how a fix whose proofs already pass closes with no coder, how the spec folder proofs go in is named, its orbit.toml marker and folder commands, the Spec lint and Spec tests steps that run them, hidden variants and their sealed runs, the check that a fix's new tests fail before it, Orbit's copy of it mounted read-only, how a fix's proofs land with it in the folder, and how they run again before its batch's review.
covers:
  - src/orbit/agent/domain/proofs.py
  - src/orbit/agent/application/proof_runs.py
  - src/orbit/agent/application/fails_before.py
  - src/orbit/agent/domain/fails_before.py
  - src/orbit/agent/application/carried_proofs.py
  - src/orbit/agent/domain/spec_folder.py
  - src/orbit/agent/domain/changed_files.py
  - src/orbit/agent/application/spec_change.py
  - src/orbit/agent/application/spec_steps.py
  - src/orbit/agent/external/sqlite_proofs.py
  - src/orbit/agent/domain/finding_details.py
  - src/orbit/agent/application/finding_details.py
  - src/orbit/agent/external/sqlite_finding_details.py
  - src/orbit/agent/external/spec_copy_files.py
  - src/orbit/agent/application/container_steps.py
  - src/orbit/execution/pending.py
---

# Finding proofs

A proof shows a review [finding](findings.md) is real: a failing test, or a lint rule that flags
the code the finding names. Orbit saves one when it confirms a prover's proof (see
[Provers](provers.md#attaching-a-proof)), and the task filed to fix its finding carries it (below,
[Carried by the fix task](#carried-by-the-fix-task)), and its agent reads it in Orbit's copy of
the spec folder, mounted read-only (below, [Orbit's copy](#orbits-copy)). Before its coder
starts, Orbit runs the proofs at the base, and a fix whose proofs all pass there closes with no
coder (below, [Already fixed](#already-fixed)). Verification refuses a
claim that changes the folder, through its files or through git, and runs the carried proofs
before the task checks (below, [Verifying a claim](#verifying-a-claim)), then checks that the
fix's own new tests fail before it (below,
[New tests fail before the fix](#new-tests-fail-before-the-fix)), and every task's
verification runs the marker's folder commands as `Spec lint` and `Spec tests`, first (below,
[Spec lint and Spec tests](#spec-lint-and-spec-tests)), and the landing refuses
such a change again before it reaches the base (below, [At the landing](#at-the-landing)), and
Orbit writes the proofs into the folder so they're committed with the fix (below,
[Landing with the fix](#landing-with-the-fix)), and runs them again before the batch's review,
reopening a finding whose proof fails (below, [After the batch lands](#after-the-batch-lands)); the
rest of fixing follows in later steps of the plan
[Proven findings](../plans/00106-feature-proven-findings.md).

## What a proof holds

A `Proof` (`orbit.agent.domain.proofs`) names the session, the `batch` that reviewed it (its id,
such as `batch-55`, kept in the store's `review` column), the finding (its id, such as `F2`) and
the reviewed commit it was made at, and holds:

- `kind`: `test` or `rule`.
- `files`: the proof's files, each path from the repository root to its text.
- `command`: the command that runs it, as an argument list.
- `place`: for a rule, the path it must flag; none for a test.
- `note`: the prover's note.
- `output`: the end of the failing output.
- `at`: when it was confirmed, by the workflow's clock; the store keeps it as given, in UTC.
- `state`: `confirmed` when saved, then `landed` once its fix lands, or `retired` once an appeal
  removes its test (see [Appeals](appeals.md#answering)), when no task carries it any more.
- `task`: the id of the task filed to fix its finding; none until the merge pass files one.
- `folder_command`: the command the prover gave to run every proof in its kind's subfolder, when
  Orbit asked for one (see [The marker](#the-marker)); none otherwise.
- `hidden`: for a test, the files of its hidden variant, each path from the repository root to
  its text; empty for a proof without one (see [Hidden variants](#hidden-variants)).

## Where proofs are kept

Proofs live in the `finding_proofs` table of the [SQLite store](../storage/sqlite-store.md), not
in the session record, since they outlive the review that made them. Each row belongs to one
workspace, which numbers its proofs from 1, after the highest it ever gave (kept in the
`proof_counters` table), apart from every other workspace's, so a deleted proof's id is never
given again. The session store's `save_proof`, `load_proof`, `list_kept_proof_paths` (the file
paths of a session's `confirmed` and `landed` proofs, oldest proof first, read without the files'
text or anything else of the proofs), `list_path_proofs` (a session's proofs, whatever their
state, holding a file at the path given, oldest first), `list_offered_commands` (the `OfferedCommand` each of a session's `confirmed` and
`landed` proofs gives, its id, kind, state and folder command, oldest first, read without the
proofs' files, output or hidden variants), `list_newest_proofs` (the newest of a session's
proofs, whatever its state, of each `(batch, finding)` pair given, oldest first, found by SQL on
the batch and finding; nothing for a pair without one), `set_proof_state`, `set_proof_hidden` (a proof's hidden variant replaced, or dropped when given
none), `give_proofs_task` (in one write, a session's `confirmed`
proofs of the findings a `ProofFiling` names in one `batch` given its task, returning how many) and
`list_task_proofs` (a session's proofs whose task is one of those given and whose state is
`confirmed` or `landed`, oldest first) read and write only their own workspace's rows: another
workspace's proof isn't loaded, listed or changed. A row whose JSON or values aren't a valid
proof fails to read, naming the proof. A hidden variant's files are kept in the row's nullable
`hidden` column, as JSON, empty for a proof without one. Deleting a session deletes its proofs
in the same transaction as its record, tasks and event log, leaving other sessions' proofs alone.
[Purging](../serving/purging.md) or
[forgetting](../storage/forgetting.md) a workspace deletes its proofs with its other records.

## What's kept of a finding and shown

A review forgets its findings' bodies and proofs' notes once it's over, so the store keeps them
apart, in the `finding_details` table: one row per finding, by workspace, session, the lens review
task that reported it and its id, holding the review's batch, the finding's body and its proof's
note (`FindingDetail`, in `orbit.agent.domain.finding_details`). The review lane saves them
through `FindingDetails` (in `orbit.agent.application.finding_details`) each time it shows its
findings on their tasks: the details of its groups' findings that changed
since the last save, with those a failed save left pending (`list_pending_details`), in one
`save_finding_details` write, so a lens's
report saves its new finding, and a note set as a finding is proven, made unproven, put past
`proofs_per_review`, left with no prover or left pending as its prover ends saves that note. A save
that fails adds an `orbit.findings.details_unsaved` event to the span current and changes nothing
else: the review carries on, and the next save tries those details again, even once their
batch's group is pruned, a newer detail of the same finding taking the pending one's place.
Deleting a session
deletes its details with its proofs, and purging or forgetting a workspace deletes them too.

On its task, a proven finding's `FindingState` says what proved it, `proof_kind` `test` or `rule`,
and an unproven one why, `proof_reason`, its note cut to 200 characters; a finding still pending,
not applicable or not proved has neither. `ShowFinding(task_id, finding)` asks for the rest, and
is answered with `FindingShown` to the connection that asked alone, never logged, as
`ShowScenario` is (see [Tasks on the wire](../protocol/tasks.md#showing-a-finding)): the body, the
note, and from `finding_proofs` the newest proof of that review's finding, its kind, files,
command, failing output, state and path, its place in the spec folder (`find_proof_path`: the
folder its files share, or its one file), read by `load_finding` in one keyed read. A proof's
hidden variant is never shown, only that there is one, `hidden_variant`: the read asks only
whether the row's `hidden` column is set, never its files. A finding the store keeps no details of
is refused `invalid`, `No finding <id> of task <task_id>.`, and a read that fails is refused
`internal`, `Orbit couldn't read finding <id> of task <task_id>: <error>`. A read-only view of a
saved session is answered with that session's finding.

## Carried by the fix task

When a [merge pass](merge-pass.md#deciding-every-finding) files a task naming findings, the
session's `confirmed` proofs of that review's named findings that are `proven` are given the new
task's id in one keyed store write (`ProofStore.give_task`, through `give_proofs_task`); proofs of
other reviews or findings, and retired or landed ones, are left alone. An unproven finding's task
gets nothing, and nothing is written while the session is halted. A store failure halts the
session as a failed proof save does (`FailedWrite.PROOFS`, see
[Storage failures](../storage/storage-failures.md)); the task stays filed, carrying no proof
until storage is resumed. Resuming, before the halt lifts and work starts again, gives every
`proven` finding's proofs that the review lane's groups record as filed to a task that task
(`ProofStore.give_proven_filings`, retried through `ReviewLane.make_proof_retry`), through the same write and
within a carry, writing even though the session is halted; when the write still fails, the resume
is refused naming the finding proofs, and the halt stays.

The write follows the task onto the board, so a task could otherwise be read before it: the
merge pass opens a carry (`ProofStore.open_carry`, over `orbit.execution`'s `PendingWrites`) before
adding the task, names the task as it's added, and closes the carry once the write has ended,
however it ended. Saving, giving and carrying proofs is one workflow, `ProofStore` in
`orbit.agent.application.carried_proofs`, beside the reader `read_carried_proofs`, built from
the store, the halt, the clock, the session and the carries alone (`ProofStoreSite`), while
`ProofRuns` only confirms and runs proofs; a workspace with no proof runs has no `ProofStore`
either. Reading a task's carried proofs (`read_carried_proofs`, for `get_task` and
the run's spec copy) first waits for the open carries naming any task up its chain, so its brief
never misses them. And as Orbit may stop between saving the session with the task filed and the
write, a restored review lane, before any interrupted review settles or work starts, gives every
`proven` finding's proofs that the session records as `filed` or `merged` to a task that task
(`find_proven_filings`, `ProofStore.give_filed`), through the same reconcile; the finding's record
owns which task fixes it, and its proofs follow.

Once `ProofStore.give_task` has given a newly filed task its proofs, it tells the filing to
`ProofStoreSite.given`, which the host wires to `ProofScenarios.hear_given`: a confirmed test
proof, in a session that already holds a scenario that isn't retired, queues one
`scenario-writer` task to start a hidden scenario from its finding, with different values from
the proof's, and never with its hidden variant (see [Hidden
scenarios](../verification/scenarios.md#from-a-proof)). A rule proof starts nothing, and nor do
the re-gives on resuming or restoring.

A task carries its own proofs and those of every task it fixes, up its `fixes` chain
(`list_fixed_chain`, the one walk up a chain of fixes, which stops at a task it has seen or
can't find), so a fallback fix task
carries the same proofs as the task it took over. `read_carried_proofs`, the one reader the desk
and the appeals are given (`CarriedProofs`), waits for any open carry naming those tasks, then
reads them with `list_task_proofs` through `read_session_proofs`: when they can't be read, it
returns `ProofsUnread` worded `Orbit couldn't read the proofs task <id> carries: <error>`
(`word_carried_proofs_unread`), recorded as an error on the span current (see
[Spans](../telemetry/spans.md)); each caller says what that means. The desk's
`collect_carried_proofs`, which runs, checks and briefs use, takes the task as carrying none, as
do the appeals' other reads; an appeal's `remove` answer
raises the read's failure instead, so the appeal stays open rather than removing a test it
couldn't see the proofs of (see [Appeals](appeals.md#answering)).

`get_task` of a task that carries proofs adds, after the task's prompt:

```text
This task carries proofs that must pass before it lands; Orbit runs them and they're read-only:
- F1 (test): spec/bug-regression/test_parse.py, run with uv run pytest spec/bug-regression/test_parse.py
- F2 (rule): spec/lint/no_eval.yml, spec/lint/flag.py, spec/lint/accept.py, run with semgrep --config spec/lint/no_eval.yml, flagging src/app.py
```

one line per proof, naming its finding, kind, files and command, and for a rule its place
(`word_carried_proofs`); its note and output never appear. A task carrying none gets the brief it
always did.

## The spec folder

A project's spec folder, at its top level, for its proofs, is named by `find_spec_folder`:
`spec`, unless the project tracks files under `spec/` without Orbit's marker `spec/orbit.toml`,
when it's `orbit-spec`; the folder `[spec] folder` names in `.orbit/config.toml` wins over both
(see [`.orbit/config.toml`](../configuration/project-config.md#the-spec-folder)), for the
prover's `{spec}`, `ProofRuns.confirm` and the runs' copies alike. Within it, `build_kind_folder`
puts tests in `bug-regression/` and rules in `lint/`. Application asks which folder it is at a
commit through one helper, `read_spec_folder` in `orbit.agent.application.spec_change`, which lists
the candidates git tracks there and returns a `SpecFolderAt` of the folder and the listed paths,
raising `TreeFailed` when git can't list; the fails-before check, the spec steps' marker read, the
runs' and the landing's copies, the claim's guard, `read_spec_change`, an appeal's base copy,
`ProofRuns.confirm` and the review lane's prover `{spec}` all use it. `ProofRuns.confirm` still
lists every file git tracks at the reviewed commit, but only to check a proof's paths are new; the
review lane falls back to `find_spec_folder` of nothing, the configured or default folder, when
git can't list.

## The marker

`orbit.toml` at the top of the spec folder is Orbit's marker: TOML with a table per subfolder
holding the command that runs every proof in it, such as `[bug-regression] command = ["uv",
"run", "pytest", "spec/bug-regression"]` and `[lint] command = [...]`, under a comment line
saying the folder is Orbit's. `read_spec_commands` (in `orbit.agent.domain.spec_folder`) reads it
into `SpecCommands`, or says why it can't: TOML that doesn't parse, or a table holding anything but
`command`, a non-empty list of strings; `write_spec_marker` writes one. Each subfolder's command
is given once, by the prover of the first proof of its kind: `attach_proof`'s `folder_command`
is required while neither the reviewed commit's marker nor a confirmed or landed proof of the session gives a
command for the proof's subfolder (`find_spec_commands`), and refused while one does (see
[Provers](provers.md#attaching-a-proof)). Orbit runs them itself in every task's verification
(below, [Spec lint and Spec tests](#spec-lint-and-spec-tests)), and the project's CI runs them
too; Orbit edits no CI
file of the project, and tells you of each command a landing adds (see
[Landing with the fix](#landing-with-the-fix)).

## Orbit's copy

Every run with a writable checkout, but for the `prover`'s and the `experimenter`'s throwaway
copies, gets Orbit's copy of the spec folder mounted read-only over the folder in its checkout,
when the commit it starts from has the folder or its task carries proofs: that commit's files
under the folder (`is_spec_path`), copied as git tracks them, bytes, executables and symlinks alike,
with each carried proof's files over them, and Orbit's marker when a carried proof brings a
subfolder that commit's marker lacks: that marker with a table added for each, holding the
command `find_spec_commands` knows for it from the session's proofs and the carried ones
(`find_copy_commands`), as the landing writes it (below, [Landing with the fix](#landing-with-the-fix)), or a new marker when the
base has none (`build_spec_copy`, `find_base_files`); a base marker that doesn't read is kept as
it is. A run's copy and the copy the landing writes are both built by `read_base_spec_copy`
(in `orbit.agent.application.spec_change`), which reads the base's files of the folder when it
tracks any and takes the marker among them only when git holds it as a file whose bytes are UTF-8
(`find_tracked_marker`), so both carry the same marker text. Every other reader of a commit's
marker takes it by that same rule, through `read_folder_marker` (or `read_commit_marker`, which
first lists the spec folder at the commit) beside it, reading only the marker's bytes and kind
(`TreeFiles.read_tracked`): the spec steps, a proof's folder-command check, the landing's notice
of added commands and `read_spec_change`'s base text of the marker, which the allowed copy of
`refuse_spec_change` is built from. So a marker git holds as a symlink, or whose bytes aren't
UTF-8, is no marker to all of them alike: the copy gets Orbit's fresh marker, the spec steps
publish no notice of it, and the landing allows that fresh marker. Last come the changes the task's appeals agreed, a test removed on appeal left out and one changed on appeal holding its new text (see
[Appeals](appeals.md#agreed-changes)). The folder commands the session's proofs offer are read through the desk's `session_commands`
only for a task carrying proofs; when they can't be read, the copy's marker has the carried proofs' commands alone, and the
run's span records `word_spec_copy_proofs_unread`. Its
check containers bind it too, so verification and `run_check` run the proofs and the folder's
files as Orbit keeps them, whatever the agent left in its checkout; the recheck after a rebase
binds a copy built the same way from the base the work was rebased onto.
The commit a run's copy starts from is the one its own work starts on, not the base's tip: in the
coder's checkout, the commit Orbit vouches for once it's caught up, the tip of any [work waiting
to merge](../verification/merge-holds.md#work-waits-while-merges-are-held) beneath the task or
else the base's, never a commit an agent made itself on top in a run that didn't land, so a
proof's files or an appeal's agreed change the waiting work committed come with that work to the
tasks stacked on it, and leave with it when it's set aside; in a checkout of its own, the commit
it's made at (see [A run's mounts](../habitats/mounts.md)).
A checkout without the folder gets an empty one for the copy to sit on, and when the base tracks
nothing under the folder, git there ignores it, whatever it holds
(see [A run's mounts](../habitats/mounts.md#making-them)).

## Verifying a claim

Verification of every claim, and of an agent that exits without one, in a project whose base
has the spec folder or whose task carries proofs (Domain's `choose_guarded_folder`, which
names the folder so guarded, or none), first reads the work's files under the folder
as they stand in the tree Orbit writes of the work (see
[When verification is skipped](../verification/steps.md#when-verification-is-skipped)), committed
or not, so a change made through git counts as one made to the files. Each path under the folder
that differs from the tree the task started from (for a fix, the tree its chain started from, as
step picking has it, so a fix can't pass by keeping the spec change it was queued to undo: for a
fallback fix the start of the task it fixes, for a pair's fix of parked work the commit its lane
brought that work back onto, the tree's head as the fix started, before the parked commits were
replayed on it, so what the base gained since the work parked isn't the fix's, and for a fix of
either the same; whether the folder is guarded is decided at that
tree too, so a fix can't keep its fixed task's deletion of every spec file either) must hold the base's text or Orbit's copy's,
built as the landing writes it, its marker's commands known from the session's proofs too, so a
fix keeping the marker its fixed task's landing committed goes on,
and a file either has may not be deleted, but for one an appeal of the task removed, which may be
deleted or keep the base's text; a test an appeal changed may hold its agreed text, as Orbit's copy
does (`refuse_spec_work`, in
`orbit.agent.domain.spec_folder`, comparing texts without the whitespace at their ends). A path
git lists as changed but that neither the work's tree nor the base's has, such as a name that
isn't UTF-8 and so is listed with a replaced character, is refused too, rather than taken for a
deletion. The first that doesn't hold, in path order, is refused with:

```text
spec/bug-regression/test_x.py is in the spec folder, which only Orbit changes; undo your change to it. If a spec test stands in your way, appeal it with appeal_spec.
```

A change to the `[spec]` table of `.orbit/config.toml` is refused with `The [spec] setting in
.orbit/config.toml is Orbit's; undo your change to it.` (`refuse_spec_setting`), as is
adding one to a base whose file doesn't parse; other changes to the file go on. A file the work
leaves unparsable is refused naming its TOML error, such as `.orbit/config.toml isn't valid TOML:
Illegal character '\n' (at line 4, column 22). Fix its syntax.` (`word_config_syntax_refusal`),
whether or not the base has a `[spec]` table. These refusals of the setting apply whether or not
the folder is guarded, as at the landing, and come after the folder's: the claim, the landing and
a habitat proposal all build one `SpecChange` with `read_spec_change` (in
`orbit.agent.application.spec_change`) and ask Domain's `refuse_spec_change` (below,
[At the landing](#at-the-landing)), the claim and the landing through `judge_spec_change`
beside it, which reads the session's proofs, through a reader each caller words its own failure
in, only when the change has spec work and proofs are carried, and a habitat proposal directly,
with no proofs. The folder commands the session's proofs offer are read, through the
verifier's `session_commands` (the desk's), only for a claim carrying proofs whose work changed a
path under a folder the spec folder may be; when they can't be read, the claim is refused with `Orbit couldn't read the
session's proofs to check the spec folder against the marker it writes, so it couldn't judge the
work; claim again: <error>` (`word_claim_proofs_unread`). The refusal comes before any check runs, as the failed step
`Spec folder`, and goes back to the same agent as a failed check does, counting as a fix
attempt (see [Fixing failed checks](../verification/fixes.md)). Verification reads the trees
through the `OpenTreeFiles` port, which the CLI wires to `open_workspace_files` (in
`orbit.agent.external.workspace`), and reads the work's and the base's spec files and
`.orbit/config.toml` with its `read_blobs`, as the landing does, so a path the work replaced with
something that isn't a file, such as a submodule, counts as deleted and is refused as a deletion,
or as a config without a `[spec]` table; when git can't list the paths the work changed, the check
fails with `TreeFailed` rather than letting the change through. A fix whose chain's start Orbit
no longer knows, as after a restart, which forgets the starts it recorded, is compared from the
base commit its work sits on (`CoderTree.find_work_base`) instead, and whether its folder is guarded
from its own start: a change to the folder that the
base hasn't is refused as any other, as the landing would refuse it, at the cost of also refusing
a fix whose work is missing a spec file the base gained since. Only without a coder tree to ask,
the check fails with `TreeFailed` for such a fix, in a project whose folder is guarded at its own
start; without a guarded folder, such a fix goes on unjudged, its changes unknown.

A fix whose chain's start Orbit knows runs in the coder's kept checkout, which holds the chain's
commits caught up with the base, rebased onto it after a landing's recheck failed or when the fix
starts; what the base gained since the start, such as a spec file another task's proof landed or
a change to `[spec]`, is in its work but isn't the chain's. So such a fix is compared from the
base commit its work sits on (`CoderTree.find_work_base`: the latest commit the checkout's `HEAD`
shares with the base branch, the one it caught up to, not the base's tip, which may have moved
on while the fix ran), and only on the paths its work changed since its chain's start too
(`find_chain_changes`): the base's spec changes it keeps go on, the chain's own are refused, one
it undoes back to the base goes on, and a spec file or `[spec]` change the base gained after the
checkout caught up, or a second edit to a spec file it had brought in, isn't taken for the fix's
change; a fix that edits such a file itself is still refused. A path the work puts back to the text the chain's
start had is no change since that start, so it goes on even where the base changed it. Without a
coder tree, there's no rebase, and such a fix is compared from its chain's start alone.

Domain's `choose_spec_trees` (in `orbit.agent.domain.spec_folder`) makes these choices, from the
claim's trees and the base commit its work sits on, which the verifier asks the coder tree for
first (none without a coder tree): the tree to decide the guard at and the pair of trees to
compare, as `SpecTrees` for a task that fixes nothing, a fix compared from its chain's start alone
or a fix whose start is lost compared from that base commit, `SpecFixTrees` for a fix whose
chain's start and base commit are known, with the pair from its start that limits the paths
judged, or `SpecUnstarted` for a fix knowing neither, which fails the check with `TreeFailed`.

Then each carried proof runs once, as a step named `Proof <finding> of <review>` with the
proof's command (`build_proof_steps`, in `orbit.agent.domain.proofs`), in the work's checkout
with Orbit's copy mounted, holding the verification's check slot, before the spec steps and the
task checks; a
rule's command runs over the whole project. A failing proof goes back to the agent with its
output, as a failed step does. A task that carries proofs is verified even when it changed no
files or no task check is picked for its changes, and reuses none of its earlier passes (see
[Reused steps](../verification/steps.md#reused-steps)). The recheck after a rebase runs the
proofs the landed tasks carry again, before the spec steps and the task checks, with the copy
built from the new base, but reads no spec folder of its own. `run_check` doesn't run proofs.
A proof with a hidden variant is followed by the variant's own step (below,
[Hidden variants](#hidden-variants)), here, in the recheck and as the fix task starts.

### Hidden variants

A prover may give a test proof a hidden variant: a test of the same case, a boundary or a
paraphrase, so a fix can't pass by handling only the proof's own input (see
[Provers](provers.md#attaching-a-proof)). Orbit keeps its files in the store and nowhere an agent
reads: never in a checkout, Orbit's copy of the spec folder, a commit, a prompt, a brief, the
proof's note, a report, a notice, a finding, `list_findings`, an event or a span. Wherever the
proof runs, the variant runs right after it, as a step named `Hidden variant of <finding>` with
the proof's command (`build_proof_steps`; `list_hidden_variants` finds each variant by its step's
name), in a container of its own (`StepImages.add_variants`): the work's checkout, as the other
steps mount it, and a copy of the spec folder those steps see, Orbit's copy or the checkout's own,
with the proof's files left out and the variant's put in, bound read-only over the folder in that
container alone (`SpecCopies.write_variant`, `build_variant_image`). The container is sealed: no
network, no [test Podman](../habitats/runner.md#the-test-podman), none of the run's variables and
none of the image's writable binds, whose files would outlast the run, so a case that needs a network can't have a variant. The copy is dropped however the run ends.

Nothing of the variant's run reaches the agent: a pass passes, a failure says only `A hidden
variant of <finding>'s proof fails: your fix may only handle the proof's own case.`, with no
output, and a kill is a kill (`hide_variant_outcome`); a copy Orbit couldn't write fails the step
unstarted, saying only that it couldn't prepare the variant. A variant never lands: the landing
writes only the proof's own files into the folder.

When a prover repairs an appealed test a proof holds, the variant doesn't stay in its old form:
a new variant handed in with the repair, confirmed as the repaired test is, replaces it in the
store, the old one deleted (`set_proof_hidden`); a repair with no new variant drops it, and the
proof runs with no variant from then on. Either happens only as the repair is agreed: a variant
Orbit refuses refuses the repair, and the old one stays stored (see
[Provers](provers.md#repairing-an-appeal)).

### New tests fail before the fix

Once its proofs pass, and before the spec steps and the task checks, a task that carries proofs
has its own new tests run on the code before its change (`FailsBefore`, in
`orbit.agent.application.fails_before`, which the verifier calls as `fails_before`). The files
its work added since the commit its own work starts on, tracked in its tree and not in that
commit's (`list_added_paths`), not those it changed or deleted, that match an entry of [`[[verification.test_paths]]`](../verification/steps.md#test-files) and
lie outside the spec folder, are grouped by the first entry they match (`list_new_tests`, in
`orbit.agent.domain.fails_before`). That commit is the one Orbit vouched for in the coder tree as
the task's run there started, the tip of the work waiting to merge or else the base's, a commit an
agent made itself in an earlier run that didn't land counting as the task's own (`RunPlace.start`,
recorded as `WorkLane.find_work_start`), recorded once per run, so every claim of the run, its
in-session fixes included, uses it, however the base branch moves meanwhile; parked work a pair's
fix restores goes on top of it, and counts as the fix's own. While merges are held, a task's
tree starts on top of the work waiting to merge (see
[Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)): the test files
that work added aren't the fix's own, and the code before the fix includes it. A landing that
moves the work records where its own work starts now, before its recheck (`Rechecks.move_start`):
after a rebase, the commit just beneath the task's own commits, counted before the rebase
(`find_own_start`, in `orbit.agent.domain.merge_holds`), which is the new base, or the tip of the
waiting work rebased onto it; after the work beneath is set aside and the task's own is replayed
alone, the base it was replayed onto. A task with no run recorded in the tree uses the base commit
its work sits on (`CoderTree.find_work_base`), which is the same commit when no work waits beneath
it, and so does one whose recorded start is no longer beneath the work's `HEAD`, or is beneath
that base, which has moved past it; a start that is the work's `HEAD`, with nothing committed on
it, is used without asking for the base (`WorkFiles.is_ancestor` tells, in the work's
repository). They alone are written over that commit in a fresh checkout
(`fails-before-<task>`, dropped however the runs end), and after the project's setup each entry's
command runs once with its files appended, as a step named
`New tests before the fix: <command>` (`ProofRuns.run_held`), within the check slot the
verification holds and from the image it holds for the task's own steps, the claim's or the one it
chose. Each run must fail on an assertion, as a proof's test run must
(`check_fails_before`, by `check_test_runs`' rule: a pass, a run whose command couldn't start, a
status other than its runner's for failing tests or a sign that no test body ran, such as
`ModuleNotFoundError`, is refused). The first refused run goes back to the same agent, as the
failed step `New tests fail before the fix`, counting as a fix attempt, worded by how the run
ended (`word_fails_before_refusal`). A run that passed says the tests pass:

```text
Your new tests pass on the code before your change, so they don't show the bug: tests/test_bug.py. Make them fail there.

They passed:

1 passed
```

Any other refused run, one that stopped before a test body ran, exited with the wrong status, was
killed or whose command couldn't start, says the tests didn't fail on an assertion, followed by
why:

```text
Your new tests don't fail on an assertion on the code before your change, so they don't show the bug: tests/test_bug.py. Make them fail there on an assertion.

The test failed before any test body ran: ModuleNotFoundError.
```

When the runs can't get started at all, because no habitat image is usable or the project's setup
fails in the fresh checkout, as with a broken lock file at the base or a network failure, they say
nothing of the fix, so they cost the coder no attempt: the check is skipped, verification goes on
to the spec steps and the task checks, and a notice says why (`word_fails_before_unstarted`), adding
an `orbit.fails_before.unrun` event to the span current:

```text
Couldn't check that the fix's new tests fail before it, as they couldn't run: The project's setup failed:

error: the lock file is broken
```

A task carrying a test proof whose work added no file `test_paths` matches goes back with
`Write a test of your own that shows the bug, in a file test_paths matches.`; one carrying only
rule proofs skips the check. Without `test_paths` the check is skipped, and one notice per task
says `Skipped checking that the fix's new tests fail before it: set [[verification.test_paths]].`
Domain decides it: `FailsBefore` holds the frozen set of tasks already noted and replaces it
whole with what `take_skip` (in `orbit.agent.domain.fails_before`) returns, publishing the
notice it gives, if any.
A task with no proofs, and the recheck after a rebase, which knows no tree of the work, never
run it. When git can't list the files the work added, the check fails with `TreeFailed`.

## Spec lint and Spec tests

Orbit runs the spec folder's commands itself, as two steps before the task checks of every task
that changes files: `Spec lint`, the `lint` subfolder's command, then `Spec tests`, the
`bug-regression` subfolder's, each only when Orbit's copy for the task gives that command
(`list_spec_steps`, in `orbit.agent.domain.spec_folder`). The commands are exactly those Orbit's
copy's marker holds, from the one rule that writes it (`find_copy_commands`, through
`list_task_spec_steps`): the marker's of the commit the copy starts from, plus, for each subfolder a carried proof brings
that the marker lacks, the command the session's proofs and the carried ones give for it; so a
marker with only `[bug-regression]` gives only `Spec tests`, and a task carrying the first proof
of a new kind gets that kind's step from a folder command though the base's marker lacks it, its
own proof's or an earlier session proof's. The verifier reads the session's proofs for the steps
as the mounted copy does, through `list_copy_session_commands`: only for a task carrying proofs,
and with the carried proofs' commands alone when they can't be read. A base
without a marker gives no spec steps, so such a project verifies as it would without them.

They're steps like any other, run in the same containers, with Orbit's copy bound: the
verification of a claim and the recheck after a rebase run the task's proofs, then the spec steps,
then the task checks; `get_task` lists them first among the task's checks, and `run_check` offers
them, by name, such as `run_check("Spec tests")`, which runs just that one, or with no step, which
runs them first. Neither sets `paths`, so the changes always call for both, nor `narrows`, so
neither is ever given `ORBIT_CHANGED_SINCE`. Verification may reuse their passes as it does any
step's, but for a task that carries proofs, which runs everything fresh (see
[Reused steps](../verification/steps.md#reused-steps)). A failure goes back to the agent as a
failed task check does. Coverage doesn't count them: they're separate steps, and the project's own
test step is unchanged.

The `Verifier` asks `SpecSteps` (in `orbit.agent.application.spec_steps`) for a task's spec steps
as each verification and pass starts, and as `get_task` and `run_check` list the steps.
`SpecSteps` reads the marker at the commit Orbit's copy for the task starts from, the one its own
work starts on (the work lane's `find_work_start`, given by the task's id, the [work waiting to
merge](../verification/merge-holds.md#work-waits-while-merges-are-held) beneath it included), or
at the base for a task not running, through the coder tree, from the spec folder as
`find_spec_folder` names it with the `[spec]` setting, as Orbit's copy reads it
(`read_commit_marker`, so a symlink or bytes that aren't UTF-8 are no marker), once per commit: it
keeps the read with the commit, and an ask whose commit differs, whether a landing, a commit
outside Orbit or a task stacked on waiting work moved it, reads it again (see [Checks reloaded on landing](../verification/reloading-checks.md)); two
asks at once read it once. A marker that doesn't read gives no spec steps, even for a task
carrying proofs, and publishes one notice when its text differs from the last one noticed, so one
per change of the marker, however often the base moves beside it:

```text
spec/orbit.toml can't be read, so tasks run neither Spec lint nor Spec tests until it changes: orbit.toml isn't valid TOML: Expected ']' at the end of a table declaration (at end of document).
```

(`word_marker_unread`). Domain decides both: `SpecSteps` holds one `MarkerState`, the last read
with its base commit and the unreadable marker last noticed, and replaces it whole with what
`take_marker_read` returns for each new read, publishing the notice it gives, if any;
`find_cached_commands` says whether the last read holds for a base (both in
`orbit.agent.domain.spec_folder`). When git can't read the marker, the verification or listing fails with
`TreeFailed`, and the next ask reads it again.

## Already fixed

Before a coder is launched on a task's first run, a task that carries proofs has each proof run,
as verification runs it (a step named `Proof <finding> of <review>`, holding its containers'
memory, asked for as the task, so borrowing whatever its containers hold, ordinarily nothing
as no coder runs yet, and then one check slot), in
the task's fresh checkout at the base, with Orbit's copy of the spec folder mounted
(`Verifier.try_proofs`), up to the first that doesn't pass; nothing is published of these runs. A
run resumed with its changes kept, after a [habitat wait](../habitats/needs.md) or as a fallback
fix taking over another's work, never runs them first, nor does a role that isn't verified, and a
task carrying none starts as it always did. Domain's `choose_run_start` (in
`orbit.agent.domain.proofs`) holds that rule, from the run's kind (`fresh` or `keeping`), whether
its role is verified and its proofs, and `WorkLane` asks it once per run. The proofs run in the
same image verification's checks use (`StepImages.choose_work_check_image`, which reads the
work's own recipe in a workspace whose commands run in Forge pods), so the two can't drift.

If every proof passes (Domain's `classify_prerun`, in `orbit.agent.domain.proofs`), no agent runs:
the task ends `completed` without a commit, with the reason `Already fixed: its proofs pass at the
base.` and a detail listing the subjects of the commits landed on the base since the reviewed
commit of its earliest proof (`CoderTree.landed_since`, `word_landed_since`), at most 20, then
`- and N more`:

```text
Landed since 1a2b3c4, the commit its proofs were made at:
- Add the parser
- Tidy the CLI
```

or `Nothing landed since 1a2b3c4, the commit its proofs were made at.`; when git can't list them,
the detail says so and the task still closes. The findings filed in it become `fixed`, with that
reason, as a landing's fixed findings do (see [Findings](findings.md#outcomes)), a
[blocking finding](blocking-findings.md#a-fix-whose-proofs-already-pass)'s hold lifts, and its
batch counts it finished (`ReviewPlanner.hear_proven`) without listing it in the batch review's
`{missing}`, so no lens is told it ended without landing.

A proof's hidden variant runs right after it, as it does in verification (see
[Hidden variants](#hidden-variants)), so a fix whose proof passes but whose variant fails still
runs its coder. If any proof fails or is killed (`ProofFailed`), or one can't run, as when there's no habitat to run it in or its container
won't start (a failed step that never started), the coder runs as it would have; a proof that
can't run adds an `orbit.proofs.unrun` event to the task's span, with the proof's step name and
the runtime's message (see [Spans](../telemetry/spans.md)).

## At the landing

Every landing of an agent's work refuses a change to the spec folder or to the `[spec]` setting
again, as it refuses a change to the habitat's Dockerfile, so a change that got past the claim
never reaches the base: a coder's, a fallback fix's, the overview writer's, a paired task's and
work stacked under a merge hold all land through `Lander` (in
`orbit.agent.application.landing`), whose `LandingRefusals` asks one combined refusal, the
habitat's first (see [How work lands](../tasks/landing.md)). Only when a changed path lies under
a folder the spec folder may be (`find_spec_changes`: `spec` and `orbit-spec`, or the configured
one) does the landing list those folders at the work's start and read each such path's text at
the start and at the head into the `SpecChange`'s `listed`, `base` and `work` (`None` for a
deleted one), which `read_spec_change` builds over the coder tree as the claim's does over the
work's, and hands to the refusal inside a `LandingRead`, which holds it beside the Dockerfiles
found at the start and head. The paths changed and the config texts have one owner, the
`SpecChange`'s `ChangedFiles` (in `orbit.agent.domain.changed_files`), which the habitat's rule is
handed on its own, in its `LandingChange`;
a landing touching none reads no spec files. Those texts are read with
the coder tree's `read_blobs`, which, as the claim's `read_tracked_under` does, reads only what git
holds as a file, by its blob, so a changed path that isn't one, such as a submodule, counts as
absent and is refused as a name git can't be read by, and a name holding a line break is read like
any other, rather than either failing the landing with `TreeFailed`. The landing reads
`.orbit/config.toml` at the start and the head with `read_blobs` too, once at each commit,
whose texts a guarded habitat's refusal reuses, so a config the work
replaced with something that isn't a file, such as a submodule, counts as deleted and is judged
as a deleted config is, rather than failing the landing. Then
`refuse_spec_change` (in `orbit.agent.domain.spec_folder`) judges the folder as the claim does,
guarded by `choose_guarded_folder` from that listing and the proofs carried by every task the
landing brings in, each changed path holding the start's text or Orbit's copy's
(`refuse_spec_work`, with Orbit's copy as `build_spec_copy` builds it from the start's marker,
read as `read_folder_marker` reads it, and the session's proofs, as the landing writes it, so the proofs' files and the marker Orbit
writes are allowed and nothing else; session proofs that can't be read refuse the landing with
`word_session_proofs_unread`; `judge_spec_change` reads them and judges, as for the claim), and refuses any
change to `[spec]`, or a config left unparsable, with
`refuse_spec_setting`, whether or not the folder is guarded. The proofs are read only for a
landing that changed a spec path. Refused, the work is set aside with the reason, as a refused
habitat change is. Your own commits to the base change the folder freely: the landing judges
only what the agent's work adds on top of the base.

## Landing with the fix

Just before a task that carries proofs is committed, whether it lands at once, waits under a merge
hold or is parked for its pair, the work lane writes Orbit's copy's files that lie over the head's
(`read_base_spec_copy`, as a run's copy is built, with the head's marker: the proofs' files, the marker when it gains a
table, and the changes the task's appeals agreed, a removed test deleted and a changed one
written with its new text) into the worktree's
spec folder with `RunMounts.put_spec_files`, which a task carrying no proof but holding an
agreed change gets too, which first drops the
folder's line from git's ignores, so the commit holds them beside the fix, and the landing's
refusal allows exactly them. The marker gains a table for each subfolder the carried proofs bring
that the head's marker lacks, holding the command `find_spec_commands` knows for it: the
oldest folder command among the session's `confirmed` and `landed` proofs, read through the
store's `list_offered_commands` (the desk's `session_commands`), with the carried ones among them, so a
proof whose folder command was refused at attach time, because another proof of the session gave
one first, still lands with that proof's command even when no task carries that proof; a
subfolder no proof gives a command for gets no table. Proofs that can't be read end the task
`unverified` with `Orbit couldn't read the session's proofs to write the spec folder's marker,
so the task didn't land: <error>` (`word_session_proofs_unread`), and a copy that can't be
written ends it `unverified` naming why, each with nothing committed. Once the work has merged, every confirmed proof it carried, its own
and the stacked work's that merged with it, is set `landed` through the desk's `land_proofs`;
a store that can't record that publishes a `storage_failed` error and leaves them `confirmed`. A
landing that is refused, conflicts or fails its recheck leaves them `confirmed` and the base
without them. Work parked for its pair holds its proofs' files in its parked commit, and its
proofs stay `confirmed` while it waits. A pair's fix, which brings the parked commits back,
carries them through its chain (`read_carried_proofs` follows each task's `fixes`), so when
the pair lands the parked work with the fix, the landing allows the parked task's spec files and
sets its proofs `landed` once it merges; a merge that fails leaves them `confirmed`. A task with
no proofs lands as it always did.

A landing that adds a command to the folder's marker, found by comparing the marker's commands
in the base before and after it, each read as `read_folder_marker` reads it, a marker absent or
unreadable before holding none (`find_added_commands`), publishes one `Notice` (`word_added_commands`). The first, which creates
the marker, says `Orbit created spec/ with the first proof of a review finding. Add its commands
to your CI: <each command>.`, the commands joined with semicolons (`word_spec_created`). A later
one that adds a subfolder's command, or changes one, names only those: `Orbit added lint to
spec/. Add its command to your CI: <command>.` (`word_spec_added`), so the project's CI learns
to run each new subfolder. A landing that leaves the marker's commands as they were, or whose
marker doesn't read after it, sends none, and blobs git can't read are recorded on the span with
no notice.

A habitat builder's proposal may change only its Dockerfile, `.dockerignore` and `[habitat]`'s
keys, so it touches the folder only with a Dockerfile inside it: `HabitatProposals` refuses that
with the same rule, carrying no proofs, before anything is built (see
[The habitat builder](../habitats/builder.md#how-a-proposal-is-taken)).

## After the batch lands

When a batch's review is due, the verdict-only check at the last round included (see
[Batches and rounds](batches.md#rounds)), before its tasks are queued, each `landed` proof of the findings
the batch fixed, those its lenses are briefed on (see
[Lens reviews](lens-reviews.md#verdicts-on-your-own-findings)), runs once more, at the batch's
last commit. They all run in one fresh checkout named `landed-<commit>`, whose spec folder holds
them as they stand there, after one run of the project's setup, holding their containers' memory,
borrowed from no agent, and then one check slot throughout, each as a step named `Proof <finding> of <review>`, in turn, every one however the
others end (`ProofRuns.run_landed`); the checkout is dropped however the runs end. A batch whose fixed findings have no landed proof runs nothing and queues its review as it
always did. Domain's `judge_landed_run` (in `orbit.agent.domain.finding_verdicts`) reads the run,
by the rule `classify_prerun` reads the proofs run before a fix with: `classify_proof_step`, in
`orbit.agent.domain.proofs`, says which of four ways one proof's step ended: passed
(`ProofStepPassed`), started and failed with a status (`ProofStepFailed`), was killed
(`ProofStepKilled`) or never started (`ProofStepUnstarted`). Every judge of a proof's run matches
on it, so each says what a kill means on its path: here and before a fix, a kill counts as a
failure; a hidden variant's kill stays a bare kill with no output; the prover's checks and an
appeal repair's run refuse it, saying the test or rule was killed (see
[Provers](provers.md)).

- A proof that passes is shown to its lens as `Run at <commit> after the batch landed: passed.`
- A proof that fails, or is killed, reopens its finding as an `unresolved` verdict does
  (`mark_reopened`, `list_reopenings`): the finding is recorded `reopened`, its reason
  `Its proof fails at <commit> after the fix landed: <end of the output>.`, and a new undecided
  finding, `Reopened: <title>`, its body that note then the original body, joins the batch
  review's group once its first task is booked, reported in that task, for the batch's merge pass
  to decide. When the review books no task that opens a group, such as when the Bugs and Tests
  lenses are disabled or held back by `code-changed`, or books only a lone task of a role that
  can't report findings, the group opens once the review's tasks are queued, holding the reopened
  finding, reported in that lone task or in none, and its merge pass is queued at once, so a
  failed recheck always reaches one. Domain's `choose_review_group` decides, on both paths,
  whether the batch review keeps a group and which task reports its reopenings: a booked lens,
  or a task among several, keeps one and reports them; with no task booked, only pending
  reopenings keep one, reported in the lone booked task. It's left out of its lens's briefing, and a reopened finding raises nothing for its
  lens, so a lens the batch review queues only through `raised-finding` (see
  [Guards](../triggers/guards.md)) for findings all reopened this way isn't queued; the Bugs and
  Tests lenses, which review every batch, still are. The finding stays shown `reopened` on the
  task that reported it however the review comes due: as the batch's last task lands, as the
  merge pass that filed the fix ends after the fix landed, or as a session opened after a restart
  settles that merge pass, interrupted, quietly, for the switch's snapshot to show.
- A proof that can't run, for want of a habitat, a container that won't start (a failed step that
  never started) or git failing to make its checkout, reopens nothing; a missing habitat, a failed
  setup, refused images or git failing leaves every proof of the batch not run, with the same
  reason (`mark_undecided`). Its lens reviews as if it passed, shown
  `Run at <commit> after the batch landed: not run: <reason>`, and an `orbit.proofs.unrun` event
  for each proof goes on the span current (see [Spans](../telemetry/spans.md)).
- A halt or close that cuts the batch's run short leaves every landed proof of the batch not run,
  its reason `Orbit stopped before its run finished.`: the batch's review is booked all the same,
  and so is any super or named review the same landing fired, before the cancel goes on to
  whatever was stopping, so a batch whose recheck a halt interrupts doesn't lose its review, nor
  the whole review its landing fired.

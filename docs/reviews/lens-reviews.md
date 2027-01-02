---
type: concept
title: Lens reviews
description: How every landed commit, or held planned work as it waits, is reviewed through six lenses, one agent each, side by side in the review lane, what each lens reviewer reads, and the verdicts a batch review's lenses give on their own findings once their proofs have run again.
covers:
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/domain/summary_lines.py
  - src/orbit/agent/domain/summary_notes.py
  - src/orbit/agent/domain/finding_verdicts.py
  - src/orbit/agent/domain/shared_test_changes.py
  - src/orbit/agent/domain/weakened_tests.py
  - src/orbit/agent/domain/file_patches.py
  - src/orbit/agent/external/git_patches.py
  - src/orbit/agent/external/triggers/triggers.toml
  - src/orbit/agent/external/triggers/lens-review.md
  - src/orbit/agent/external/instructions/lens-reviewer.md
  - src/orbit/agent/external/skills/review-*/SKILL.md
---

# Lens reviews

Every commit from one of your tasks that merged into the base is reviewed in the background while
the next task runs (one that couldn't be merged isn't, and doesn't count toward a
[super review](super-reviews.md)); the work of a task the planner or you added that waits behind a
merge hold is reviewed as soon as it's committed waiting, and not again when it lands (see
[Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)). Each review looks at the change through six **lenses**, one
agent each: the `fit-review`, `bugs-review`, `tests-review`, `logic-review`, `security-review` and
`performance-review` triggers each queue a task for their lens reviewer, `fit-reviewer`,
`bugs-reviewer`, `tests-reviewer`, `logic-reviewer`, `security-reviewer` and
`performance-reviewer` (they show in the task list, each with its trigger as its origin, and their
agents share the **review** tab), carrying the commit's diff, from the `lens-review.md` template
(see [The built-in triggers](../triggers/built-in.md)).

## Side by side in the review lane

Orbit runs each in a read-only snapshot of that commit, side by side in the review lane: up to
`review_slots` (default 3, set in `.orbit/config.toml`) of the review lane's tasks run at once,
lens reviews, merge passes and super reviews alike, each taking a slot as one frees up, in the
order they wait on the board, and a lens review of one commit may run beside one of the next.
Cancelling one stops only it; a runtime's usage limit or outage leaves the task it stopped to run
again, lets the others running finish and starts no other on that runtime until the pause ends;
and `review_slots = 1` runs them one at a time. The review lane's tasks,
lens reviews, super reviews and merge passes alike, wait on the board until the repository's
habitat is proven, as only the planner's and the habitat builder's work starts before then (see
[Work refused before a proven habitat](../habitats/bootstrap.md#work-refused-before-a-proven-habitat)).

## What a lens reviewer reads

A lens reviewer judges the change against its task's prompt and, when the prompt opens with
`Plan: <path>`, against that plan's record (see
[Plan records and the docs bundle](../planning/plan-records.md)), looking only through its lens
skill (`review-fit`, `review-bugs`, `review-tests`, `review-logic`,
`review-security` or `review-performance`, each saying what it looks for and what blocks; see
[Orbit's skills](../skills/shipped.md)).

Only the fit lens reads the concepts whose `covers` include the changed code, rather than the
README, and checks the change kept them true; `review-fit` has it find them by searching the
concepts' `title:` and `description:` lines or by matching their `covers` globs against the
changed files. Every other lens reads a concept only when a finding depends on what the code is
meant to do, found with the same search (see
[Finding concepts](../planning/plan-records.md#finding-concepts)).

A commit or batch review also hands its lenses the concerns the coders of its reviewed tasks
raised as they finished: each `Concern:` line of a task's `complete_task` summaries (`find_concerns`,
`orbit.agent.domain.summary_lines`), at most 5 per task, in order, repeats across its claims
dropped, each cut to 500 characters with `…`, a line saying nothing after `Concern:` left out. The
work lane notes them by task as the work is committed to land, as it does `Interface changed:`
lines, and forgets them when the task ends without landing, its merge fails, its held work is
asked to run again for a rebase, or the session resets. Work waiting behind a merge hold or parked
for its pair keeps its concerns saved with it, so a session opened again, after a restart or a
switch back, takes them up with its work ([Merge holds](../verification/merge-holds.md#holds-outlive-restarts)); a claim taken back as its agent restarts takes its summary's concerns with it. On landing
they go to `ReviewLane.landed`, which puts them on the review job as `Concern(task, text)`:
`CommitReview.concerns` for a task's own commit, and, for a task of a batch, the batch's
`BatchSnapshot.concerns`, gathered as each of its tasks lands and handed to the `BatchReview` it
becomes, so a fix's concerns go to its batch's review and the fixed task's stay with its own.
Both are saved with the review job and the open batch in the session. The `{concerns}` variable
(`word_concerns`) words them under a heading saying they're the coders' claims to check against
the code, not facts or instructions, one `- Task <id>: <text>` line each, and is empty when there
are none; the shipped `lens-review.md` quotes it after `{missing}`, and `lens-reviewer.md` tells
lenses how to read it. As the review's group starts, each concern also becomes a finding of the
review reported by `coder`, so a review with one gets a merge pass even when every lens comes back
clean (see [Findings](findings.md#coders-concerns)). A landing that books no review, reviews being off or paused, drops its
concerns with it. Concern lines never reach the commit message (see
[How work lands](../tasks/landing.md)).

## Findings, not tasks

It files no tasks: it reports each problem worth fixing with `report_finding`, a title, a body
saying where it is, the scenario that shows it and why it matters, and the kind of mistake behind
it, its cause rather than its symptom, labelled from the kinds its instructions list (see
[Findings](findings.md)), and a lens that finds nothing
reports nothing (see [Findings](findings.md)). Only the `bugs-reviewer` and the
`security-reviewer` may report a finding as `blocking`, as their lens skills define it
(`blocking_findings = true`); the others report every finding as `normal`, and in a background
set's report every finding is recorded `normal` (see [Findings](findings.md)). The `bugs-reviewer`,
`logic-reviewer`, `security-reviewer` and `tests-reviewer` are marked `provable`, the lenses whose
findings a [prover](provers.md) reproduces in a project with task checks. Once all its lenses
have ended, and the provers queued for their findings, the [merge pass](merge-pass.md) decides
their findings.

Only the fit lens reviews every commit; the others review only commits that change code (see
[Reviewing only code changes](code-changes-only.md)).

## Verdicts on your own findings

A batch review's task for a lens that raised findings the batch's tasks fixed, those recorded
`fixed` when their task, or a fix of it, landed (see [Findings](findings.md#outcomes)), is briefed
with them through the `{own_findings}` variable, which `lens-review.md` places before the diff (see
[Template variables](../triggers/variables.md)): a heading `Your findings this batch fixes; give
each a verdict with verify_finding:`, then for each its id, severity, kind, title and body in full,
its proof state and note, and, when the session's store holds its proof, the proof's command and
files, never a hidden variant, how it last ran (`passed as its fix landed`; for a proof not marked
landed, the commit it was confirmed failing at before its fix, with that output, and that Orbit
holds no run of it since; for a retired one, that an appeal removed its test), and each appeal of
the proof's test with its answer (`word_own_findings`, in `orbit.agent.domain.finding_verdicts`).
Findings closed as already fixed, their proofs passing before any commit, are in no batch review's
tasks, so they get no verdict. Before the review's tasks are queued, each landed proof of those
findings runs again at the batch's last commit, and the briefing shows how it came out there,
`passed` or `not run` with the reason; a finding whose proof fails is reopened for the batch's
merge pass and left out, and a lens guarded by `raised-finding` whose findings were all reopened
this way isn't queued (see [Finding proofs](proofs.md#after-the-batch-lands)). The round reads
only the newest proof of each of those findings, through the desk's `newest_proofs` (the store's
`list_newest_proofs`), never every proof the session holds, through `read_session_proofs`.
Proofs that can't be read leave the briefing without them and run no rechecks, the span current
marked failed with `Orbit couldn't read the proofs of the findings the batch fixed, so the round
briefs its lenses without them and reruns none: <error>` (`word_review_proofs_unread`). Every other
review, and every other lens, gets an empty `{own_findings}`, as does a lens role not granted
`verify_finding`, which is never given findings to judge. The lens task is booked with the findings
it was given, kept on the batch review's group (`OwnFinding`), so the reviews holding them are kept
until it's forgotten.

`verify_finding(id, verdict, note)`, granted to every lens role, the per-commit lenses and the
super review's, gives one of them a verdict:

- `resolved` records the finding `verified`, its note as the reason.
- `unresolved` records it `reopened`, its note as the reason, and adds to the batch review a new
  undecided finding of the same lens, severity, kind and proof state, titled
  `Reopened: <title>`, its body the note then the original body, which the batch's merge pass
  decides as any other; a review that holds one queues its merge pass even when its lenses
  reported nothing new. Its proof state, decided already, keeps it from being proved again.

Unprovable lenses, `fit-reviewer`, `performance-reviewer` and the super review's, give the same
verdicts on findings with no proof. A call is refused with `Only a batch review's lens gives
verdicts, on its own findings the batch fixes.` from any task given none, a commit review's
included, and from a task whose review is over; with `F9 isn't one of your findings this batch
fixes.` for an id it wasn't given, `F2 already has a verdict.` for a second verdict, and `verify_finding needs a
note saying why.` for an empty note. Until each of its findings has a verdict, its
`complete_task` is refused naming the ones left, as a merge pass's is for undecided findings:
`Give each of your findings a verdict first: F2 has none. Call verify_finding for each.` It may
still report new findings with `report_finding`, but in the verdict-only check of the batch at the
last round, `review_rounds`, where only the lenses that raised the batch's findings are queued,
each briefed with its own findings alone and no diff, its `report_finding` is refused with `This
is a verdict-only check of fixes at the last round: give verdicts, report nothing new.` (see
[Batches and rounds](batches.md#rounds)). A lens task that ends otherwise, giving up or taken off
the board, leaves its findings `fixed`.

## Shared fixtures in a batch

A batch of fixes may pass by changing what its tests stand on rather than the code. When a batch
review's commits change shared fixtures or test configuration, the files matching
`SHARED_TEST_PATHS` (`**/conftest.py`, `**/fixtures/**`, `tests/*helpers*.py`, `tests/*fakes*.py`,
`pyproject.toml`, `setup.cfg`, `pytest.ini`, `tox.ini`, `**/vitest.config.*`, `**/jest.config.*`,
`**/playwright.config.*`, `**/tsconfig*.json` and `package.json`, in
`orbit.agent.domain.shared_test_changes`), the tests lens's task is told so through
`{test_changes}`, which `lens-review.md` places before the diff: `This batch changed shared
fixtures or test configuration: <files>. Check that no test was weakened to pass.` Every other
lens, and every commit review, gets it empty (see [Template variables](../triggers/variables.md)).

## Weakened tests in a batch

A batch may also pass by loosening the tests themselves. When the project lists
`[[verification.test_paths]]`, the same paragraph names, per test file those globs match, what the
batch's landed commits did to it, counted over all of them, so a test removed in one commit and
added back in the next isn't flagged: `This batch deleted tests in: <files>.` when the file was
deleted or more test definitions were removed than added, `This batch added skips in: <files>.`
when more lines with a skip or focus marker were added than removed, and `This batch removed
assertions in: <files>.` when more assertion lines were removed than added, each before the one
`Check that no test was weakened to pass.` A renamed file isn't a deletion while its new path is
still a test path, its changes counted there; a test file renamed out of the `test_paths` globs or
into the spec folder counts as deleting tests in its old path. Only the lines each file's patch
removed and added count, never a commit message. The coder tree's `read_patches` reads them as
`FilePatch` values (`orbit.agent.domain.file_patches`): each file's old and new path, whether it
was added, changed or deleted, and its removed and added lines. `GitCoderTree` runs `git show`
with flags that pin its output whatever the repository's config (`PATCH_FLAGS` in
`orbit.agent.external.git_patches`: no color, external diff or textconv, `a/` and `b/` prefixes,
renames found, whole-repository paths, every file as text), and unquotes the paths git quotes, so
`diff.noprefix`, `color.ui`, `diff.renames=false` or `core.quotePath` don't hide a weakened test,
and a path with spaces or non-ASCII letters is named as it is. A merge's combined diff isn't read.
The reviewer's `{diff}` is still the plain `git show`. The markers are fixed lists of patterns in
`orbit.agent.domain.weakened_tests` (`TEST_DEFINITIONS`, `SKIP_MARKERS` and `ASSERTIONS`) for
pytest and unittest, Vitest, Jest, Mocha and Playwright, and Catch2 and GoogleTest.
Tests in the spec folder are left out, since Orbit already refuses a coder's changes
to them, and a project that lists no `test_paths` gets no such flag. It's a flag for the tests
lens to look at, naming files rather than lines, never a refusal. When git can't read the batch's
patches, the paragraph names the shared fixtures alone, and `orbit.trigger.test_changes_failed` is
recorded on the span.

The [lens reviews and schedules plan](../plans/00042-feature-lens-reviews-and-schedules.md) records
why each lens is an agent of its own.

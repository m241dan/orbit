---
type: concept
title: Template variables
description: What each variable a trigger's prompt template can use holds, and how lists and empty paragraphs render.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/domain/template_variables.py
  - src/orbit/agent/domain/review_sample.py
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/external/triggers/*.md
---

# Template variables

A trigger's prompt is a template, each variable its name in braces; which event gives which is in
[Events](events.md). Every event also gives `{trigger}`, the trigger's name, and a trigger you fire
yourself gives its event's variables, as the super review gives those of `commits`.

## A landing's and a review's

`{commit}` is the commit landed or reviewed, its first 7 characters; `{task}` the task whose work
landed (for a batch's review, the tasks it reviews), and `{task_skills}` the skills its list
names, apart by commas; `{title}` the review task's first line (`Review commit 0123abc`, or
`Review the 2 commits made for review batch-1`); `{diff}` the commits' messages and diffs,
trimmed to 30000 characters, the `… (diff trimmed)` note included.

A review role's task booked into a review gets them as it starts: git is asked for them then.
Until then, the task list and the saved session show
`(The diff of the reviewed commits is quoted here as the review starts.)` in their place, and they
keep showing it after. Any other task quoting `{diff}`, such as a coder's a review trigger queues,
gets the diff as it's queued; git is asked for it then only if such a task quotes it. If git can't
show it, the task goes ahead, quoting `(Git couldn't show the diff of the reviewed commits: <why>)`
in its place, and the triggers on the landing still fire and queue their tasks.

`{missing}` is a line for each task of the reviewed batch that ended without landing a commit,
leaving out a fix closed because its proofs already pass at the base
([Already fixed](../reviews/proofs.md#already-fixed));
`{concerns}` the concerns the coders of the reviewed tasks raised in `Concern:` lines of their
summaries, under a heading calling them claims to check, one `- Task <id>: <text>` line each, or
empty when there are none, as [Lens reviews](../reviews/lens-reviews.md#what-a-lens-reviewer-reads)
describes; a template that doesn't quote it shows none;
`{cap}` the suggestions the review may make; `{queued}` the tasks still queued or running,
`{landed_since}` the commits landed since the reviewed one, as they stand when the review starts
(its task is rendered again from its template then, the other variables as they were when it was
queued), and `{since_commits}`, `{changed_files}` and `{sample}` the super review's lists, each
under its heading as [Super reviews](../reviews/super-reviews.md) describes.

`{own_findings}` is, for a batch review's task of a lens that raised findings the batch's tasks
fixed, those findings in full under `Your findings this batch fixes; give each a verdict with
verify_finding:`, with each one's proof, how it ran again at the batch's last commit and its
appeals, but for those reopened because that run failed, rendered for that lens's role alone, as
[Lens reviews](../reviews/lens-reviews.md#verdicts-on-your-own-findings) describes; it's empty
for every other review, every other role and a role not granted `verify_finding`. The shipped
`lens-review.md` places it before `{diff}`. The verdict-only check of the batch at the last
round briefs its lenses from a template of its own instead, its `{title}` then `{own_findings}`,
whatever their trigger's prompt (see [Batches and rounds](../reviews/batches.md#rounds)).

`{test_changes}` is, for the tests lens's (`tests-reviewer`) task in a batch review, one paragraph
flagging what the batch's commits may have weakened. It names the files they changed that match
`SHARED_TEST_PATHS`, the globs of shared fixtures and test configuration
(`find_shared_test_changes`, in `orbit.agent.domain.shared_test_changes`), as `This batch changed
shared fixtures or test configuration: <files>.`, then, when the project lists
`[[verification.test_paths]]`, the test files those globs match, outside the spec folder, where the
batch deleted tests, added skips or removed assertions (`find_weakened_tests`, in
`orbit.agent.domain.weakened_tests`; see [Lens reviews](../reviews/lens-reviews.md#weakened-tests-in-a-batch)),
as `This batch deleted tests in: <files>.`, `This batch added skips in: <files>.` and `This batch
removed assertions in: <files>.`, and ends `Check that no test was weakened to pass.` It's empty
for every other role, every commit review, a batch that changed no shared file and weakened no
test, and a batch whose changed files git couldn't list, which is recorded on the span as
`orbit.trigger.test_changes_failed`; when git can't read the batch's patches or list its spec folder,
that's recorded too and the paragraph names the shared files alone. The shipped `lens-review.md`
places it after `{own_findings}`, before `{diff}`.

`{touched_concepts}` and `{concept_sample}` are a knowledge review's lists: the docs bundle's
concepts whose `covers` match the files changed since that trigger's last knowledge review, with
every unreadable one, under `Concepts the changes touched (read these):`, and a rotating sample of
the others under `Sampled concepts (read these too):`, as
[Knowledge reviews](../reviews/knowledge-reviews.md) describes. A `commits` trigger whose template
names either is a knowledge review, counted apart from the super review: its `{since_commits}` and
`{changed_files}` are since its own last review, its list headed `Commits since the last knowledge
review:`, and its `{sample}` is empty; a super review's `{touched_concepts}` and
`{concept_sample}` are empty.

`{last_commit}` is the full commit this `commits` trigger last ran at, empty on its first run.
`{last_run}` words it for the agent: with a last commit `c`, `Your last run was at commit c; call
list_findings with since set to c.`, and on a first run `This is your first run; call list_findings
without since, and read only the window your instructions give.` (`word_last_run`). A `commits`
trigger whose template names either is a review of its own, as the
[lessons writer](../reviews/lessons.md)'s is: it keeps its last commit by its name beside the
knowledge reviews', its `{since_commits}` and `{changed_files}` are since its own last run, its list
headed `Commits since the last <trigger> run:` (`Commits since the last lessons run:`), and its
`{sample}`, `{touched_concepts}`, `{concept_sample}` and `{all_concepts}` are empty. A template
naming `{last_commit}` or `{last_run}` and a concept variable is a knowledge review, its
`{last_commit}` that trigger's last commit. Only a `commits` trigger gives them; a template on another event naming one is
refused as the configuration loads.

`{all_concepts}` is a [knowledge sweep](../reviews/knowledge-sweeps.md)'s list: every concept and
plan the commit tracks under `docs/`, sorted by path, unreadable ones worded with why, under
`Every concept (read each):`; empty when the bundle has no front matter, or git can't read it. A
`commits` trigger whose template names it is a knowledge review too, and a super review's is
empty.

## A reported finding's

On `findings_reported`, raised once for each finding chosen for a prover (see
[Provers](../reviews/provers.md)), `{finding}` is the finding's id, such as `F2`; `{title}` and
`{body}` its title and body; `{lens}` the role that reported it; `{severity}` `blocking` or
`normal`; `{kind}` its kind, such as `unhandled_failure`, empty for a finding saved without one;
`{commit}` the reviewed commit, the review's last, its first 7 characters; and `{spec}` the spec
folder at that commit: the folder `[spec] folder` names in `.orbit/config.toml` when it's set,
else `spec`, or `orbit-spec` when the commit already tracks a `spec` folder without Orbit's
marker `spec/orbit.toml` (`read_spec_folder` in `orbit.agent.application.spec_change`), and the
configured folder or else `spec` when git can't list the commit's files.

## A finished review's

On `reviews_finished`, `{title}` is the merge's first line (`Merge the findings of the review of
commit 1a2b3c4`, `Merge the findings of the review of the 3 commits made for review batch-2`, or
`Merge the findings of the super review at 1a2b3c4`, or, for a set report, `Merge the findings of
the mutation report at 1a2b3c4`), `{commit}` the review's last commit, `{findings}` a paragraph for
each finding in id order, `F1 · bugs-reviewer · blocking: <title>`, a coder's concern among them
as `F1 · coder · normal: <concern>` (see [Findings](../reviews/findings.md#coders-concerns)), then, for a finding with a proof state, `Proof: proven.` or
`Proof: unproven.` with its note, or the not-applicable line (see
[The merge pass](../reviews/merge-pass.md#proof-lines)), then its body, `{cap}` the
suggestions its batch takes (`review_suggestions`, or `super_review_suggestions` for a super
review), `{queued}` and `{landed_since}` as a review's are, and `{messages}` the reviewed commits'
messages in order, each under `Reviewed commit 1a2b3c4:` and indented, trimmed to 30000
characters, the `… (messages trimmed)` note included, empty for a super review or a set report, which review no task's commits.

## Checks'

On `set_finished`, `{set}` is the set's name, `{status}` `passed` or
`failed`, `{commit}` the commit it ran on, and `{output}` the failing step's name and its output,
trimmed as the verification panel trims it (`Mutation tests failed. Its output:` then the output),
empty when it passed, so its paragraph drops. For a [hidden set](../verification/check-sets.md#hidden-output)
it names only the step, `Scenarios failed. Its output is hidden.`, never its output. For a
[background set](../verification/background-sets.md#reporting-findings) it's the round's new
problems, `fuzz found 2 new problems.` then each one's title, key and whole file.

`{checks}` is the verification steps and setup configured now, under
`Configured now (build on these):`, or `Nothing is configured yet.`; with steps in named sets, the
task checks come first, then each set with its steps, whether it holds merges and when its
triggers run it (`Set slow: every 10 commits, holds merges`), and `hidden` after those for a
hidden set; it ends, after a blank line, with
this machine's size and the advice to fit parallelism to it (`This machine: 4 CPUs and 7.6 GiB of
memory. Set each build and test step's parallelism to fit it.`), either fact left out when it
can't be read and the line left out when neither can.

## How they render

A list-like variable gives its list under its heading, or nothing when the list is empty, and a
paragraph left empty is dropped, so the shipped templates read as orbit's tasks do. Braces around
anything but a variable's name are left as they are. A template using a variable its event doesn't
give is refused as the configuration loads (see [Changing and adding triggers](configuring.md)).
Every variable's name, both as the event's values fill it and as each event's list checks a
template against, is written once, in `orbit.agent.domain.template_variables`, so a template
the configuration accepts is never left with a variable filled by nothing.

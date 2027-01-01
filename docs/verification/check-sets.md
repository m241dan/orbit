---
type: concept
title: Check sets
description: Named sets of verification steps that triggers run in the background, their settings, and what a run shows and reports.
covers:
  - src/orbit/agent/application/set_runs.py
  - src/orbit/agent/application/set_trace.py
  - src/orbit/agent/domain/checks.py
  - src/orbit/agent/domain/verification.py
---

# Check sets

Quick checks verify every task as the task checks (see [Verification steps](steps.md)); slower
ones, such as benchmarks or long integration suites, go in named sets that triggers run on a
cadence. Mutation testing, fuzzing and sanitizers go in [Background sets](background-sets.md),
which run without a trigger.

## Settings

A step that sets `set = "<name>"` joins a named set. A set runs only when a trigger names it with
`checks = "<name>"` (see [Triggers](../triggers/triggers.md)), on any event. A set's own settings go
in a `[verification.sets.<name>]` table:

```toml
[[verification.steps]]
name = "Benchmarks"
command = ["uv", "run", "pytest", "benchmarks"]
set = "benchmarks"

[verification.sets.benchmarks]
holds_merges = true
```

`holds_merges` says whether the set's failure holds merges until a fix lands (see
[Merge holds](merge-holds.md)); left out, it only reports. A set's name is a plain name (letters,
digits, `-` and `_`) other than `task-checks`, the task checks' own name, which a trigger's
`checks` once took and is now refused for (see [The startup check](startup-check.md)), and other
than `scenarios`, Orbit's own set of hidden scenarios (see [Hidden scenarios](scenarios.md#running-them)):
a step's `set = "scenarios"` or a `[verification.sets.scenarios]` table is refused
(`verification.steps.2.set: scenarios is Orbit's own set of hidden scenarios; a set takes another
name.`). A `[verification.sets.<name>]` table for a set no step is in, and a trigger whose
`checks` names no set a step is in but `scenarios` (`triggers.nightly.checks: nightly isn't a set a step is in; the sets are
benchmarks.`), are refused at load, naming the setting; a set no enabled trigger runs is allowed, with a notice as
the workspace opens (`The set benchmarks has no trigger, so it never runs.`), unless it says
`background`, on or off.

`background` makes the set a background set, which runs without a trigger: `true` on, `false` a
background set that's off, and left out an ordinary set a trigger runs, as before (see
[Background sets](background-sets.md)). It reaches the set's `CheckSet` as `background`, `"on"`,
`"off"` or `"none"`. A background set can't be hidden (`verification.sets.mutation.background: a
background set's findings are shown to reviewers and coders, so it can't be hidden.`), one that's
on can't hold merges (`verification.sets.mutation.background: a background set only reports, so it
can't hold merges.`), and no trigger may name it in `checks`; each is refused at load. In the
`{checks}` description its line says `background on` or `background off` in place of its
triggers: `Set mutation: background off, reports`.

`hidden = true` keeps a set's output from every agent: its steps are never listed by `get_task`
nor run by `run_check` (both offer only the task checks, so `run_check` given a hidden step's name
answers with the unknown-step reply, listing only the task checks), and its output is never quoted
into a prompt, the panel, a notice, an event or a span (see [Hidden output](#hidden-output)). A
hidden set only reports unless it also sets `holds_merges = true`. In the `{checks}` description
its line adds `hidden`: `Set acceptance: no trigger, reports, hidden`.

## A set's run

A trigger running a set runs its steps in order, stopping at the first failure (a hidden set runs
every step; see [A hidden set's run](#a-hidden-sets-run)), in the background, in containers from the
habitat's proven digest (see [In the habitat](steps.md#in-the-habitat)), set up with the project's
setup command first (see [Where tasks run](../tasks/worktree.md)), never in the coder's checkout,
so it doesn't hold up the work or race with an agent there. It runs in a checkout of your
branch's latest commit made from the workspace's [mirror](../habitats/mirrors.md), `<state>/checkouts/<workspace-id>/set-<name>`,
made as the run starts (one left by an earlier orbit dropped first) and dropped as it ends, however
it ends, cancelled included, as a container reaches no git but the mirror's and writes nothing
inside your repository. What a set should find again on its next run, such as a benchmark's
baseline, its steps and setup keep in `/work/.orbit-kept` (`KEPT_TARGET`), a hidden set's setup
alone: that's the set's own
directory, `<state>/checkouts/<workspace-id>/kept-<name>`, mounted writable, empty on its first run and
deleted with the workspace. A run whose steps are refused, as while the habitat was never proven,
makes no checkout: its first step fails with the refusal's message. The verification panel shows the run
under the set's name, with the same step states as a task's verification, until a task's verification
takes the panel over; that run then shows no more there, and the set's next run takes the panel
again as it starts. The agents pane and All show it as `checker`, its agent `set-<name>`, started when the run
started on the host's clock (`started_at`), which you can cancel; a storage halt cancels it too, and a set fired while the session
is halted runs once storage resumes. If the trigger fires again while its set runs, one more run is
queued, on the latest commit as it starts; further firings meanwhile fold into that one, which
takes the set as given last. `SetRuns.find_running_set` gives the set a run going took as it
started, as `ScenarioRuns` asks to keep that run's fire held, and `SetRuns.find_due_set` the set
the run due will take, whose steps `ScenarioRuns` carries into the fire replacing it. Sets run
only in a git repository, which the mirror is made from. Each run is
traced as an `orbit.check_set` span naming the set in `orbit.verify.set` (see
[Check spans](../telemetry/check-spans.md)).

## A hidden set's run

A hidden set's files, its scenarios, live where no coder can read them: never in git, a plan
record, a report, a finding or a prompt. `SetSite.hidden_files`, the `ReadHiddenFiles` port in
`application/ports.py`, reads the files of the set named for the step given, the very step of
the set the run took, each by its path inside the hidden folder to its text, raising
`HiddenFilesUnread` when it can't; once they're read, `SetSite.hidden_variables`, the
`ReadHiddenVariables` port, gives the variables that step's sealed container gets, its only ones,
raising the same. The host gives `ScenarioRuns.read_hidden_files` and
`ScenarioRuns.read_hidden_variables`: Orbit's own `scenarios` set reads each step's scenario
from the store, with its seed as its one variable (see [Hidden scenarios](scenarios.md#seeds)),
and a project's own hidden set finds no files and no variables, so its steps mount an empty
folder and get none.

A run of a set hidden as the run starts runs the project's setup command first, as any set does,
with no hidden files and unsealed. Then, for each step alone, it reads that step's files, writes
them with `SpecCopies.write_hidden` into a workroom of the step's own,
`<state>/checkouts/<workspace-id>/hidden-set-<n>` (`StepImages.enter_hidden`), and runs the
step, even with no files read, in a sealed container of its own,
as a proof's hidden variant runs: no network, no test Podman, none of the run's variables, only
the step's own (`DigestSteps.variables`, set by `StepImages.enter_hidden`), and no
writable bind that outlasts the run, so the set's kept directory reaches only its setup
(`build_variant_image` drops every writable bind). Only
that step's container binds the workroom, read-only, at `<checkout>/.orbit-hidden`
(`HIDDEN_FOLDER` in `orbit.agent.domain.mounts`, the bind built by `build_hidden_image` in
`orbit.agent.domain.step_images`), so a step's command runs them from the checkout's root, such
as `uv run pytest .orbit-hidden`, and two steps can each have a `test_x.py` without either seeing
the other's. The workroom is dropped when its step ends, however it ends, cancelled included.
Every step runs whatever the earlier ones did, each showing its state in the panel as it
ends, and the run's `SetResult.failures` lists every step that failed or was killed, in order,
`found` (`choose_found`) the first that failed, else the first killed, which a hold,
`set_finished` and the notice go by; a killed step is run again as in any set, and a step killed every time
leaves a later step's real failure to raise `set_finished` and to word the hold's fix. A step
whose files can't be read (`HiddenFilesUnread`) or written (`SpecCopyFailed`), or whose
workroom can't be made (`TreeFailed`), fails without starting, its reason `Orbit couldn't prepare acceptance's hidden files.`
(`word_hidden_files_unprepared`), its `StepFailed.unstarted_cause` `unprepared` rather than
`step`, while the steps before it keep how they came out and the later
steps still run. The error goes on the run's span, without any file's text. A set made hidden while a shown run
goes, or shown while a hidden run goes, ends as it started, its output withheld as below. The
[hidden scenarios plan](../plans/00112-feature-hidden-scenarios.md) records the requirements
(decisions 14, 15 and 29).

## What a run reports

Every run's `SetResult` carries `verdicts`, how each step that ran came out, by its name, in
order: `passed`, `failed` (with an exit status), `killed` (killed every time it ran) or
`unstarted` (no exit status, as when it couldn't start), the `StepVerdict` that `classify_step`
in `orbit.agent.domain.proofs` gives by the rule a proof's steps are classified by. `judge_steps`
beside it pairs the steps with their outcomes, in order, into `Verdicts`, the one alias of that
list, in `orbit.agent.domain.verification` beside `StepVerdict`. A shown set
has verdicts for the steps up to its first failure, a hidden one for all of them, a step whose
workroom couldn't be made `unstarted`, and a run whose setup fails has
none. Its `unprepared` names the steps that are `unstarted` because orbit couldn't prepare them
(`list_unprepared`), so a listener can tell orbit's failure from the step's own. `SetSite.ended` hears every run's result as it ends, before a hold or a
trigger does; the host gives it `ScenarioRuns.hear`.

A failing run of any set shows the last 10 lines of the failing step's output, trimmed as a fix
task's prompt quotes it, under the set's steps in the panel, until the set's next run starts or
another set's run or a task's verification takes the panel; a passing run, or one that's cancelled
or couldn't run, shows none (frontends get it as `VerificationChanged`'s `output` and the
`Snapshot`'s `steps_output`; see [The handshake](../protocol/handshake.md#the-first-attach)). A run that lost the panel to
a task's verification shows its output nowhere there, and doesn't take the panel back.

Every run of a named set that ends, passed or failed, whether it reports or holds merges, raises
`set_finished` (see [Events](../triggers/events.md)), so a trigger of yours can hand its output
to a lens; a run that's cancelled, or that git couldn't start, raises nothing. Nor does a run whose every failure is the system killing a step every time, the machine's failure
rather than the code's (see [Verification steps](steps.md#steps-the-system-killed)): it shows
`<step> was killed, likely out of memory` as its output, a set that holds merges still holds them,
and a reporting set adds its notice, as no trigger queued a task.

A [background set](background-sets.md#reporting-findings) raises `set_finished` only for a round
that found new problems, as failed, with those problems as its `{output}` in place of a step's
output; a report no trigger took adds no notice, and is tried again later.

A passing run of a set that only reports adds nothing to the conversation; a failing one that no
trigger queues a task for, as none ships, adds a notice quoting the same last 10 lines of the
output, so you can read them however the panel has moved on since: `benchmarks reported:
Benchmarks failed. Its output ended:` followed by them, or `benchmarks reported: Benchmarks failed,
with no output` when there was none. The notice is left out when a trigger queued a task for that
failure: the task carries the output. A trigger that a guard holds back, or that only runs another
set, queues none, so the notice is given.

A cancelled run adds the notice `benchmarks cancelled.`, and a run git couldn't start reports the
error `benchmarks couldn't run: ` followed by git's reason. `orbit.agent.domain.verification` words
all three messages, with `word_set_failed`, `word_set_cancelled` and `word_set_unrunnable`.

## Hidden output

A hidden set's run shows its steps' states in the panel as any other, but never its output: the
panel's `output` and the snapshot's `steps_output` stay empty. Its notice names only the failed
steps, in order, `acceptance reported: Acceptance tests, Edge cases failed. Its output is hidden.`, and a `set_finished` trigger's
`{output}` is `Acceptance tests failed. Its output is hidden.`, so no lens or merge pass sees it either.
A run withholds its output if its set was hidden when it started or is hidden as it ends, a failing
setup command included, and a panel keeps none once the set is hidden. A hidden set that holds
merges keeps its hold with no output, and its fix asks the coder for the behaviour the step checks
without quoting the command or its output (see [Merge holds](merge-holds.md)). Spans of any set
carry the step names and results only. `orbit.agent.domain.verification` words these with
`word_run_failure`, `word_run_report` and `word_fix_report`, which give a shown set's wording
unchanged. The [hidden scenarios plan](../plans/00112-feature-hidden-scenarios.md) records the
requirements (decisions 18 and 27).

The [check sets and merge holds plan](../plans/00041-feature-check-sets-and-merge-holds.md) records
the requirements.

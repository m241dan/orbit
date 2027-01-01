---
type: concept
title: Verification steps
description: The task checks orbit runs when an agent claims its task is done, their format in .orbit/config.toml, the checks a task's own work adds, the test files a fix's new tests are found by, the paths that narrow which run, the verification panel, and when verification is skipped.
covers:
  - src/orbit/agent/domain/verification.py
  - src/orbit/agent/domain/check_reuse.py
  - src/orbit/agent/application/run_window.py
  - src/orbit/agent/application/container_processes.py
  - src/orbit/agent/domain/stray_processes.py
  - src/orbit/agent/domain/step_images.py
  - src/orbit/agent/application/container_steps.py
  - src/orbit/agent/domain/checks.py
  - src/orbit/agent/domain/added_checks.py
  - src/orbit/agent/application/work_checks.py
  - src/orbit/agent/domain/inherited_env.py
  - src/orbit/agent/application/verifier.py
  - src/orbit/agent/application/check_slots.py
  - src/orbit/agent/external/checks.py
  - src/orbit/agent/external/workspace.py
  - src/orbit/agent/domain/path_globs.py
  - .orbit/config.toml
  - tools/side-by-side.sh
---

# Verification steps

When an agent claims its task is done, orbit runs the task checks (the verification steps in no
set, below) in the working directory, in order, stopping at the first failure. While that happens
the task shows 🔍, the conversation notes each step as it starts and ends, and the panel under the
task list shows each step's progress on the current task (⏳ pending, ◜ running (spinning) with its
elapsed time, ✅ passed, ❌ failed, 🛑 cancelled, ⏩ skipped, 🔁 reused). Each step is a command
that must exit successfully. A failure goes back to the agent to fix (see
[Fixing failed checks](fixes.md)). Verification first refuses a change to the `[spec]` setting
and, in a project with a spec folder or for a task that carries proofs, to the spec folder, then
runs the task's proofs, each followed by its hidden variant, if it has one (see
[Hidden variants](../reviews/proofs.md#hidden-variants)), then the fix's own new tests at the commit before it (see
[Test files](#test-files)), before the task checks (see
[Finding proofs](../reviews/proofs.md#verifying-a-claim)). In a project whose spec folder has
Orbit's marker, or for a task whose proofs bring a folder command, `Spec lint` and `Spec tests` run
the folder's commands before the task checks, and `run_check` offers them first (see
[Spec lint and Spec tests](../reviews/proofs.md#spec-lint-and-spec-tests)).

## Reused steps

When the agent ran the checks itself with `run_check` as the last thing before `complete_task`,
verification counts those passes instead of running the same steps again. A step is reused only
when Orbit can show its pass is the run verification would make now:

- Orbit ran it for this agent, in this run, and it passed, with no failing run of it since the
  agent's last other tool call.
- It ran in full: a pass of a step given `ORBIT_CHANGED_SINCE` (see the `narrows` field in
  [The format](#the-format)) ran only what the changes affect, so it's never reused, though a
  later full pass of the step, such as a `run_check` with no step makes, still is.
- Nothing but Orbit's own `run_check`, `get_task` and `report_progress` calls, and the runtime's
  read-only tools, came between it and `complete_task`, and no other call was still running when
  it started. Each launcher names its read-only tools, the built-in ones that can't write files or
  start processes, by the names its stream reports, as `read_only_tools`: Claude Code's `Read`,
  `Grep`, `Glob`, `TodoWrite`, `TaskCreate`, `TaskGet`, `TaskUpdate` and `TaskList`, and Kiro's
  `read`, `fs_read`, `glob`, `grep`, `read_file`, `list_directory`, `file_search` and
  `grep_search` (its 2.x and 3.x names). Any other tool, Bash, Edit, Write, Orbit's `run_command`, a
  subagent and a tool Orbit doesn't know included, still clears the checks before it.
- The files git sees are the same as when it ran, before and after it, and it ran the step's
  command as configured, in the environment verification runs in, from the same slice digest
  (see [In the habitat](#in-the-habitat)).
- Every step picked before it was reused too, each run before it, in the configured order.
- The agent left no process of its own running at `complete_task` beyond those it had at its first
  `get_task`, and the stream reported that `complete_task` call's start within five seconds.
  Each turn starts in a container of its own, so a run counts every process in the turn's
  container, listed through the runner's [`processes`](../habitats/runner.md#the-wire) request; the
  baseline is retaken at each turn's first tool call of any kind, as each turn is a new
  container, so whatever the agent starts in the turn is a stray. A first call to one of Orbit's
  tools scans it before it's answered; a first call to any other tool, such as Bash, or even a
  read-only one such as Read, may have
  started processes before a scan could land, so the turn reuses nothing, nor does one in which
  such a call starts while its baseline is being scanned. Orbit's tool calls and the stream
  arrive by separate channels, so the baseline is trusted only once the stream reports the start
  of the call that took it, the turn's first start of one of Orbit's tools: a foreign start
  reported before it reuses nothing even when the scan has landed, and a claim waits for that
  start, within the same five seconds, as for its `complete_task` start. A scan that fails, or
  finds the container gone, reuses nothing. The processes Orbit itself started in the turn's
  container, Kiro's [forwarder](../runtimes/kiro-acp-runner.md#the-forwarder), and every process
  whose chain of parents within the scan reaches one, such as the `nc` the forwarder forks for
  each connection to Orbit's tools, aren't strays (`find_strays` in
  `orbit.agent.domain.stray_processes`, the parent pid each process carries not part of its
  identity). They're told by the process Orbit started, its pid and start time as the container
  sees them, which the runtime hands the turn's run window through the launch's
  `note_own_process` (a note from an earlier turn is ignored), never by program name: an `nc` the
  agent starts under its own shell still counts, and so does a process whose parent has left the
  scan or isn't known, as from an older runner. A turn that never learns its forwarder's process,
  as when it's cancelled first or the forwarder's report of itself doesn't come, leaves nothing
  out.

An agent that may run checks is asked, in `get_task`'s reply and in each fix reply, to make a
`run_check` with no step its last call before `complete_task`, so that one call makes the whole
ordered run reuse needs (see [How an agent runs a task](../tasks/agents.md)).

A `run_check` with no step counts as one call per step it ran, in the order it ran them, the
failing or killed one included, each with its own command, result, trees and environment, all
taking that call's place among the agent's calls and started as that call was. A pass cancelled
or ended before it finished counts for nothing.

Reuse stops at the first step that misses any of these; verification runs that step and the rest
as before, in order, stopping at the first failure. A reused step shows 🔁, counts as passed
everywhere a pass counts, and never looks like a fresh pass: the conversation doesn't note it
starting, as it doesn't run, and notes its end as `🔁 Verification reused: <name>` in the web app,
where a step that ran reads `✅ Verification passed` or `❌ Verification failed`. An agent that exits without calling `complete_task`, a
[named set](check-sets.md) and the recheck before landing reuse nothing, and a fix task or a fresh agent starts with no runs of its own to reuse. The rule and why
each condition holds are in [Check reuse](../plans/00068-feature-check-reuse.md).

For a claim, verification also works out why reuse stopped short of the picked steps, if it
did, as one reason with a detail, checked in this order: `no_baseline` (no baseline was taken,
its scan or the scan at `complete_task` failed, or the turn opened with another tool, named,
even when that tool's start is reported while the claim waits for its own),
`completion_not_seen` (the `complete_task` start wasn't reported within five seconds), `strays`
(processes left running, listed by command line, or as `pid N` when the runner reported none, at most five, each cut to 80 characters, then
`and N more`), `foreign_in_flight` (another tool, named, was running), `window_empty` (another
tool, named, came after the last check, which it cleared), then, for the first picked step not
reused, named: `no_run`, `run_failed` (any run of it failed, narrowed or not), `narrowed` (its
only passes were given `ORBIT_CHANGED_SINCE`), then, judging its latest full pass,
`command_changed`, `environment_changed`, `tree_changed` (its run changed the files, they changed
since, or they couldn't be told) or `out_of_order` (it ran before the step before it). The first step whose only good run started while another tool
was running gives `foreign_in_flight`, naming that tool. The reason only explains what the rule
above decides.

A task that carries proofs, or whose appeals agreed changes to the spec folder (see
[Appeals](../reviews/appeals.md)), reuses nothing at all: its claim's reuse is stopped with the
reason `proofs` (`stop_for_proofs`), so every check, its proofs included, runs fresh against the
folder that lands, and the note reads `Every check runs fresh: this task carries proofs.`

Before any step runs, such a verification notes in the conversation how many checks it reused and,
if not all, why no more, such as `Reused 3 of 3 checks.` or
`Reused 1 of 2 checks: the files changed since Unit tests ran`, and records the count or the
reason on the task's span as `orbit.verify.reuse`, with the detail as `orbit.verify.reuse_detail`
and the number of strays as `orbit.verify.reuse_strays`; the strays' commands appear only in the
note, never on the span (see [Task spans](../telemetry/task-spans.md)). The note is `word_reuse`'s, in `check_reuse`. A
verification with no claim, and one skipped, note and record nothing of reuse.

A verification, like an agent's `run_check`, holds one of the server's check slots while it runs
(`max_checks`, 2 unless set, across every workspace served), once it holds its containers' memory
limit, so it never holds a slot while it waits for memory. While every slot is taken, it waits
in line first, and the task shows `⏳ waiting for checks: 2nd in line` (see
[Taking turns](../tasks/taking-turns.md)); the steps, their order and stopping at the first
failure are unchanged once it runs.

## How a step starts

Every step runs in a container (see [In the habitat](#in-the-habitat)). Each step's command
starts through the `Spawner` port in the container place it's given (see
[The backend's code](../development/backend.md)), in the directory the step runs in, with only
`NO_COLOR=1` (`STEP_ENV`, in `orbit.agent.domain.inherited_env`) beside the image's own
environment, never orbit's, and `ORBIT_CHANGED_SINCE` for a step that narrows, run by an agent's
`run_check` that names it (see [The format](#the-format)). `build_step_runner` (in `orbit.agent.external.checks`) builds the
step runner over the spawner the CLI gives every agent too; a place naming an `output_file`, as a
`run_command`'s does, has the step's output and errors written to that file in the container
rather than returned (`build_redirected_command`, see
[A command in a Forge pod](../habitats/runs.md#a-command-in-a-forge-pod)); everything a step started is stopped when it ends, and
`classify_step_exit` (in `orbit.agent.domain.verification`) says how it came out from its exit
status and output: passed on 0, killed on SIGKILL, failed otherwise, with `No output; exit status
N.` in place of output it didn't print, keeping what it did print, blank or whitespace, as
`printed` on `StepFailed` and `StepKilled`. A failed step's result (`StepFailed`) carries its exit
status beside its output, none for a step that couldn't start, so a step that failed for want of
a program can be told from one that failed otherwise (see
[Habitat needs](../habitats/needs.md#a-missing-program)), and its `unstarted_cause`, `step` unless
orbit couldn't prepare a hidden step's files or workroom, when it's `unprepared` (see
[Check sets](check-sets.md)).

The spawner is a `ContainerSpawner`, which starts the step through the habitat runtime (see [The runner](../habitats/runner.md#the-client)); a
runtime that fails to start it, as it opens the process or by refusing it once it's waited on
(an unknown container, a directory outside the runner's roots, Podman failing the exec), fails the
step as a program that can't start does, its output carrying the runtime's message. The runner
pipes a container step's stdout and stderr apart, so its output is its stdout followed by its
stderr rather than the two interleaved. The habitat proof runs steps the same way, `setup` and
the task checks (see [Building a habitat](../habitats/building.md)), and so does every
verification, below.

## In the habitat

Each agent run notes, as it starts, the
slice digest its workspace's habitat was last proven on (`choose_step_image`, in
`orbit.agent.domain.step_images`; a habitat being rebuilt keeps its last proven digest), or, for
a run in the coder's tree in a workspace whose commands run in Forge pods, the one proven for the
work's own recipe (see [Recipe images](../habitats/records.md#recipe-images)). Its
task's verification and its agent's `run_check`s then run every step in a fresh container of its
own from that digest, through `StepImages` and `run_step_in_container` (in
`orbit.agent.application.container_steps`), the helper the habitat proof uses too: as the mapped
user, with the run's checkout as an overlay at its own path, so no step sees another's writes,
the workspace's mirror read-only at its own path, on the workspace's run network with the
variables sending its traffic through the gateway's proxy (see
[Network modes](../habitats/network.md#through-the-proxy)), working in the checkout. Those
variables are found once per run, as its first step starts (`RunEnv`), and given to all its
steps, a check set's setup included, so a run of any length asks the gateway once and the next
run asks afresh; when the runtime refuses or fails the gateway, every step of that run fails with
the runtime's message. A step run with `ORBIT_CHANGED_SINCE` (`CHANGED_SINCE_VARIABLE`) gets it
beside those variables: `StepImages.make_runner` takes it in its `added` parameter, an
`AddedVariables`, and every container of that runner carries it, a run again after the system
killed the step included. `AddedVariables.others` adds others beside the run's the same way, as a
background round's `ORBIT_BACKGROUND_SECONDS` (see
[Background sets](background-sets.md#where-a-round-runs)), though a sealed container gets
neither `ORBIT_CHANGED_SINCE` nor those others. The tree it names
was written into the checkout's own repository, which the container sees through its overlay, so
`git diff --name-only "$ORBIT_CHANGED_SINCE"` lists the files changed since inside it.
A proof's hidden variant and a hidden set's steps are the steps that run otherwise: their
containers are sealed (`DigestSteps.isolation`), with no network, no test Podman, none of those
variables and no writable bind that outlasts the run, such as a set's kept directory (see [Hidden variants](../reviews/proofs.md#hidden-variants) and
[A hidden set's run](check-sets.md#a-hidden-sets-run)); a hidden set's setup runs unsealed.
Each container is stopped as its step ends, however it ends; one that won't stop is recorded on
the span as `orbit.habitat.cleanup_failed` and leaves the step's outcome as it was. A step
cancelled while its container starts waits for the start, stops the container started and is
still cancelled, as a turn's container is (`enter_container`, in `cleanups.py`, starts and stops
both). A container that can't start fails its step with the runtime's message.
When the project sets `[habitat] check_tmp_mb` (see
[The habitat](../configuration/project-config.md#the-habitat)), each step's container, the
habitat proof's included, has an in-memory `/tmp` of that size (`choose_tmp_size`, in
`orbit.agent.domain.habitat_proofs`, read as the workspace opens); an agent's turn container never
does.

The environment check reuse records for each pass is that digest, `digest:<id>`, or `refused` for
a step that couldn't run, so a pass from another digest is never reused. The recheck
after a rebase and [named sets](check-sets.md) run the same way from the habitat's current
proven digest, the recheck in the coder's checkout and a set in a checkout of the base made from
the mirror for its run, never in a worktree of your repository, the set's setup mounting that
checkout writable so what it installs stays for the steps. Named sets, proofs and background
rounds share that sequence through `StepImages.run_set_up`: given a `SetUpCheckout` (the image, the
commit, the checkout's name, the kept directory, if named, and the setup, if any) and a
`SetUpWork` (a maker of runners taking the mount mode, the steps, and what wraps the setup and
steps, such as a check slot's hold), it binds the kept directory in, makes the checkout, runs the
setup alone in a `writable` container and, only if it passes, the steps with `overlay` runners,
returning the setup's `SetupUnpassed` outcome or what the steps returned. The habitat's proof
replaced the
[startup check](startup-check.md).

The workspace host builds this one `StepImages` as it's wired, from the habitat's detection,
the habitat runtime and the checkouts and mirror it's given, and hands the same value to the
verifier and to the named sets' runs, so both always run their steps in the same place. It reads
the habitat's record afresh as each run starts, so a habitat proven while the workspace is open
is used without reopening it.

While the workspace's habitat was never proven, no step runs: each fails with `This repository
has no proven habitat yet; build one first.` Orbit serves no workspace outside a git repository
(see [Where tasks run](../tasks/worktree.md#outside-a-git-repository)), where there'd be no
mirror to check out.

## Steps the system killed

A step ended by SIGKILL is the machine's failure, not the code's: most likely the OOM killer took
it (see [The server settings](../serving/server-settings.md)), though orbit can't tell that from
any other sender, so every SIGKILL counts, including one you send. Its output isn't sent to the
agent and no fix is asked for. The conversation says `Unit tests was killed, likely out of
memory; it runs again once no other check runs (retry 1 of 2).`, and the run, keeping its own
slot, waits until no other check run holds one, letting none start meanwhile, then runs that step
again; the steps before it aren't run again. A retry that passes or fails as usual carries on as
any step does. After 2 retries that are also killed, a task's verification ends the task as
failed (❗) with the reason `Unit tests was killed, likely out of memory`, keeping its work as a
failed task's is, with no fix task (see [Fixing failed checks](fixes.md)); an agent's
`run_check` gets that line as the step's result, and a set's run reports it as its failure,
raising none of its triggers, so no fix is queued for it either, unless a hidden set's later
step failed for real, which the run then reports as its failure instead. Cancelling the task while it waits to run again stops it, as other waits do.
The panel shows a killed step ❌, and telemetry records `killed` as the step's result, and as the verification's or the set's
run's.

## The format

The steps come from the project's `.orbit/config.toml`, one `[[verification.steps]]` table each, run
in the order listed. Each needs a non-empty `name` and `command` (the program and its arguments,
run without a shell):

```toml
[[verification.steps]]
name = "Ruff lint"
command = ["uv", "run", "ruff", "check"]
```

A step that sets `set = "<name>"` joins a named set instead. The steps in no set are the **task
checks**: they verify every task, an agent's `run_check` and its task's list of checks take only
them, after the spec steps of a project with a spec marker (see
[Spec lint and Spec tests](../reviews/proofs.md#spec-lint-and-spec-tests)) and before those
the task's own work adds (see [A check the work adds](#a-check-the-work-adds)), and the habitat's
proof runs them (see
[Building a habitat](../habitats/building.md)). A set runs only when a trigger names it
with `checks = "<name>"`; sets and their settings are in [Check sets](check-sets.md). A project with
no `set` anywhere has only task checks. The planner is told the task checks' names with its turns
(`Orbit note: orbit verifies each task with these checks, in order: …`, each name quoted in
backticks), and how to set them up is in [Setting up verification](setting-up.md).

A step may set `narrows = true` (it's `false` by default) to say it can run only what a change
affects. Then an agent's `run_check` naming the step gives it `ORBIT_CHANGED_SINCE`, the id of the
git tree the task's changes start from, so it can test just those: the task's start tree, or for a
fix its chain's start, the same start the step's `paths` are diffed against (see
[Steps for some paths](#steps-for-some-paths)). The variable is passed only when that start is
known and the files have changed since it (`choose_changed_since`, asked through
`Verifier.find_changed_since`), so an agent's first look at the checks, or a fix whose target is
unknown, runs the step in full; a step the system killed and run again keeps it. Verification, the
habitat's proof, a named set's run, the recheck before landing and a `run_check` with no step
always run the step in full, without the variable, and a step without `narrows` never gets it. A
step in a named set may set it, to no effect. A pass given the variable is never reused (see
[Reused steps](#reused-steps)).

## A check the work adds

A task's work may add task checks to `.orbit/config.toml`, or edit them, and each must pass on
the claim that adds it, not only from the next task on. When the work in the coder's checkout
changes the file since the commit it shares with the base, the claim reads it as the work writes
it (`WorkCheckReader`, through `Checkouts.read_files` and the `LoadChecks` port, which loads the
text as `read_checks` would the file, user config and all, into `Agents.load_checks`, but opens
no file in the checkout: the roles' instructions and the triggers' prompts stay as the text
writes them, a `.md` name unread, and no project skill is read, so the work's config can't make
orbit read a file outside the checkout, a symlink or a FIFO. What `read_checks` would refuse
without reading is still refused here, by stat alone: a `.md` instructions or prompt name that's
missing, that resolves outside the checkout, as a symlink out of it does, or that isn't a regular
file, as a FIFO isn't (`confirm_texts`), worded alike whether or not a file outside exists; a
`[[skills]]` path that's missing or escapes the checkout (`check_skill_paths`); and a
`[habitat] check_tmp_mb` past the user config's `[habitats] memory_mb`. So a work's config that
would leave every later read of the workspace failing once it landed fails its claim instead) and
compares its steps with those of the config at that shared commit (`find_added_checks`), read
through `Checkouts.read_committed_file` and loaded the same way, an absent file as an empty one:
a step that's new, or whose command, paths, narrows or set differ from the shared commit's step of
the same name, is added. So a base that dropped or edited steps since the work started adds
nothing to the work's claim; only the work's own changes count. When the shared commit's config
doesn't load or is past the cap, the work's steps are compared with those configured now. The
claim then runs every configured step as before, one the work removes included, and after them
each added task check as the work writes it, its `paths` picking it as any step's do, in the same
image and check slot; a failure fails the claim as any step's does, naming the step. An added or
edited step that names a set isn't run this way, and the claim's reply ends saying so (``Not run:
`Soak`, added or edited in .orbit/config.toml, name a set; …``). A file that doesn't load, or
holds more than 1,000,000 bytes (`MAX_CONFIG_BYTES`), fails the claim before any step runs, as a
failed step named `.orbit/config.toml` whose output is the load error; so does a file git can't
read, the work's or the shared commit's (`git couldn't read it: <git's message>`), and a
`run_check` meanwhile runs the configured steps with that same note at the end of its reply. Only
those reads count against the config: git failing before Orbit knows whether the work changed the
file, finding the base (`CoderTree.base_commit`), syncing the mirror or listing the work's changes
(`Checkouts.read_files` raising `TreeFailed` rather than `CopyFileReadFailed`), is Orbit's failure,
not the work's. The claim then keeps the work unchecked with no fix attempt spent, as when Orbit
can't make a checkout of its own, and a `run_check` or `get_task` meanwhile is refused naming
git's message (`Orbit couldn't tell from git what your work changed, to list its checks: …`,
`word_steps_unlisted`), with no `.orbit/config.toml` note, the run carrying on and the refused
`run_check` running nothing. A claim reads the work's checks once: a failed step's fix ask lists
the steps `run_check` can run from the checks the claim already read, so git failing after the
step ran can't cut the claim short. The recheck after a rebase at landing reads the work's
checks the same way, against the commit the work shares with the base it was rebased onto; a git
failure before the work's changes are known leaves the recheck unmade, the work staying on the
coder's branch (`Orbit couldn't tell from git what the work changed for the recheck after
rebasing, …`; see [How work lands](../tasks/landing.md)). `run_check` lists and runs the added steps by
their names beside the configured ones (the work's own when it edits one), and naming an added
set step replies that `run_check` doesn't run set steps. Work that leaves the file alone is
verified as before, and once the work lands its checks are reloaded and the next task runs them
as configured ones (see [Checks reloaded on landing](reloading-checks.md)). Reviewers still judge
whether a change weakens a check. This holds in every workspace with a coder's checkout.

## Steps for some paths

A task check may set `paths`, globs of the repository-relative paths it checks, matched as a
trigger's `paths` are (see [Path filters](../triggers/paths.md)): `*` within one directory, a part
that's just `**` for any number of them. A task's verification then runs it only when the task
changed a file one of them matches, between the tree it started with and the tree it ended with;
a step without `paths` always runs, so a config with none behaves as it always has:

```toml
[[verification.steps]]
name = "Docs (okflint)"
command = ["uv", "run", "okflint", "validate"]
paths = ["docs/**"]

[[verification.steps]]
name = "Unit tests"
command = ["uv", "run", "pytest"]
paths = ["src/**", "tests/**", "pyproject.toml"]
```

The steps picked still run in the order listed, stopping at the first failure. When orbit can't
tell what a task changed (outside a git work tree, or git failed), every step runs. A fix task's
steps are picked by what changed since the user's task at the start of its chain of fixes began,
not just by the fix's own edits, since passing the fix lands that task's work too: a step the
task's changes called for but that never ran, because an earlier one failed, runs for the fix. A
fix of a fix diffs from the same start. A fix also runs the step it fixes, whatever its `paths`.
Orbit records both, the step and the start, as it queues the fix; a pair's fix of parked work
(see [Paired tasks](../habitats/pairs.md)) fixes no one step, so every step runs for it, and Orbit
records its start as the fix starts instead: the commit its lane brings the parked work back onto,
which a fix of it keeps. When it doesn't know them, as
after a restart or without a way to tell the tree's state, every step runs. A fix of a fix whose
chain orbit didn't record, as after a reset, doesn't take its own start for its chain's, which
would skip steps the user's changes called for: its start counts as unknown. A glob no git path can
match, such as `src/` or `./src/**`, is refused at load, naming the step (`step 2 (Unit tests)
paths: "src/" can never match a git path, …`). An agent's
`run_check` follows the same rule: once the tree differs from the one its task started with, a step
verification wouldn't run for the changes so far isn't run, and the agent is told it's not needed.
Before its first change it may run any step. A `run_check` with no step runs, in config order,
the steps verification would pick now, with the same `Verifier.choose_steps` it picks with: those
the changes since the task's start call for, or since its fix chain's start, plus the step a fix
fixes. `Verifier.run_pass` picks and runs them, on the same loop as `Verifier.check`'s steps
(`run_until_unpassed`), each step through `Verifier.run_from`, the one method a single-step
`run_check` runs its step through too, which runs it under its own check slot and writes the tree
after it. It stops at the first step that doesn't pass, costs one run however many steps it runs, and
replies with each picked step passed, failed with its output, killed, or `not run`; when no step is
picked it says none is needed for the changes so far, and still costs its run. Verification
reuses its steps as it would separate checks (see [Reused steps](#reused-steps)). A set's run and the habitat's proof run their steps
whatever their `paths`.

## Test files

`[[verification.test_paths]]` names the project's test files and the command that runs some of
them, for checking that a fix's new tests fail before it (see
[Finding proofs](../reviews/proofs.md#new-tests-fail-before-the-fix)). Each entry has `paths`,
globs of test files matched as a step's `paths` are, and `command`, the program and its
arguments that run the new files of those, their paths appended, from the repository's root:

```toml
[[verification.test_paths]]
paths = ["tests/**/test_*.py"]
command = ["uv", "run", "pytest", "-q"]

[[verification.test_paths]]
paths = ["web/**/*.test.ts"]
command = ["npx", "vitest", "run"]
```

A file is run by the first entry it matches. There are none by default, and then the check is
skipped. An entry with no paths, a glob no git path can match, or an empty command is refused at
load, naming the key (`verification.test_paths.1.paths: Value error, give at least one glob of
the project's test files`, `verification.test_paths.1.command: Value error, give the program that
runs the tests and its arguments`). The entries reach the verifier with the rest of the checks
(`ConfiguredChecks.test_paths`), so a landed change to them applies from the next claim on.
Orbit's own `.orbit/config.toml` sets one entry, for its Python tests (`tests/**/test_*.py`,
run with `uv run pytest -q -n 0`), and none for the web app's Vitest tests, as the web test
command's coverage thresholds would fail a run of one file.

## Orbit's own steps

Orbit's own [`.orbit/config.toml`](../../.orbit/config.toml) lists nine. Six run as every task's
checks, quick ones first so a failure shows up in seconds; the container tests run only for a task
changing the code that runs containers, and the three `Web` steps that run the web
app's own tools carry `paths = ["web/**", "schema/**"]`, so only a task changing the web app or the
schema runs them (see [The web app's code](../development/web-frontend.md)). The two quick steps
run their commands at the same time in one container through `tools/side-by-side.sh`, which takes
each command as an argument, counts those that passed and shows every failure's output, so an agent
sees all it has to fix at once:

1. Quick checks:
   - `uv run ruff check` and `uv run ruff format --check`, lint and format.
   - `uv run okflint validate`, which checks this docs bundle.
   - `uv run mypy`, strict types, over `src`, `tests`, `skills`, `tools` and `benchmarks`.
   - `uv run lint-imports`, the import contracts.
   - `uv run lizard src tests tools web/src web/e2e web/e2e-stack -x '*/generated.ts' -w -C 6 -L 100`.
     Every function, tests and the web app's included, its browser journeys and full-stack test
     too, must have a cyclomatic complexity of at most 6 and at most 100 lines. The limit of 5
     parameters is held by a test rather than Lizard: `tests/test_contracts.py`, which the
     next command and the unit tests run, checks every function in `src` and `tests` with the rule
     `tests/test_parameter_limit.py` pins, leaving out
     a method's `self` or `cls` and a bare `*`; a CLI command, in `orbit.cli` or `orbit.__main__`, may pass it with
     `# #lizard forgives(parameter_count): <why>` on its signature.
   - `uv run pytest -n 0 -q tests/test_contracts.py tests/test_parameter_limit.py
     tests/test_docs_links.py`, the function-name, parameter-limit and docs-links tests, so a name
     or parameter failure shows in seconds; with no `paths`, they also read the web app's sources,
     its docs and the log, which the unit tests' paths leave out.
2. Web quick checks: `npm --prefix web run lint`, Biome's lint and format; `npm --prefix web run
   typecheck`; and `npm --prefix web run protocol:check`, failing when
   `web/src/protocol/generated.ts` differs from what the schema generates.
3. Unit tests with 100% coverage: `uv run python tools/affected_tests.py`, with
    `narrows = true`. Without `ORBIT_CHANGED_SINCE` the script runs exactly
    `pytest -m "not podman" --durations=25 --durations-min=0.5 --cov --cov-fail-under=100`;
    given it, in a coder's `run_check`, it runs only the test modules the changes affect, also
    showing the slowest tests, its output starting `Affected tests only (N of
    M modules); verification runs the full suite.`, and fails unless each changed source module
    is 100% covered. Either way it leaves out the tests marked `podman`, which "Container tests
    (real Podman)" runs; a narrowed run whose picked tests are all `podman` ones collects none
    (pytest's exit status 5) and passes on to the coverage check. Orbit never passes `ORBIT_CHANGED_SINCE` to verification, so verification still runs
    the full suite at 100% ([Developing orbit](../development/setup.md) has the picking rules).
    It runs for every path but the web app's own: its `paths` list each top-level directory but
    `web/`, the root's files, the docs but `docs/web/` and `docs/log.md`, and what Python's tests read of the web
    app, `web/package.json`, `web/package-lock.json` and `web/src/link/`. A task that changes
    only the web app, its docs and the log skips it, the longest check in the
    habitat; `tests/test_config_file.py` holds every tracked file to these paths or to the
    web app's and log files Quick checks' tests read (`web/**`, `docs/web/**`, `docs/log.md`),
    so a new top-level directory fails until it is listed.
4. Container tests (real Podman): `sh tools/container-tests.sh` followed by every test module
    holding tests marked `podman`. The script fails, naming what's missing, unless
    `ORBIT_PODMAN_TESTS=1`, `ORBIT_PODMAN_USERNS_TESTS=1` and non-empty
    `ORBIT_TEST_CONTAINER_HOST` and `ORBIT_TEST_SCRATCH` are set, the variables the runner gives
    check containers with `[habitat] test_podman` (see [The test
    Podman](../habitats/runner.md#the-test-podman)), so a missing test Podman fails the step
    rather than skipping every test. Then it runs `uv run pytest -m podman --no-cov -n 4 -q` over
    the modules: every `podman` test, the user-namespace ones included, without coverage, on 4
    workers. It doesn't narrow, and runs only for changes its `paths` name, wide on purpose: name
    patterns under `src/` for the container, runner, Podman, habitat, egress, gateway, runtime,
    mount and checkout code, `deploy/**`, `.orbit/**`, `pyproject.toml`, `uv.lock`, the script, the
    `podman` test modules and their helpers, `tests/conftest.py`, and single files for the other
    modules they import. `tests/test_config_file.py` holds its `paths` to every test module marking
    tests `podman` and every `orbit` and `tests` module that such a module, `tests/real_podman.py`
    or `tests/conftest.py` imports directly, and its command to every test module marking tests
    `podman`, so a new import or module fails until it is listed.
5. Web tests with 100% coverage: `npm --prefix web run test`
6. Web browser tests (Playwright): `npm --prefix web run e2e`, the web app's browser journeys in
    headless Chromium, which needs Chromium's system libraries on the checking machine (see
    [The web app's code](../development/web-frontend.md#browser-tests)).

Three more belong to named check sets, so no task runs them (see [Check sets](check-sets.md)):

- Benchmarks, `sh tools/benchmarks.sh /work/.orbit-kept`, runs the hot paths' benchmarks in
  `benchmarks/`, in the `bench` check set, which the `bench` trigger runs every 10 commits. The
  first run saves its timings as the baseline in the directory
  [kept for the set](check-sets.md#a-sets-run) and passes; each later one fails on a mean more than
  10% slower than it.
- Web benchmarks, `npm --prefix web run bench`, runs Vitest's benchmarks in `web/bench/`, in the
  `bench` check set too: a live event across the whole app and the conversation's timeline
  derivations, the conversation alone over 5,000 entries, building the task list's rows over 1,800
  tasks, grouping the Reviews tab and Flow's drawings on a task event (see
  [The web app's code](../development/web-frontend.md#benchmarks)).
- Web full-stack test (Playwright), `npm --prefix web run e2e:stack`, runs the web app against a
  real `orbit web` and `orbit serve`, in the `stack` check set, which the `stack` trigger runs
  every 10 commits and you can fire by hand (`Full-stack test`). It doesn't hold merges:
  when it fails, the `stack-report` trigger asks the `tests-reviewer` to report what broke as
  findings (see [The full-stack test](../development/web-frontend.md#the-full-stack-test)).

## Without task checks

With no task checks configured, tasks run all the same, and their work lands unverified: each
task's verification is skipped (`⏩ Verification skipped: no verification steps configured`), and
nothing is held back, in the work lane or the lanes that start by themselves, so a task a trigger
queues, such as a super review, runs as it would with checks. The conversation says so at startup
(`No verification steps — work with the planner to set them up.`), and the verification panel says
the same while no steps are reported (see [Setting up verification](setting-up.md)). A trigger's
`when = { verification = "missing" }` matches then, and `"configured"` once there are task checks.
A task given spec steps (see [Spec lint and Spec tests](../reviews/proofs.md#spec-lint-and-spec-tests))
is verified with those alone.

## When verification is skipped

Verification is skipped for tasks run at the workspace level `none`, for tasks that changed no
files (but for a fix task, whose passing completes the task it fixes, so it's always verified), and
for an agent that stopped without changing anything since its last failed check (that one falls
back instead; see [Fixing failed checks](fixes.md)). Orbit compares the content of the files git
sees (tracked, plus untracked ones that aren't ignored), not their sizes and modification times: it
writes the working tree as a git tree through a temporary copy of the index, made with the
index's timestamps so git rehashes the same entries it would for the index itself, leaving the
repository's own index untouched, and compares the trees' ids. So a file rewritten with the same
content is no change, while a changed byte, a changed mode, a new file or a deleted one is. Outside
a git work tree, or when git fails, it can't tell, so it verifies. It's skipped too when task
checks are configured but none is picked for the files the task changed, as their `paths` match
none of them (`⏩ Verification skipped: no step checks the files changed`). A task that carries
proofs is never skipped for either reason, as its proofs must pass (`choose_verified_as`). A
skipped task still counts as done; the panel shows ⏩ for each step and the conversation says why.

The [step names in lists plan](../plans/00007-bugfix-step-names-in-lists.md) records why step names
are quoted, and the
[verification through the planner plan](../plans/00049-feature-verification-through-planner.md)
why verification is optional.

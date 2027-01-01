---
type: concept
title: Background sets
description: The switch that makes a check set a background set, run without a trigger, the server's background settings, what's refused at load, when a workspace is in use, the tool contract (round length and exit codes), where a round runs, how rounds take turns, how they're scheduled across the workspaces served, how a round shows as a checker agent you cancel in the agents pane, how Orbit reads a round's findings folder and reports each new problem once through set_finished, how the planner asks for a run with run_background_tests, how to add a kind or a language, and what the Catalog and orbit status show of each set's state.
covers:
  - src/orbit/agent/domain/checks.py
  - src/orbit/agent/domain/server.py
  - src/orbit/agent/domain/background_tests.py
  - src/orbit/agent/application/background_place.py
  - src/orbit/agent/application/background_runs.py
  - src/orbit/agent/application/background_findings_reads.py
  - src/orbit/agent/domain/checker_agents.py
  - src/orbit/agent/domain/background_findings.py
  - src/orbit/headless/status_report.py
  - src/orbit/agent/external/findings_folder.py
  - src/orbit/agent/application/kept_findings.py
  - src/orbit/agent/external/sqlite_background_findings.py
  - src/orbit/agent/application/background_reports.py
  - src/orbit/agent/external/skills/code-style/testing.md
---

# Background sets

A background set is a [check set](check-sets.md) meant to run as a background test while the
project is in use, rather than when a trigger fires. Its `[verification.sets.<name>]` table says
so with `background`:

```toml
[verification.sets.mutation]
background = true
```

- `true`: the set is a background set, switched on. Its `CheckSet.background` is `"on"`.
- `false`: a background set that's off, kept configured. `"off"`.
- left out: an ordinary set a trigger runs, as before. `"none"`.

A landed change to the switch reaches the sets in use as any change to `[verification]` does (see
[Checks reloaded on landing](reloading-checks.md)). In the `{checks}` description a background
set's line says `background on` or `background off` where an ordinary set's names its triggers,
such as `Set mutation: background on, reports`.

## What's refused

Each of these is refused at load, naming the setting, every problem on a line of its own:

- a set that says `background`, on or off, and also has `hidden = true`
  (`verification.sets.mutation.background: a background set's findings are shown to reviewers and
  coders, so it can't be hidden.`);
- a set with `background = true` and `holds_merges = true`
  (`verification.sets.mutation.background: a background set only reports, so it can't hold
  merges.`); a set that's off may still say `holds_merges`;
- a trigger whose `checks` names a set that says `background`
  (`triggers.nightly.checks: mutation is a background set, which runs without a trigger.`).

A background set has no trigger, so it gets no "has no trigger, so it never runs" notice.

## The server's settings

Two `[server]` settings of the user config (see [Server settings](../serving/server-settings.md))
govern background tests across the workspaces served: `max_background_tests`, how many run at
once, 0 by default for any number; and `background_tests`, true by default, whose `false` starts
none in any workspace and refuses every run asked for. Both take effect under `orbit serve` only:
the in-process backend of `orbit overview` runs no background test.

## When a workspace is in use

Background tests are to run only while their workspace is in use. A workspace is in use while a
task with the origin `manual` or `planner` is running (or verifying), and for one hour
(`IN_USE_WINDOW`) after the last one ended or the person's last message to it, whichever is
later. Tasks filed by reviews, triggers, the hidden scenarios' writer, arbiter and fixes, and the
background tests themselves don't count, running or ended.

After a restart a workspace isn't in use until one of those happens: tasks that ended before Orbit
opened the workspace don't count. `find_use_state` in `orbit.agent.domain.background_tests`
decides it, as `Working`, `RecentlyUsed` (with the time it lasts until) or `NotInUse`, and
`WorkspaceHost.find_use_state()` asks it with when the workspace was opened and when it last
accepted a message to one of its agents, both kept in memory only; a refused message counts for
nothing, and before the workspace is opened it's never in use.

## The tool contract

A background set's command learns how long its round is from the variable
`ORBIT_BACKGROUND_SECONDS` (`BACKGROUND_SECONDS_VARIABLE`), in whole seconds; a round lasts 30
minutes (`ROUND_LENGTH`), and the command should end by itself in that time. Orbit stops it a
minute (`ROUND_OVERTIME`) later if it hasn't, and that round counts as having more to do
(`overtime`).

Its exit code says how the round went. A set's steps run in order, setup first, stopping at the
first that doesn't exit 0, and `judge_round` makes of those outcomes a `RoundJudgement`: its
`RoundEnding` and, for `broken` alone, the output of the outcome that broke it as its reason:

- every step exits 0 (`FINISHED_EXIT`), or there are none: `finished`, done for this commit, so
  the test doesn't run again until the branch moves;
- the last step run exits 75 (`MORE_EXIT`): `more`, so another round follows;
- anything else, a step the system killed and a setup that didn't pass (75 included): `broken`.
  Orbit says so once (`word_round_broken`, which ends the reason with a single full stop) and leaves the set alone until the branch moves.

A round Orbit ends for a reason of its own, such as shutdown, a closed workspace, a storage halt
or a read-only takeover, is `stopped`: it settles nothing, and a test whose workspace is still
served may start again once it is ready. A round you cancel in the agents pane stays off until
the branch moves (`word_round_cancelled`). Switching a set off ends no round already started;
see [Scheduling rounds across workspaces](#scheduling-rounds-across-workspaces). A round shows
as an agent named `background-<set>` (`name_background_agent`); see
[The round's agent](#the-rounds-agent).

## Where a round runs

A round runs behind a port of its own, `RunRound` (in `orbit.agent.application.ports`): given a
`RoundRequest` (the workspace, the set's name, its steps and the round's length), it runs one
round on the latest commit of the workspace's branch, calls back once with a `RoundStart` (the
commit and the time) as the round really starts, and returns a `RoundEnd`: its `RoundEnding`, the
commit (none when it never started) and, for `broken`, the output of the step or setup that broke
it. Cancelling it stops the round, leaves nothing running and re-raises, whether it's still
waiting for memory or running. Nothing outside the place asks about containers or the machine.

The machine's place, `MachinePlace` (in `orbit.agent.application.background_place`), runs rounds
wherever this Orbit runs check sets, and `WorkspaceHost.run_background_round` uses it; a workspace
that isn't a git repository finds every round `broken` before it starts. A round holds no check
slot: it holds its container memory from `ContainerMemory.hold` directly, at the third rank,
`last`, as a round, for the whole round, so check sets and verification go first, and, once
`[habitats] pod_commands` lists a workspace, it never takes the room kept for a Forge pod (see
[Room kept for a Forge pod](../tasks/taking-turns.md#room-kept-for-a-forge-pod)); nor does it
count towards `[habitats] local_pods`, or wait for a place under it. Only once it holds that
memory does it read the branch's commit and start its time. It then runs in containers from the
proven habitat image, as a set's ordinary runs do, through the same `StepImages.run_set_up`: the set's kept folder (`kept-<set>`, `name_kept_directory` in `orbit.agent.domain.checker_agents`, shared
with those runs) bound in, a fresh checkout named `background-<set>` at the commit, the setup
first in a writable container, then the steps in overlay containers, to the first that doesn't
exit 0, each given `ORBIT_BACKGROUND_SECONDS`. A killed step isn't run again, so a round never
holds up other checks. The whole run races the round's length plus `ROUND_OVERTIME`; when that
ends first, the steps are stopped and the round is `overtime`. A checkout git can't make, or a
branch whose commit can't be read, is `broken` with git's reason.

## Taking turns

One kind on one project is one test (`BackgroundTest`). `is_due` decides from `DueInputs` whether
a test wants a round: never while `background_tests` is false, nor while the workspace is
read-only, halted for storage or has no proven habitat, nor when the test was `Settled` (finished,
found broken or cancelled) at the branch's current commit. Asked for, it's due whatever its switch,
on or off, and whether the workspace is in use; otherwise only a set switched on is, and only while
its workspace is in use.

`choose_starts` picks which waiting tests start: up to `max_background_tests` run at once (0 for
any number), never two rounds of the same test together. The test that has waited longest starts
first, ties going by workspace then set, so when a round ends and nothing else waits, the same
test starts again. At least a minute (`RESTART_GAP`) passes between two starts of the same test,
so a tool that ends at once can't spin; `find_restart_at` says when that gap ends.

## Scheduling rounds across workspaces

`BackgroundRuns` (in `orbit.agent.application.background_runs`), one per control plane, keeps the
due tests of every served workspace running. It sees each workspace as a `BackgroundWorkspace`,
which `WorkspaceHost` is: its background sets (`find_background_sets`, those whose `background`
isn't `"none"`, as Domain's `find_background_sets` finds them), its readiness
(`find_background_readiness`, from Domain's `find_readiness` of its `Writability`, `StorageState`
and `HabitatProof`: `read_only`, then `halted` for a storage halt, then `no_habitat` without a
proven habitat, else `ready`), its use state, its
branch's commit (`find_branch_commit`, the tree's base commit), its `RunRound`, `note`, which
publishes a `Notice` to it, and `publish`, which publishes any event to it. What it knows of each test, its `Standing`:
when it last became waiting, when its last round started and whether it's settled, is kept in
memory only, and forgotten when its workspace is removed. Domain owns every change to it:
`note_due` has a test not running wait from when it first became due and stop waiting once not
due, `start_round` records a round's start and ends the wait, and `close_round` applies its
ending; `find_waiting` hands `choose_starts` each test waiting. A test's wait so counts from when its last round ended, never
from before it, so one that finished or broke on a branch that moved during its round waits behind
those that waited while it ran.

A host reaches the rounds through one port, `BackgroundTests` (`kick_for`, `find_agents`, `cancel`
and `ask`), naming its own workspace on every call and passing itself as the `BackgroundWorkspace`
of the planner's ask. The control plane sets it to its `BackgroundRuns` when it serves the host;
until then it's `NoBackgroundTests`, which lists no agents, cancels none and refuses every ask with
`BACKGROUND_OFF_ANSWER`, as the desk's own default does.

One owner task, started with the plane and with no current span, looks at every workspace and
background set, asks `is_due`, reading a branch's commit only where a
test could otherwise be due (`can_be_due`, which is `is_due` without the settlement, so the two
can't drift), and starts what `choose_starts` picks, each round a task of its own
asking for `ROUND_LENGTH`. It looks again only when kicked or when its timer, the earliest moment
a test may start again (`find_restart_at`), a run asked for ends or a workspace stops being in use
(`RecentlyUsed.until`), comes round (`find_wake_at`); it never polls. A round ending kicks it, as
do a workspace added or removed, the caps changing, a host's first habitat detection ending and a
storage halt lifted, and, of a workspace's events, only those that can change the outcome
(`find_due_change`, which `BackgroundRuns.hear` asks for each event the plane delivers): a task's
or the task list's change, a landing (`TaskMerged`), a message, ownership taken or declined, a
habitat change and a storage halt's error.

`BackgroundRuns` keeps each workspace's last read branch commit in memory and reads it again only
when its workspace may have moved: a kick naming the workspace (`kick_for`), which its habitat
detection ending, a storage halt it lifts, its round ending and its being added give, and, of its
events, only those `find_due_change` says may have moved the branch (`branch`): a landing, a task
list change (a landing that reloads the checks is one), a habitat change (landing a habitat
proposal moves the branch, and publishes only that) and a change to a task that isn't running or
verifying, such as one ending. A change to a running or verifying task, a message, the read-only
state and a storage halt (`due`) only look again, reading no known commit. A task's change that
keeps the status and end the workspace's last event of that task carried, as a turn's usage does,
wakes nothing (`find_task_change`, from the `TaskMark` `BackgroundRuns` keeps per task it heard of,
noted from `TaskChanged` and `TaskListChanged` alike and forgotten when its workspace is dropped).

A look reuses each workspace's last one and looks again only at the workspaces that were heard
of or named by a kick, those it hasn't seen, and those whose time came since its last look
(`is_look_stale`): its recent use ran out, one of its tests may start again or a run asked for
ends. A kick naming none, as the caps changing, turning off, an ask, a drop and a round ending
give, looks at every workspace again. Of the workspaces it looks at, it looks once before reading
the commits and again after. A commit is also read for a workspace not read yet, dropped since, whose last read
failed, or that couldn't be due at the last look. A kick naming none, such as the caps changing,
reads no known commit again. The commits a look needs are read together, not one after another. A
branch moved by a commit Orbit didn't land counts from the next event of that workspace that may
move it.

Up to `max_background_tests` tests run at once, never two rounds of the same test together; a
round holds no check slot, and waits for container memory behind everything else. Skipped: a
workspace that's read-only, halted for storage or has no proven habitat, a set switched off or
ordinary, and a test settled at the branch's current commit.

Which rounds are cancelled is `is_round_unwanted`'s rule, in `orbit.agent.domain.background_tests`
like `can_be_due`; `BackgroundRuns` only asks it:

- A round still waiting for memory whose test is no longer due, its set switched off or gone, its
  workspace no longer in use or not ready, is cancelled.
- A round already started finishes, whatever its set or its workspace's use does, so a landed
  change to `background` counts from the next round; but a storage halt or a read-only takeover
  of its workspace (`STOPPING_READINESSES`) cancels it, counting as `stopped`, and it may start again once the workspace
  is ready.

How a round ends: `close_round` takes how it came out, a `RoundOutcome` (`RoundEnded` with its
`RoundEnding`, `RoundCancelled` by the user or by Orbit, or `RoundRaised`), with the commit it
started on, if it started, and returns a `RoundClosing`: the test's next `Standing`, the agent's
exit reason, and the note the workspace hears, if any. `BackgroundRuns` only applies it. For an
ending, `end_round` gives the standing:

- `finished`: settled at its commit (or, for a round that never started, the commit it was due
  at); it starts again once the branch moves.
- `broken`: settled the same way, and the workspace hears once `Background test <set> is broken:
  <reason>. It waits until the branch moves.`
- `more` and `overtime`: waiting again from the moment it ended.
- cancelled in the agents pane: settled at the commit it ran on (`settle_cancelled`), and the
  workspace hears `Background test <set> cancelled; it waits until the branch moves.`
- `stopped`, or cancelled by Orbit: nothing more.

Every end frees its place and the test that has waited longest starts next; with nothing else
waiting, the same one again once `RESTART_GAP` has passed. A round that raises is reported to the
event loop and its place freed too.

Removing a workspace cancels its rounds, each place stopping its containers, and forgets its
tests; closing the plane stops every round and the owner task. `ControlPlane.cap_background_tests`
sets the number and `ControlPlane.turn_off_background_tests` starts no more rounds, cancelling those
waiting while those going finish: `orbit serve` calls the first with `max_background_tests` and the
second when `background_tests` is false, and the in-process plane of `orbit overview` always turns
them off. Nothing lowers the number or skips a kind because Orbit is busy. The
[constant background testing plan](../plans/00114-feature-constant-background-testing.md) records
the requirements.

## The round's agent

Each running round shows in the agents pane as a `checker` agent named `background-<set>`, as a
set's run shows as `set-<set>`, and is cancelled from there; it never takes over the verification
panel, and publishes no `VerificationChanged`.

When the round really starts, at its `RoundStart`, `BackgroundRuns` publishes to its workspace
alone `AgentStarted` with that id, the role `checker` and the task `STARTUP_TASK`; a round still
waiting for memory is no agent yet. When it ends, however it ends, it publishes `AgentExited`, its
reason from `close_round` (for an ending, `find_exit_reason`): `finished` for `finished`, `more`
and `overtime`, `crashed` for `broken` and for a round that raised, `killed` for `stopped` and for
every cancel. A round cancelled or ended before it started publishes neither.

While it runs, `BackgroundRuns.find_agents(workspace_id)` lists it as a `RunningAgent`, its
`started_at` the time its `RoundStart` carried, and the
workspace's `Snapshot` lists it among its `agents`, after the sets' runs and before the other
agents; the plane hands each host it serves that callable, and a host no plane serves has none.

`CancelAgent` naming `background-<set>` cancels that workspace's running round of the set: after a
set run's id, `WorkCommands` asks `BackgroundRuns.cancel(workspace_id, agent_id)`, which the plane
also hands the host. An id no started round holds goes on to the other agents as before.

A round ends when its time is up, the workspace closes, Orbit shuts down, a storage halt starts,
or you cancel it in the agents pane. A round you cancel stays off until the branch moves, and the
next test takes its place. Its place stops its containers either way, and its kept folder keeps
what the steps wrote.

## Reading findings

A background tool writes each problem it finds to `/work/.orbit-kept/findings/<key>.md`, in its
set's kept folder (`kept-<set>/findings` on the host, `FINDINGS_FOLDER`). After every round that
started, however it ended (finished, more, broken, overtime, stopped, or cancelled from the agents
pane, by a halt or by a close), `BackgroundRuns` hands it to its `FindingsReads` (in
`orbit.agent.application.background_findings_reads`, which owns the reads, the reads waiting,
the held reports, the latest reads and the skipped names noted, and is all `BackgroundRuns`
asks about findings), which reads that folder through its workspace's
`read_findings(set)`, the `ReadFindings` port: the host finds the kept folder with the
`Checkouts` port's `keep_directory` (`KeptFindings`) and reads it with `read_findings_folder`
off the event loop; a workspace that isn't a git repository has no findings. A cancelled round's
read runs as work the runs own, so the cancel doesn't wait for it, and closing the runs cancels a
read still pending. A round that never started reads nothing, nor does one stopped by dropping its
workspace.

Code an agent wrote fills that folder, so Orbit reads it as untrusted
(`orbit.agent.domain.background_findings`, `orbit.agent.external.findings_folder`):

- only entries directly in the folder, never following a symlink: the folder is opened with
  `O_NOFOLLOW`, and each file too, so one swapped for a symlink after listing is skipped;
- only regular files named `<key>.md`, the key 1 to 64 lowercase letters, digits or dashes
  (`MAX_FINDING_KEY_CHARACTERS`, `parse_finding_key`);
- at most 200 candidates (`MAX_FINDING_FILES`), the first by name; with more, the read is `cut`,
  and a key beyond the cut isn't gone;
- at most 8 KB each (`MAX_FINDING_BYTES`), UTF-8, its first line, stripped, the title
  (`parse_finding`); a name gives a finding only when it gives a key and its bytes parse under
  that key (`parse_named_finding`), and a name without a key isn't read at all.

Names starting with `.` are a tool's write in progress and are ignored without a word. Anything
else left out is named in the read's `skipped`: a symlink, a directory, a FIFO, another name, a
file too large, not UTF-8 or untitled, one that vanished or couldn't be read. A findings path
that is itself a symlink or no directory is read as nothing, with `findings` skipped; a missing
one is an empty read. Orbit notes the skipped names to the workspace once
(`word_findings_skipped`, listing at most ten and how many more, with the file contract), and
again only when they change (`find_skipped_notice`, against the names last noted for that test,
kept in memory and replaced by every read, so names that come back after a clean read are noted
again). Each read and the report after it run in an `orbit.background.findings` span of their
own, starting its own trace with the workspace and the set (`orbit.verify.set`), whether the round
ended or was cancelled; the round's own `orbit.check_set` span stays open until that report ends,
recording how many new findings it raised (see
[Check spans](../telemetry/check-spans.md#background-rounds)). A folder that exists but can't be
listed (`FindingsUnread`) notes nothing and is recorded as an error on that span, `Couldn't read the findings of <set>: …`, which the
plane's telemetry exports. `FindingsReads` holds the latest read of each test
(`find_findings`, which `BackgroundRuns` answers from it), and reports its new problems from it, as [Reporting findings](#reporting-findings)
says.

## What's remembered

A `background_findings` table in the [SQLite store](../storage/sqlite-store.md) remembers each
key a set reported: its workspace, its set, the key, and when it was first reported, through the
`BackgroundFindingStore` port that `SqliteStore` implements. `list_reported_findings` gives a
set's reported keys; `mark_findings_reported` records keys, keeping the first time of one already
there; `forget_findings` deletes keys, skipping those not there. Each write is all or nothing.
A key is to be forgotten once its file is gone, so a problem that comes back is reported again,
while a dismissed one stays quiet: [Reporting findings](#reporting-findings) marks and forgets
them. Purging a workspace deletes
its rows, as it does every table keyed by workspace, and its kept folders, which live under
`checkouts/<workspace>`.

## Reporting findings

After each read, `FindingsReads` reports the test's new problems through its workspace's
`findings_reporter` (`count_report` in `orbit.agent.application.background_reports`):

1. It lists the set's reported keys and, with `choose_report`, forgets those whose files are
   gone. A `cut` read forgets none, as a key beyond the cut may still be there.
2. The new findings are those whose keys aren't reported, ordered by key: whole findings only,
   at most `lens_findings` of them (the `[reviews]` limit a lens may report in one review), and
   as many as fit, worded by `word_findings_report` heading and all, within
   `MAX_OUTPUT_CHARACTERS` of output, the first always: `choose_report` measures the report it
   would send, so the workflow does no arithmetic on its wording. The rest wait for the next
   report.
3. With any, it raises `set_finished` for the set, as failed, at the commit the round ran on,
   through the host's own path for a set's run (the review lane's, or the trigger engine's). Its
   `{output}` is the report as `word_findings_report` words it:

   ```text
   fuzz found 2 new problems.

   ### Null deref in parse
   Finding null-deref.

   <the whole file>

   ### Overflow in read
   Finding overflow.

   <the whole file>
   ```

4. Only when a trigger queued a task are the new keys marked reported, with the clock's time,
   right after. Keys whose marking failed or was cancelled are held, in memory, by the
   workspace's `FindingsReporter` (`UnmarkedFindings`), and marked first at the test's next
   report, which raises none of them again. A round with no new findings raises nothing, and
   background sets never hold merges, so a report raises no hold.

The lens's findings in a background set's report are always normal severity: one it reports as
blocking, even from a role with `blocking_findings = true`, is recorded as normal rather than
refused, so its work isn't lost (`cap_report`; see
[Findings](../reviews/findings.md)). A merge pass then can't file a fix of one as
blocking, being refused as for any finding that isn't blocking, so a fix is an ordinary task and
holds no merges. Like every set report, its findings skip the prover.

A report no trigger took, as when the `suggestions-pending` guard held it back while reviews were
waiting, marks nothing and adds no notice: the test's report stays pending, and is tried again,
reading the folder afresh, when that set's next round ends or when a review task of the workspace
settles (a task of a review's batch, or one Orbit queued as a review, reaching a final status,
or removed, as when you delete it, before it reached one, which `hear` sees as
`has_any_review_settled` from the `TaskMark`s, each noting whether its task is a review's),
whichever comes first. Each test has at most one read
and report going at a time, a round's end that comes meanwhile reading again after it, so a
problem goes out once even when both happen. A workspace no longer served tries nothing, and
dropping it cancels its reads, ending the spans of those waiting, and forgets its pending
reports, latest reads and skipped names noted (`FindingsReads.drop`); closing the runs stops
the rounds first and then the reads (`FindingsReads.close`), and a read asked for after that
reads nothing. The store's keys outlast a
restart, so a marked problem stays quiet and a pending one goes out after the first round that
follows. A store failure (`StoreFailed`) is recorded as an error on the read's
`orbit.background.findings` span. A failure before `set_finished` is raised leaves nothing
marked, and the next round tries again; one while marking keys a trigger queued a task for, or a
cancel then, leaves them held unmarked, and the next report marks them before anything else,
failing again while the store does, so a queued problem goes out once. Held keys don't outlast
a restart, nor a workspace dropped and served again: a problem queued but not yet marked then
goes out once more.

A project routes a set's problems to a lens with a `set_finished` trigger of its own, such as:

```toml
[triggers.mutation-report]
on = "set_finished"
when = { set = "mutation", status = "failed" }
role = "tests-reviewer"
guards = ["suggestions-pending"]
prompt = "Background tests of {set} at {commit} found problems.\n\n{output}"
```

## Asking for a run

The planner's tool `run_background_tests(sets, hours)`, granted to the planner alone (see
[Roles](../configuration/roles.md)), runs background sets now, by name, for a number of hours:
8 unless given (`ASKED_LENGTH`), at most 168, a week (`MAX_ASKED_LENGTH`), where 0 stops them. Its
description is `Run background check sets now, by name, for a number of hours (8 unless given, at
most 168; 0 stops them), even when the project is idle or a set is switched off; it changes no
switch.` The handler reads its arguments as untrusted (`read_background_ask`: each set once, and the
hours as an `AskedLength`: a `timedelta`, or `HoursOutOfRange` when they aren't a finite number
between 0 and 168, the one place that range is checked;
past this boundary the ask's length is a `timedelta` throughout, and only the `word_*` functions
and the tool's description turn it back into hours) and asks `BackgroundRuns.ask`, which the plane hands each host it
serves, as it does `cancel`; a host no plane serves refuses as when turned off.

`decide_background_ask`, in Domain, decides what an ask does, and `BackgroundRuns.ask` carries
it out: `AskRefused` with its reason, which the tool replies with as an error; `StopAsk`, for 0
hours, stopping the named sets' runs; or `StartAsk`, for hours above 0, starting them. The
accepted reply, `word_ask_accepted`, is worded from that same `StartAsk` or `StopAsk`. The reason
for a refusal comes in this order, which `decide_background_ask` returns as an `AskRefused`:

- `background_tests = false`, through `turn_off`, refuses every ask, whatever it names, with
  `Background tests are turned off for this Orbit: background_tests = false in its config.toml.`;
  the in-process plane of `orbit overview`, always turned off, refuses too.
- A workspace being removed, one `BackgroundRuns`' workspaces no longer list or that `drop` is
  still stopping, refuses every ask, 0 hours included, with `This workspace is being removed from
  Orbit, so it runs no background tests.`; once `close` has begun, every ask is refused with
  `Orbit is closing, so it runs no background tests.` (`Serving`, which `BackgroundRuns` passes
  in).
- No sets: `Name at least one background set.`
- Hours below 0, above 168 or not a number, read as `HoursOutOfRange`: `Give between 0 and 168
  hours.`
- A set that never says `background`, checked against the workspace's background sets as
  `find_background_sets` found them: `bench isn't a background set; the background sets are
  fuzz, mutation.`, or, with none, `This project has no background sets; a set becomes one with
  background = true or false in its [verification.sets.<name>] table.`

Taken, the reply says how the run goes: `Running fuzz for 8 hours. Each round lasts 30 minutes;
the run ends when a set has nothing left to test at the branch's latest commit, when the time is
up, or when you stop it with hours = 0. Rounds wait while the workspace is read-only, halted or
has no proven habitat.`, and the conversation hears `Background tests started: fuzz, for 8
hours.`, once per ask. For 0 hours the reply is `Stopped fuzz.`.

An asked-for test is due (`Asked` is `"asked"`) whether its set is switched on or off and whether
the workspace is in use, by the same rounds and within the same `max_background_tests` as every
test, taking turns with them; it still waits while the workspace is read-only, halted or has no
proven habitat, and skips a commit it's settled at. Asking again for a set already asked for
replaces its time. An ask never changes the project's switch or `.orbit/config.toml`. The asks
(`AskedRun`, until when and for how long) are kept in memory only, so a restart ends them.

An ask ends, and the conversation hears why with `word_asked_ended`, `Background test <set>
ended: ...`:

- `it finished at <short commit>.` once its test is settled finished at the branch's current
  commit; a round finished on a commit the branch has left carries on at the new one
  (`find_ask_end`);
- `its 8 hours were up.` once its time is up; the round going finishes, and no more start unless
  the set is switched on and the workspace in use;
- `it was stopped.` when asked for again with 0 hours, which also cancels the set's round going as
  `stopped`: not settled, nor counted as a cancel;
- `its round was cancelled.` when you cancel its round in the agents pane, and `it's broken.` when
  a round of it ends `broken`, whatever the branch's commit (`end_ask_on`); a test settled
  cancelled or broken at the current commit when asked for ends its ask the same way.

Removing the workspace or closing Orbit ends its asks without a word, and an ask whose workspace
the next look no longer finds is forgotten the same way, so a workspace served again under the
same id starts with none.

## Adding a kind or a language

A kind of background test, such as mutation testing, fuzzing or a sanitizer run, is a set with
`background`, a tool that follows [the tool contract](#the-tool-contract), writing each problem
to the findings folder [Reading findings](#reading-findings) describes, and a `set_finished`
trigger reporting its findings to a lens, as [Reporting findings](#reporting-findings) shows. A
new kind or a new language needs no change to the backend: only the project's
`.orbit/config.toml` and the tool its set runs. A project mixing languages has a set per
language, such as `mutation` for its Python and `mutation-web` for its TypeScript, each with its
own switch and its own report trigger.

Orbit's own repository has `mutation` and `fuzz` rounds ready to switch on, both following this
contract (see [Orbit's mutation and fuzz rounds](../development/mutation-round.md)):
`tools/mutation_round.py` mutation-tests its Domain code with mutmut, and `tools/fuzz_round.py`
fuzzes its property-based tests with `hypothesis fuzz`. Its `.orbit/config.toml` has neither set
yet; the owner adds them, each with `background = false`, as below.

The planner adds them (see [Setting up verification](setting-up.md#what-the-planner-writes)):
the kinds the project's language skill lists in its `checks.md`, each with `background = false`,
mutation testing reporting to `tests-reviewer` and fuzzing and sanitizers to `bugs-reviewer`,
guarded by `suggestions-pending`. It sets one to `true` only when the person asks for it to stay
on, and for a run now or overnight it calls `run_background_tests` rather than changing the
switch (see [Asking for a run](#asking-for-a-run)). For a language with no skill, it looks up
that language's own mutation and fuzzing libraries and writes the set's command to follow the
contract.

## What's shown

The control plane's `Catalog` carries each served workspace's background sets and the server's
settings (see [The handshake](../protocol/handshake.md#welcome-and-the-catalog)), so `orbit
status` can say how they stand: `BackgroundRuns.find_set_entries` gives a workspace's
`BackgroundSetEntry`s, one per background set in config order (an ordinary set isn't listed),
as its last look found them, none before its first; `find_settings` gives the
`BackgroundSettings`, whether background tests are `enabled` and `max_at_once`, the
`max_background_tests` in force (0 for any number).

Each entry's `state` comes from Domain's `find_set_state`, from a `SetStateInputs`: the same
`DueInputs` `is_due` takes (the branch's commit none while it isn't known), whether a round is
`started`, `waiting` for memory or the checkout, or `none`, and when the test may start again.
It's built on `can_be_due` and `is_settled_at`, the rules `is_due` is, so the state never
disagrees with what the rounds do. In order:

- `off` while `background_tests` is false, every set alike, a round still finishing included;
- `running` while a round has started;
- a set that isn't wanted: `off` when it's switched off and not asked for, `not_in_use` when
  it's switched on but its workspace isn't in use;
- `not_ready` while its workspace is read-only, halted or has no proven habitat;
- `finished`, `broken` or `cancelled` when it settled so at the branch's current commit; settled
  at an older commit counts as not settled;
- `resting` within `RESTART_GAP` of its last start, with no round waiting;
- otherwise `waiting` for a place: within `max_background_tests`, or for memory or the checkout.

An entry asked for carries `asked_until`, when its run ends. `show_background_set` builds the
entry, its `switch` the set's `on` or `off`.

`BackgroundRuns` awaits its `changed` callback after every look and once a round starts, so a
round starting or ending, a test settling, an ask starting or ending, a workspace's use crossing
its hour, a reload changing the sets and the settings changing all reach it. The control plane
sends every connection a new `Catalog` then, only when the settings or a workspace's entries
differ from those the last Catalog it sent to them all carried (`has_background_changed` in
`orbit.agent.domain.catalog`, comparing `BackgroundView`s); a workspace served or no longer
served has its own Catalog. A Catalog sent to one connection alone, as on joining, changes
nothing of that comparison. Such a Catalog is the last one the plane sent them all, with only each
workspace's background sets, the settings and the batches kept now replaced
(`show_background`), so a background change, which comes on a timer even while Orbit is idle,
lists no saved session again; the first, and every Catalog a workspace, session or batch change
sends, is built whole and becomes the one later background changes start from. The web app doesn't show these yet.

`orbit status` shows them in a `Background tests` section after its agents (see [Checking on a
server](../serving/status.md)): the number allowed at once (`At most 2 at once.`, or `Any
number at once.` for 0), then each workspace with background sets by its label and one line per
set with its switch, its state in words (`waiting for a place`, `not in use`, `finished at this
commit`, `workspace not ready`, `between rounds` and the like) and, for a set asked for, the time
left (`fuzz · on · running · 5 h 20 min left`). With `background_tests` false it says only
`Background tests are turned off for this Orbit.`; a server whose Catalog has no `background`
gets no section. That sentence and the state words are written once, in
`orbit.protocol.status_words` (`BACKGROUND_TURNED_OFF` and `BACKGROUND_STATE_WORDS`), and an ask's
refusal when turned off is that sentence with its config hint.

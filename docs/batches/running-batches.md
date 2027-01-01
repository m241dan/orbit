---
type: concept
title: Running batches
description: Starting a batch on orbit serve, how the batch runner runs each repository's stages in its batch session, the `BatchFinished` every connection is told as a batch finishes, stopping, resuming and deleting a batch, carrying on after a restart, the states and when they change, and orbit batch status and --follow.
covers:
  - src/orbit/cli/batch.py
  - src/orbit/agent/application/batch_frontend.py
  - src/orbit/headless/batch_run.py
  - src/orbit/headless/batch_status.py
  - src/orbit/headless/batch_progress.py
  - src/orbit/headless/exchange.py
  - src/orbit/headless/exchange_progress.py
  - src/orbit/cli/finding.py
  - src/orbit/cli/joined.py
  - src/orbit/agent/application/batches.py
  - src/orbit/agent/application/session_places.py
  - src/orbit/agent/domain/batches.py
  - src/orbit/agent/external/sqlite_batches.py
---

# Running batches

A batch runs on an `orbit serve`, which keeps it in its store, so it outlasts the command that
started it and the server's restarts. `orbit batch start`, `status`, `stop`, `resume` and
`delete` find the `orbit serve` running for this account, as `orbit overview` does, and join it; with none running
they print `orbit batch found no orbit serve running here; start one with orbit serve.` and exit with
status 1. An orbit running its backend in-process refuses batches: `A local orbit works on one repository; run orbit
serve to run batches.`

## Starting a batch

`orbit batch start <file>` reads the batch file and its repository list and checks them as
`orbit batch check` does (see [Batch files](batch-files.md)), printing each problem; errors stop
it with status 1, before it contacts the server. It then sends the batch whole, but for the entries the check
warns repeat one before them, with the list's entries rather than its path, so the paths are those on the server's host. Once the server
accepts it, it prints `Started batch bug-sweep: 3 repositories.` and exits with status 0; a
refusal prints the server's message and exits with status 1.

The server checks the batch by the same rules, refusing one that breaks them with the first
error's message, such as `The hub /code/findings isn't a git repository.`, reading what's at
each path on its own host through its workspace source. Before that, as for `AddWorkspace`, every
path entry and the hub must be absolute and, once `..` and symlinks are resolved, inside the
server's `browse_root`, a repository's top level too: `one isn't an absolute path; give the
absolute path to it.` or `/etc is outside the browsable root /code.` So must a `file://` entry's
path, percent-decoded and its host ignored, as cloning it would copy it; remote URLs are accepted
as they are. A refused batch is neither
kept nor told to anyone. A name it keeps a batch under already updates that batch instead (see
[Updating a batch](#updating-a-batch)). Accepted, the batch is `running` and each of
its repositories `queued` at its first stage, but for one another batch not yet finished
(`running` or `stopped`) lists already, which is `failed` with the reason `in batch <name>`,
naming the earliest such batch. A batch whose every repository fails so is `finished` at
once, and holds none of them. A path counts as listed when it's the same repository as one of
that batch's paths, by top level or fingerprint, so `/code/one/src`, `/code/one/` or a symlink
to `/code/one` is held by a batch listing `/code/one`; the server reads those paths' facts again
as it starts the batch. A URL is held only by the same URL. Every frontend is told (see
[Batches on the wire](../protocol/batches.md)). An entry that repeats one before it, word for word or as the same
repository, is dropped rather than failed, from the kept batch's spec too, so a repository is
queued once and counted once. The server starts one batch at a time, so of two starts of the
same name at once the second updates the batch the first kept.

## Updating a batch

`orbit batch start <file>` with the name of a batch the server keeps, in any state, updates it
rather than starting another (`update_batch` in `orbit.agent.domain.batches`, which `start_batch`
hands it to). The file is checked as for a new batch, and then:

- Entries the batch lacks are appended, `queued` at its first stage, or `failed` `in batch
  <name>` when another unfinished batch, or this one, lists the same repository, as at start.
- Entries the file no longer lists are dropped while they're `queued` and not being started;
  any that have started stay, and are counted as kept. One `queued` that holds a workspace, as
  one whose batch was stopped mid-start keeps the workspace it served (a URL's clone, say),
  counts as started and stays, so deleting the batch still stops serving a workspace it added. Which are being started is asked of the
  batch runner (`BatchRunner.list_starting`) only once the update holds the batches, after the
  paths are read, so one the runner starts meanwhile, still `queued` until its first save, stays.
- `parallel` and `hub` take the new values, so a larger `parallel` starts more at once once the
  runner is woken.
- The stages take the new text, which reaches a repository at each stage it hasn't started yet: a
  repository in a stage finishes the goal it was sent, and its next stage sends the new text.
  Before any repository has passed a stage the stages may change freely. Once one has (it's at a
  later stage, or `done`), the stages must start with as many as before and may only add more at
  the end; fewer stages, or a stage moved to another's place by its title, is refused `invalid`:
  `Stages can only be added at the end once a repository has passed one.` A `done` repository
  whose batch gains stages goes back to `queued` at the first stage added.
- A `stopped` batch stays stopped (resume starts it); a `finished` one runs again if anything is
  left to do, and a running one whose repositories are all settled after the update is
  `finished`.

The batch's spec lists the repositories it holds afterwards, those kept though removed included.
The store keeps the updated record and `BatchChanged` follows, as for a new batch. In place of
`Started batch …`, `orbit batch start` prints `Updated batch bug-sweep: 1 added, 0 dropped, 1 kept
though removed (already started).`, wording the counts the server sent with its `CommandAccepted`
(`batch_update`): `update_batch` counts the entries appended, the repositories dropped, and those
it keeps that the file names under no entry, so one the file names by another path to the same
repository isn't counted as kept though removed.

The server keeps its batches in the `batches` table of its database, `orbit.db`. A row it can't
read, as one a newer orbit wrote or a corrupt one, is logged as a warning and left out, so the
others are still listed. When the store can't be read at all, frontends are still greeted, with
no batches listed, a start is refused as `internal`, and the batches are read again the next
time they're asked for.

## Running a batch

`orbit serve`'s batch runner (`BatchRunner` in `orbit.agent.application.batches`, with its rules
in `orbit.agent.domain.batches`) runs every `running` batch. It drives each repository's
workspace as a frontend would, through an in-process connection to the control plane
(`orbit.agent.application.batch_frontend`), sending `Hello`, `AddWorkspace`, `Attach`,
`NewSession` or `ActivateSession`, `SetPlannerDepth`, `SendMessage`, `RunTasks`, `CancelTurn`
and `RemoveWorkspace`, so the workspaces' refusals and modes apply as they do to you. It hears
every workspace's events beside the control-plane stream: each session's `AutoEnded` and planner
depth changes, its open session going idle or another being opened, this orbit taking a
repository over, and the workspaces served changing. Only disarming a session's auto wake-up
without stopping its work, which no command does, it asks of the workspace's host directly
(`WorkspaceHost.hold_auto`). It starts once `orbit serve` has opened its workspaces, and stops
before them.

**What an event costs.** Every event of every workspace comes to the runner, so it passes over
those of no batch without reading the batches: an `AutoEnded`, a work-lane `BusyChanged` or a
planner depth leaving `auto` is handled only in a session some batch drives, the runner indexing
the batch sessions it opened by workspace and session (`SessionPlaces`), and another session
being opened is checked for lost batch sessions only while some repository is `running`, as
`Batches` tracks with each change it keeps (`has_running_repo`, `track_running`). What it does
on each turn, starting repositories, checking for lost sessions, retrying frees and filling
hubs, goes over the batches still live (`pick_live`), skipping the `finished` ones with nothing
left for their hubs; finished batches are still kept, listed and sent whole. The repositories an
ending, a change of work or a depth loss moves are those `SessionPlaces` holds at its workspace
and session, so picking them reads no batches, while finished batches' stuck repositories can
still be picked up again.

**The line.** At most `parallel` repositories of a batch are in flight (`cloning`, `waiting` or
`running`); the rest stay `queued`, in list order, and a repository `stuck`, `done` or `failed`
frees its place for the next. Coders still share `max_coders` across every workspace.

**Adding the workspace.** As its turn comes, a repository's workspace is added with
`AddWorkspace`, by its path or URL, and stays served afterwards, even once the repository is done.
`added` records whether the batch served it (the catalog didn't list its path before); a
workspace served already is accepted changing nothing, and `added` stays false. A URL is
`cloning` until its clone is served, and a clone that fails is `failed` with git's message. A
path refused, such as one with nothing there, is `failed` with the refusal's message, such as
`Can't add /code/gone: there's nothing there.` or, for a plain directory, `Can't add
/code/notes: /code/notes isn't a git repository, and Orbit runs agents only in git repositories;
run git init there.`; the Domain rule `find_add_failure` says which, and keeps `failed: not a
git repository` for a workspace served all the same that isn't one by its path's facts. The other repositories run on.

**The batch session.** Once its workspace is served, a repository waits while another orbit
owns it (`waiting: another orbit owns it`, until this orbit takes it over, as it does today) or
while the workspace's open session, another session, runs work (`waiting: the open session is
busy`, until it's idle). The Domain rules `can_free_waiting` (the open session going idle, or
`OwnershipTaken`) and `pick_waiting` (the repositories `waiting` in that workspace, in a `running`
batch) say which repositories such an event starts again. One being started when the event comes,
served there or not served yet (the Domain rule `pick_freed`), may have read the workspace busy
before it was freed; once its start ends, it's started again if that left it `waiting`
(`is_waiting`), so it doesn't wait for a second event that never comes. Then its session named `batch: <name>` is opened: the open session
already, kept; saved, activated; else made with `NewSession`. The planner is set to `auto` and
sent the stage, its goal, a blank line and its definition of done:

```
Survey the repository.

Definition of done: A bundle describes it.
```

The repository is `running` that stage, and a refusal, such as from a workspace without a
planner, leaves it `stuck` with the refusal's message.

**Moving on.** When auto ends the stage's goal in its batch session, `done` sends the next stage
the same way, or, after the last, makes the repository `done`; a stage's goal marked done ends
only once its approved hidden scenarios pass (see [The auto
depth](../planning/auto-depth.md#holding-the-goal-open-on-its-scenarios)). Any other ending makes
it `stuck`, with the ending in words: `a phase landed nothing`, `the planner planned nothing
more`, `auto reached its phase cap without a message from you`, `approved scenarios couldn't
pass`, or, when a planner turn ended in an error that isn't a usage limit or an outage, `the
planner's turn failed: ` followed by the error `AutoEnded` carries as its `reason`, such as `the
planner's turn failed: Kiro couldn't connect to orbit's MCP server at …: fetch failed`
(`word_outcome`); a planner turn failing after the stage's goal was marked done, or after auto
already ended, ends nothing, so the stage still ends as done. Its `phase` is the phases auto
ran, and starts
at 0 with each stage. Auto ending in another session of the same workspace, such as one you
made there, moves no repository: only the repositories whose batch session it's of, as
`SessionPlaces` indexes them, are moved, and `is_relaunched` says one left `running` gets its next stage. In a
batch with a hub, a stage with `handoff` that ends `done` queues its handoff for the hub in the
same change (`end_handing_off`), and the repository moves on without waiting for it (see
[Handoffs to a batch's hub](handoffs.md)).

**Stuck, and picking it up again.** A stuck repository's place goes to the next in line; steer
it in its batch session as in any `auto` session. Once that stage's goal ends `done` there, the
batch picks it up again: it goes to the front of the line, `queued` at the next stage (or `done`
after the last), and takes the next free place. Messages you send to a batch session's planner
steer it as in `auto`, and usage limits and outages pause each session as they do any.

**Finishing.** Once every repository is `done`, `stuck` or `failed`, the batch is `finished`,
and its sessions are kept. A finished batch whose stuck repository is picked up again is
`running` again until every repository is settled once more.

**Telling every frontend.** Each time a batch becomes `finished`, the server tells every connection
welcomed, attached to a workspace or not and whatever session it views, a `BatchFinished(name,
done, stuck, failed)` counting its repositories, once, after the `BatchChanged` that shows it
finished (see [Batches on the wire](../protocol/batches.md)). Nothing is sent while any
repository is in flight or queued; a batch that runs again, as when a stuck repository is picked
up or an update gives it more to do, and finishes again is told again. `Batches` sends it as it
keeps the change, as the Domain rule `find_finish` says, so a batch finished at once as it starts
is told too. Every tab of the web app shows a toast:
`Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.`, as news when none is stuck or failed and
as a warning otherwise (see
[Batches in the web app](../web/batches.md#the-toast-as-a-batch-finishes)). A batch session's own
`AutoEnded` still goes to the connections viewing that session (see
[The auto depth](../planning/auto-depth.md)).

**Losing the batch session.** A `running` repository is `stuck` when its batch session can no
longer run its stage: `stuck: depth changed` when you set its planner's depth to anything but
`auto` (heard from `PlannerDepthChanged`), `stuck: workspace removed` when its workspace is
removed from the server, and `stuck: switched to another session` when another session is opened
in its workspace. Its place goes to the next in line. As for any stuck repository, once its
stage's goal ends `done` in its batch session (set `auto` again and message the planner, or
switch back), the batch picks it up again. The Domain rules `is_depth_lost`,
`mark_depth_changed` and `pick_lost` say which.

**Starting failing partway.** When starting a repository fails partway, such as its connection
to the control plane ending, it's logged and the repository frees its place: one `cloning` whose
clone isn't served yet is `failed` and one `running` is `stuck`, each with the error's message
(such as `The connection to the control plane ended before it answered.`), and one `waiting`, or
`cloning` with its clone served already (as while its batch session opens), is `queued` again,
starting over from its served workspace rather than cloning again. The Domain rule
`free_start` says how it moves, and that one no longer in flight frees no place. When the
store can't save a change, the runner waits 10 seconds (`RETRY_WAIT`), then tries again what
that left undone, and again after each further failure, or sooner if it hears anything more
of its batches meanwhile: a repository still `queued`, as when the store can't save its first change, is
started again; one whose move to `failed`, `stuck` or `queued` couldn't be saved is moved so
again, freeing its place, unless it was started again meanwhile, as when its workspace frees
while its failed start is still ending, which then starts it again instead; an auto ending the
store couldn't save, kept meanwhile, moves its repository on, in the order heard, each applied
once, and its next stage starts only once every ending kept of it is saved, so a later ending,
such as `stuck`, isn't overwritten by that stage starting; and anything else the runner heard
whose handling couldn't be saved is kept, with what it hears after it, and handled again, oldest
first: a batch session that left `auto` still has its repository `stuck`, a freed workspace
still starts the repositories `waiting` there, and a lost batch session is still checked for. So
a batch finishes once the store saves again, even when nothing more happens in it.

Every change is saved in the store and told to every frontend with a `BatchChanged` carrying
that batch alone, so what a change costs on the wire doesn't grow with the other batches kept. Each stage
a repository runs is recorded in an `orbit.batch.stage` span, with the batch's name
(`orbit.batch.name`), the workspace id (`orbit.workspace.id`), the stage's index
(`orbit.batch.stage`) and how it ended (`orbit.batch.outcome`): the auto ending once it's saved;
`refused` when a command sent for the stage was refused, leaving the repository `stuck`; `failed`
when starting it failed partway; `stopped` when the batch stopped while the stage's commands were
being sent; `stuck` when its batch session left `auto` or was lost while the stage ran; or
`deleted` when its batch was deleted. The runner starts with no span current, so each stage's span starts its own
trace, and its spans and commands record on nothing that started it.

## Stopping, resuming and deleting

`orbit batch stop <name>` makes the batch `stopped` and prints `Stopped batch bug-sweep; running
phases finish.`: no queued repository starts, a repository being started when it stops is
`queued` again once its workspace is served (one being added or cloned again as the batch is
resumed included), or once its batch session is open, its stage not sent, and no next stage is
sent. A running repository whose batch session is being reopened as the batch is resumed, or as
`orbit serve` starts, stays `running` without being sent the resume message or its run. For each `running`
repository, the runner disarms its batch session's auto wake-up, as `ctrl+s` does, but leaves the
work running there: its tasks run on and land, and the planner isn't woken for another phase.
The wake-up stays disarmed until the planner hears a message, such as the resume's below, so a
planner turn running as the batch stops, as each phase opens with one, still has its drafts
accepted and run, but they arm no wake-up (`stop_goal` in `orbit.agent.domain.autopilot`). A
stage that ends `done` while the batch is stopped leaves its repository `queued` at the next
stage, which is sent once the batch is resumed. `orbit batch stop <name> --now` also cancels the
work in those sessions, the task run and any planner turn, as `CancelTurn` does for each lane
(`ctrl+s` and `ctrl+x`), and prints `Stopped batch bug-sweep; its work was cancelled.` Stopping a
stopped batch changes nothing in its record, though `--now` still cancels the work its running
repositories' sessions run.

`orbit batch resume <name>` makes the batch `running` again and prints `Resumed batch
bug-sweep.` Its `failed` repositories are `queued` again at their stage, so a failed clone is
tried again. Its `waiting` and `cloning` repositories, which nothing else would start again
once the batch is stopped (an open session going idle while it's stopped, or `orbit serve`
restarting while it clones), are `queued` again too, starting over from adding their workspace
(a URL's clone is kept rather than cloned again), as after a restart; one whose start is still
under way is left to it. Each `running` repository's planner is sent:

```
The batch was resumed; carry on: plan the next phase, or call finish_goal if the goal is done.
```

an `auto` turn whose accepted drafts arm the wake-up again. A repository `stuck: workspace
removed` is added again, and one `stuck: switched to another session` reopens its batch session,
`waiting: the open session is busy` until the open session is idle; then each is `running` and its
planner is sent the same message. Any other stuck repository stays stuck. The line then fills up
to `parallel`. Resuming a running batch changes nothing.

`orbit batch delete <name>` deletes a stopped or finished batch and prints `Deleted batch
bug-sweep; its sessions are kept.` Its record goes from the store, every session it ran in stays,
and each workspace the batch added (its repository's `added`) stops being served, as
`RemoveWorkspace` without purging does; a workspace the server won't remove, busy or viewed in
another connection, stays served. A running batch is refused: `Stop the batch first.` Endings
kept of a stopped batch's repositories, as when the store couldn't save them, are dropped with it,
even while the runner is saving them, and the runner carries on with the other batches.

Each command prints the server's refusal and exits with status 1 when it's refused, such as `No
batch named nope.` for a name the server keeps no batch under.

## Carrying on after a restart

When `orbit serve` starts, every batch that isn't `stopped` or `finished` carries on: its
repositories `queued`, `cloning` or `waiting` start over from adding their workspace (a URL's
clone is kept rather than cloned again), and for each `running` one the runner reopens its batch
session and starts its run as `RunTasks` does, or, when there's nothing to run, sends its planner
the resume message above, so the wake-ups held as the server stopped come again. A stopped batch
stays stopped. When the store can't save this, it's logged and tried again after `RETRY_WAIT`,
and after each further failure, before anything heard meanwhile is handled, until it's saved;
the running repositories' batch sessions carry on only once it is, so just once.

The runner also notes, without sending them anything, the batch session of each served `stuck`
repository, and of each `running` one of a batch not running, finding it by its name (`batch:
<name>`) among its workspace's saved sessions (the Domain rules `pick_noted` and
`find_batch_places`, with `orbit.protocol.batches`' `find_batch_session`). So once such a stage's goal ends `done` there after the restart, the
batch still picks the repository up again, or, while it's stopped, queues it at its next stage.

## The states

A batch is `running`, `stopped` (by `orbit batch stop`, until it's resumed) or `finished`, once
every repository is `done`, `stuck` or `failed`. A repository is:

| State | Meaning | Changes when |
|---|---|---|
| `queued` | Waiting in line for a place among the batch's `parallel`. | A place frees. |
| `waiting` | Another orbit owns its workspace, or its open session is busy. | This orbit takes it over, or the session is idle. |
| `cloning` | Its URL is being cloned. | The clone is served, or fails, or starting it fails. |
| `running` | Its planner works on a stage. | Auto ends the stage's goal, starting it fails, or it loses its batch session. |
| `stuck` | A stage's run stopped short of its goal, or its batch session left `auto`, its workspace was removed or another session was opened there; steer it in its session. | Its batch session works again after its run stopped short, which shows it `running` until that work ends; that stage's goal ends `done`; or, for a removed workspace or another session, the batch is resumed. |
| `done` | Its last stage is done. | Never. |
| `failed` | It can't run, as its reason says. | The batch is resumed. |

## Status

`orbit batch status` prints a line for each batch the server keeps, or `No batches.`:

```
bug-sweep · running · 37/100 done · 4 running · 2 stuck · 1 failed
```

after the name and state, how many repositories are done, then how many are running (cloning
included), waiting, stuck and failed, each only if any are. `orbit batch status <name>` prints that
batch's line, then, for a batch with a hub, its handoffs' line (`handoffs: 12 landed · 1 failed ·
3 queued`, see [Handoffs to a batch's hub](handoffs.md)), then a line for each repository, with
its stage counted from 1 and titled, its state,
the reason for one `stuck`, `failed` or `waiting`, and its run's phase once it has one:

```
/code/one · stage 2/4 Find bugs · running · phase 3
/code/two · stage 1/4 Analyse · failed: in batch nightly
```

A name the server keeps no batch under prints `No batch named <name>.` and exits with status 1.
Text from the server is printed without its control characters, as `orbit overview` prints it.

## Following a batch

`orbit batch start <file> --follow` and `orbit batch status <name> --follow` stay once they've
said their lines, printing a repository's line, as `status <name>` does, each time it changes,
from each `BatchChanged` of that batch, until the batch is `finished`; then a summary line, and exit with
status 0:

```
/code/one · stage 2/4 Find bugs · running
/code/two · stage 1/4 Analyse · stuck: a phase landed nothing
Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.
```

`start --follow` prints each repository that changed since the last change told before the
server accepted the start, or every repository at the first change if none was. A batch finished
already, such as one whose every repository failed at start, prints the summary at once. Ctrl+C prints `Detached; the batch carries on.` and exits with
status 130, the batch running on in `orbit serve`. A lost connection prints why, such as `The
connection to orbit closed.`, and exits with status 1, as does a batch that's gone, as `BatchDeleted` tells. `--follow`
without a name is a usage error: `Name the batch to follow: orbit batch status NAME --follow.`,
status 2. The lines come from `orbit.headless.batch_status`, which takes the words it shares with
a frontend's batch rows (a batch's state and counts, a repository's stage and its state with any
reason, finding a batch by name, and the ` · ` separator) from `orbit.protocol.batches`.

---
type: concept
title: Running batches
description: Starting a batch on orbit serve, how the batch runner runs each repository's stages in its batch session, the states and when they change, and orbit batch status and --follow.
covers:
  - src/orbit/cli/batch.py
  - src/orbit/agent/application/batch_frontend.py
  - src/orbit/headless/batch_run.py
  - src/orbit/headless/batch_status.py
  - src/orbit/headless/batch_progress.py
  - src/orbit/agent/application/batches.py
  - src/orbit/agent/domain/batches.py
  - src/orbit/agent/external/sqlite_batches.py
---

# Running batches

A batch runs on an `orbit serve`, which keeps it in its store, so it outlasts the command that
started it and the server's restarts. `orbit batch start` and `orbit batch status` find the
`orbit serve` running for this account, as `orbit overview` does, and join it; with none running
they print `orbit batch needs a running orbit serve; start one with orbit serve.` and exit with
status 1. A local `orbit chat` refuses batches: `A local orbit works on one repository; run orbit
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
kept nor told to anyone. The server also refuses a name it keeps a batch under already: `A batch named bug-sweep
exists.` (Starting a running batch's name again to update it comes later; see the
[batches plan](../plans/00059-feature-batches.md).) Accepted, the batch is `running` and each of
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
same name at once the second is refused `busy`.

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
`NewSession` or `ActivateSession`, `SetPlannerDepth` and `SendMessage`, so the workspaces'
refusals and modes apply as they do to you. It hears every workspace's events beside the
control-plane stream: each session's `AutoEnded`, its open session going idle and this orbit
taking a repository over. It starts once `orbit serve` has opened its workspaces, and stops
before them.

**The line.** At most `parallel` repositories of a batch are in flight (`cloning`, `waiting` or
`running`); the rest stay `queued`, in list order, and a repository `stuck`, `done` or `failed`
frees its place for the next. Coders still share `max_coders` across every workspace.

**Adding the workspace.** As its turn comes, a repository's workspace is added with
`AddWorkspace`, by its path or URL, and stays served afterwards, even once the repository is done.
`added` records whether the batch served it (the catalog didn't list its path before); a
workspace served already is accepted changing nothing, and `added` stays false. A URL is
`cloning` until its clone is served, and a clone that fails is `failed` with git's message. A
path refused, such as one with nothing there, is `failed` with the refusal's message, such as
`Can't add /code/gone: there's nothing there.`, and a plain directory, served, is `failed: not a
git repository`; the Domain rule `find_add_failure` says which. The other repositories run on.

**The batch session.** Once its workspace is served, a repository waits while another orbit
owns it (`waiting: another orbit owns it`, until this orbit takes it over, as it does today) or
while the workspace's open session, another session, runs work (`waiting: the open session is
busy`, until it's idle). The Domain rules `can_free_waiting` (the open session going idle, or
`OwnershipTaken`) and `pick_waiting` (the repositories `waiting` in that workspace, in a `running`
batch) say which repositories such an event starts again. One being started when the event comes
may have read the workspace busy before it was freed; once its start ends, it's started again if
that left it `waiting`, so it doesn't wait for a second event that never comes. Then its session named `batch: <name>` is opened: the open session
already, kept; saved, activated; else made with `NewSession`. The planner is set to `auto` and
sent the stage, its goal, a blank line and its definition of done:

```
Survey the repository.

Definition of done: A bundle describes it.
```

The repository is `running` that stage, and a refusal, such as from a workspace without a
planner, leaves it `stuck` with the refusal's message.

**Moving on.** When auto ends the stage's goal in its batch session, `done` sends the next stage
the same way, or, after the last, makes the repository `done`. Any other ending makes it `stuck`,
with the ending in words: `a phase landed nothing`, `the planner planned nothing more`, or `auto
reached its phase cap without a message from you`. Its `phase` is the phases auto ran, and starts
at 0 with each stage. Auto ending in another session of the same workspace, such as one you
made there, moves no repository: the Domain rule `pick_ended` picks only the repositories whose
batch session it's of, and `is_relaunched` says one left `running` gets its next stage.

**Stuck, and picking it up again.** A stuck repository's place goes to the next in line; steer
it in its batch session as in any `auto` session. Once that stage's goal ends `done` there, the
batch picks it up again: it goes to the front of the line, `queued` at the next stage (or `done`
after the last), and takes the next free place. Messages you send to a batch session's planner
steer it as in `auto`, and usage limits and outages pause each session as they do any.

**Finishing.** Once every repository is `done`, `stuck` or `failed`, the batch is `finished`,
and its sessions are kept. A finished batch whose stuck repository is picked up again is
`running` again until every repository is settled once more.

**Starting failing partway.** When starting a repository fails partway, such as its connection
to the control plane ending, it's logged and the repository frees its place: one `cloning` is
`failed` and one `running` is `stuck`, each with the error's message (such as `The connection to
the control plane ended before it answered.`), and one `waiting` is `queued` again. One still
`queued`, as when the store can't save its first change, is started again once the runner hears
anything more. An auto ending the store can't save is kept, and moves its repository on, in the
order heard, once the runner hears anything more.

Every change is saved in the store and told to every frontend with `BatchesChanged`. Each stage
a repository runs is recorded in an `orbit.batch.stage` span, with the batch's name
(`orbit.batch.name`), the workspace id (`orbit.workspace.id`), the stage's index
(`orbit.batch.stage`) and how it ended (`orbit.batch.outcome`: the auto ending once it's saved,
`refused`, or `failed` when starting it failed partway). The runner starts with no span current, so each stage's span starts its own
trace, and its spans and commands record on nothing that started it.

## The states

A batch is `running`, `stopped` or `finished`, once every repository is `done`, `stuck` or
`failed`. A repository is:

| State | Meaning | Changes when |
|---|---|---|
| `queued` | Waiting in line for a place among the batch's `parallel`. | A place frees. |
| `waiting` | Another orbit owns its workspace, or its open session is busy. | This orbit takes it over, or the session is idle. |
| `cloning` | Its URL is being cloned. | The clone is served, or fails, or starting it fails. |
| `running` | Its planner works on a stage. | Auto ends the stage's goal, or starting it fails. |
| `stuck` | A stage's run stopped short of its goal; steer it in its session. | That stage's goal ends `done`. |
| `done` | Its last stage is done. | Never. |
| `failed` | It can't run, as its reason says. | Never. |

## Status

`orbit batch status` prints a line for each batch the server keeps, or `No batches.`:

```
bug-sweep · running · 37/100 done · 4 running · 2 stuck · 1 failed
```

after the name and state, how many repositories are done, then how many are running (cloning
included), waiting, stuck and failed, each only if any are. `orbit batch status <name>` prints that
batch's line, then a line for each repository, with its stage counted from 1 and titled, its state,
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
from each `BatchesChanged`, until the batch is `finished`; then a summary line, and exit with
status 0:

```
/code/one · stage 2/4 Find bugs · running
/code/two · stage 1/4 Analyse · stuck: a phase landed nothing
Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.
```

`start --follow` prints every repository at the first change after it started. A batch finished
already prints the summary at once. Ctrl+C prints `Detached; the batch carries on.` and exits with
status 130, the batch running on in `orbit serve`. A lost connection prints why, such as `The
connection to orbit closed.`, and exits with status 1, as does a batch that's gone. `--follow`
without a name is a usage error: `Name the batch to follow: orbit batch status NAME --follow.`,
status 2. The lines come from `orbit.headless.batch_status`.

---
type: concept
title: Running batches
description: Starting a batch on orbit serve with orbit batch start, the states of a batch and its repositories, and orbit batch status.
covers:
  - src/orbit/cli/batch.py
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
absolute path to it.` or `/etc is outside the browsable root /code.` A refused batch is neither
kept nor told to anyone. The server also refuses a name it keeps a batch under already: `A batch named bug-sweep
exists.` (Starting a running batch's name again to update it comes later; see the
[batches plan](../plans/00059-feature-batches.md).) Accepted, the batch is `running` and each of
its repositories `queued` at its first stage, but for one another batch not yet finished
(`running` or `stopped`) lists already, which is `failed` with the reason `in batch <name>`,
naming the earliest such batch, and every frontend is told (see
[Batches on the wire](../protocol/batches.md)). An entry that repeats one before it, word for word or as the same
repository, is dropped rather than failed, from the kept batch's spec too, so a repository is
queued once and counted once. The server starts one batch at a time, so of two starts of the
same name at once the second is refused `busy`. Running each repository's stages comes later.

The server keeps its batches in the `batches` table of its database, `orbit.db`. A row it can't
read, as one a newer orbit wrote or a corrupt one, is logged as a warning and left out, so the
others are still listed. When the store can't be read at all, frontends are still greeted, with
no batches listed, a start is refused as `internal`, and the batches are read again the next
time they're asked for.

## The states

A batch is `running`, `stopped` or `finished`, once every repository is `done`, `stuck` or
`failed`. A repository is:

| State | Meaning |
|---|---|
| `queued` | Waiting in line for a place among the batch's `parallel`. |
| `waiting` | Another session there is busy; its batch session opens once it's idle. |
| `cloning` | Its URL is being cloned. |
| `running` | Its planner works on a stage. |
| `stuck` | A stage's run stopped short of its goal; steer it in its session. |
| `done` | Its last stage is done. |
| `failed` | It can't run, as its reason says. |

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

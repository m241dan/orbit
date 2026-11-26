---
type: concept
title: orbit overview
description: Writing the project overview from the command line, handed to the orbit serve running or run in-process in a session named overview, uncommitted with --no-commit, with its progress lines, pauses, Ctrl+C and exit codes.
covers:
  - src/orbit/cli/overview.py
  - src/orbit/headless/*.py
---

# orbit overview

`orbit overview` writes or updates the [project overview](project-overview.md),
`docs/overview.html`, from the command line, and waits until it's done, even where orbit isn't
running or never has:

```sh
cd ~/code/project && orbit overview
```

It works on the project in the current directory, or the one `--workspace` (`-C`) names, its git
repository's top level inside one, and takes `--state-dir` and `--config-dir` as `orbit chat`
does.

## Where it runs

When an `orbit serve` is running for this account, found as `orbit chat` finds it (see [Finding
the server](../serving/finding-the-server.md)), `orbit overview` hands the work to it: it joins
it as a frontend, greeting it as `orbit-overview`, attaches to the open session of the workspace
at the project's path, and acts there. It starts no run of its own there: the overview writer's
task waits in that session's task list and runs with its run. A server that doesn't serve the
project fails it, saying `The orbit running here doesn't serve <path>; add it there, or stop that
orbit to run orbit overview on its own.` A read-only orbit, another owning the repository, queues
the work as it queues any (see [Owning the repository](../workspaces/owning-the-repository.md)),
adding no task yet, as does one taking ownership until the work it queued has run: when the
`FireTrigger` is accepted as queued until the orbit owns the repository, its `CommandAccepted`'s
`disposition` `queued_until_owned`, with no writer's task on the list, the command prints
`Queued: the overview waits for the orbit that owns the repository.` once and keeps waiting,
then follows the writer's task once the task list shows one to run or running, as when the orbit
takes ownership and runs its queued work. The backend says so, rather than the command guessing
from the snapshot's `read_only`, which a takeover under way or finished since leaves stale. A
trigger accepted as handled with no writer's task fails with `Orbit queued no overview-writer
task.`

Otherwise it runs orbit itself, in-process, as `orbit chat` does, in a new session named
`overview`, kept in the store like any session, and with reviews off, since the command exits
once the work lands. It starts the run the writer's task waits in, as `RunTasks` does. Outside a
git repository there's no worktree, so the writer writes `docs/overview.html` in place and
nothing is committed (see [Where tasks run](worktree.md)).

Either way it fires the `overview` trigger with `FireTrigger`, sending only commands the protocol
already has, and follows the `overview-writer` task still to run or running, the one it queued,
or the one already queued if firing queued nothing new.

## --no-commit

`orbit overview --no-commit` writes the page into the working tree uncommitted, as a run outside
git always does: it runs orbit in-process without a worktree, as `--no-worktree` does, so the
writer writes `docs/overview.html` and `docs/overview-assets/` in place and nothing is committed.
It can't be handed off: when an `orbit serve` is running here, it sends that orbit nothing,
prints `--no-commit can't be handed to the running orbit; stop it or drop --no-commit.` and exits
with status 1.

## What it prints

One plain line per step of the writer's task, as it begins: `Writing the overview…` while the
writer runs, `Verifying…` while the verification steps check its work, and `Landing…` once its
commit is merged; a step the task goes back to, such as writing again after a failed check, is
said again. When a [merge hold](../verification/merge-holds.md) is on as the task completes,
its commit waits on `orbit/coder` for the hold to lift: it prints `Waiting to land: a merge hold
is on.` once and keeps waiting, then ends as below once the work merges, or, if the work stops
waiting with no merge, prints `The overview's work stopped waiting on the merge hold without
landing.` Then one of:

- `Landed docs/overview.html in <short sha>.`, its commit merged into the branch (see [How work
  lands](landing.md));
- `Wrote docs/overview.html.`, the work done in place, outside git;
- `Wrote docs/overview.html (not committed).`, the work done in place with `--no-commit`;
- why it failed: the task's reason, such as `The overview writer gave up: <reason>` or `The
  overview didn't pass verification: Unit tests failed`, or the landing's `conflict`, `blocked`
  or `detached` message, the work kept on `orbit/coder`.

While the session's run is paused for the usage limit or an API outage (see
[Pauses](pauses.md)), it prints `Paused: usage limit on claude; waiting.` or `Paused: claude's
API isn't answering; waiting.` once per pause, and carries on when the pause lifts.

A refused `FireTrigger`, such as with the `overview-writer` role or the `overview` trigger
disabled in the project's config, prints the refusal's message (see [The project
overview](project-overview.md)). A link to the server that fails for good prints why, as do
events that end before the task does, `The connection to orbit closed before the overview was
written.`

Text that comes from the control plane, such as the reason the writer gave up with, a merge's
or a refusal's message, why the link ended or a pause reason this orbit doesn't know, is printed
without its control characters: tabs and line breaks become spaces and every other C0 or C1
control character, ESC and BEL among them, is dropped, so an agent can't steer the terminal
with escape sequences, such as rewriting earlier lines or writing to the clipboard.

## Ctrl+C

Ctrl+C stops the writer's agent with `CancelAgent`, as orbit stops a task, its work kept as a
stopped task's (see [Running the task list](runs.md)), and prints `Interrupted: the overview
writer was stopped, its work kept as a stopped task's.` It takes the agent from the session's
snapshot or from the `AgentStarted` that follows. While the writer's task is still pending, as
on a busy `orbit serve`, no agent has started on it yet: Ctrl+C takes the task off the list with
`RemoveTask`, so it doesn't write and land the overview later anyway, and prints `Interrupted
before the overview writer started; its task was taken off the list.` Before any writer's task
is known, as while orbit holds the trigger queued until it owns the repository, it sends nothing and prints
`Interrupted before the overview writer started.` Once the writer's task has completed, as
while its work waits in the coder's tree for a merge hold to lift, there's nothing left to stop:
Ctrl+C sends nothing, and prints `Interrupted: the overview's work stays waiting and lands when
the merge hold lifts.` The commit still merges once the hold lifts, with nobody watching. It
gives up a pause the same way, and exits 130 in every case.

## Exit codes

| Status | When |
|---|---|
| 0 | The overview landed, after any merge hold lifted, or was written in place outside git or with `--no-commit`. |
| 1 | It failed: the task ended undone, its work couldn't land or stopped waiting on a merge hold without landing, the trigger was refused, or the connection failed; or `--no-commit` was refused, an orbit serve running here. |
| 130 | Ctrl+C interrupted it. |
| 2 | It couldn't start: a workspace that doesn't exist, or a server found here whose token, user config or certificates can't be used. |

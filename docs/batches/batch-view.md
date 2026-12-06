---
type: concept
title: The batch view
description: The batches in the TUI's workspace picker, starting one from a file there, the workspaces they hide, and the batch view of one batch's repositories, which stops, resumes and deletes it and opens a repository's batch session.
covers:
  - src/orbit/tui/batches.py
  - src/orbit/tui/batch_files.py
  - src/orbit/tui/view/batches.py
---

# The batch view

A TUI connected to an `orbit serve` that keeps batches (see
[Running batches](running-batches.md)) shows them in its
[workspace picker](../workspaces/workspace-picker.md), and each one's repositories in the batch
view. Both follow the batches live, from `Catalog.batches` and the control-plane events
`BatchChanged` and `BatchDeleted`, each about one batch, which the TUI applies to the list it
keeps: a batch changed replaces the one of its name in place, a new one goes last, and a batch
deleted goes, the others keeping their order.

## In the workspace picker

The picker lists one row per batch, after the workspaces and the clones under way and before
`Start a batch from a file…` and `Add a path or URL…`:

```
Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck
```

After its name come its state (`running`, `stopped` or `finished`), how many of its repositories
are `done`, then how many are running (`running` or `cloning`), `waiting`, `stuck` and `failed`,
each left out while it's zero. Names and reasons show as plain text, brackets and all.

While a batch exists, the workspaces it holds are left out of the picker's plain list: each of its
repositories' once served, and its hub's, the workspace at its `hub` path. Deleting the batch
brings them back. A workspace in no batch shows as it always has.

`enter` on a batch's row opens its batch view. `x` on it does nothing, as removing workspaces stays
per workspace.

## Starting a batch from a file

`enter` on `Start a batch from a file…` asks for the path of a batch file on the TUI's machine,
in the text box under the list (`enter start · esc back`; `esc` goes back to the list). `enter`
there goes back to the list and reads the file, and its repository list relative to it, off the
event loop, as `orbit batch start` does: relative entries are made absolute from the list's
directory, and a relative `hub` from the batch file's. A file that can't be read, isn't TOML or
breaks a batch file's rules, such as a stage without `done`, sends nothing; its problems show
under the list as `orbit batch check` words them, one line each, such as
`error: Stage Map has no done; say when its goal is met.`, as written, never as markup and
without control characters, so a stage titled `[WIP] Map` shows its brackets. Otherwise the TUI sends `StartBatch`
with the batch read, as a control-plane command, and once the server accepts it the batch's view opens, as soon as the
batch is listed. A refusal, such as a local orbit's, shows why under the list.

Only the rules about the batch alone are checked here; the checks of the paths themselves, which
`orbit batch check` makes on its own machine, are left to the server.

## The batch view

A title line with the batch's row, then one row per repository, in the repository list's order:

```
one · stage 2/4 Find bugs · running · phase 3
/code/two · stage 1/4 Map · queued
three · stage 2/4 Find bugs · stuck: the planner planned nothing more
```

Each row has the repository's workspace's label once it's served, else its list entry, its stage
counted from 1 with its title (a repository `done` shows the last), its state, with the reason
for one `waiting`, `stuck` or `failed`, and its run's phase once it has one. Rows change in place as
`BatchChanged` comes, the highlight staying on its repository; the view goes back to the picker
if the batch is deleted while it's open.

`j`/`k` and the arrows move, and `esc` goes back to the workspace picker; the keys are listed
under the view. `enter` on a repository
whose workspace has a `batch: <name>` session closes the pickers, moves the chat to that workspace
and attaches to that session, as picking it in the
[session picker](../sessions/session-picker.md) does: read-only, with the offer to make it the
active session, when it isn't the workspace's active session, and a refusal opens that workspace's
session picker saying why. When the workspace picker was open at startup, or after the chat lost
its workspace, this is the startup pick: once the attach is sent, the command orbit was started
with (such as `orbit run`'s) goes out, only once, and a refusal opens the session picker as at
startup, where `esc` quits orbit. On a repository without one, such as one `queued`, `cloning`, or
`failed` before it was served, nothing is sent and the line under the list says
`Not started yet.`

## Stopping, resuming and deleting

The batch view's keys act on its batch, as the `orbit batch` commands do:

| Key | Does | While the batch is |
|---|---|---|
| `s` | stops it, letting the running phases finish (`StopBatch`, `mode="finish"`) | `running` |
| `S` | asks `Cancel the running work in <n> repositories?`, and on `y` stops it now (`mode="now"`) | `running` or `stopped` |
| `r` | resumes it (`ResumeBatch`) | `stopped` or `finished` |
| `x` | asks `Delete batch <name>? Its sessions are kept.`, and on `y` deletes it (`DeleteBatch`) | any state |

In the other states a key does nothing. `n` or `esc` answers a question no, sending nothing. A
refusal, such as deleting a running batch (`Stop the batch first.`), shows under the list until
the next change is sent; a deleted batch's view goes back to the picker as `BatchDeleted`
drops it.

The rules (`word_repo`, `find_batch_session`, `can_act`, `word_stop_now`, `word_delete`) and the
`BatchList` controller live in `orbit.tui.view.batches`, the picker's batch rows (`word_batch`,
`find_batched_workspaces`, `word_file_error`) in `orbit.tui.view.workspaces`, reading a batch
file (`read_batch_file`, through `orbit.protocol.batches`' `read_batch`, as the CLI reads one)
in `orbit.tui.batch_files`, and the screen, `BatchScreen`, in `orbit.tui.batches`. The words a
batch's line and a repository's row share with `orbit batch status` (`word_batch_parts`, `word_repo_parts`, built from
`word_stage` and `word_repo_state`, `find_batch` and the ` · ` `SEPARATOR`) are written once, in `orbit.protocol.batches`; the view adds only the `Batch `
prefix, the workspace's label or entry leading a repository's row, and the `Text` wrapping.
Finding a repository's batch session is shared with the server too: `orbit.protocol.batches`'
`find_batch_session` looks it up by `find_workspace` and `find_session_named`, which
`orbit.protocol` keeps beside `WorkspaceEntry`, and the view's `find_batch_session` only wraps it
in an `Attach`.

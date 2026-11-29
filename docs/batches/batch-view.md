---
type: concept
title: The batch view
description: The batches in the TUI's workspace picker, the workspaces they hide there, and the batch view of one batch's repositories, which opens a repository's batch session.
covers:
  - src/orbit/tui/batches.py
  - src/orbit/tui/view/batches.py
---

# The batch view

A TUI connected to an `orbit serve` that keeps batches (see
[Running batches](running-batches.md)) shows them in its
[workspace picker](../workspaces/workspace-picker.md), and each one's repositories in the batch
view. Both follow the batches live, from `Catalog.batches` and the control-plane event
`BatchesChanged`.

## In the workspace picker

The picker lists one row per batch, after the workspaces and the clones under way and before
`Add a path or URL…`:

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
`BatchesChanged` comes, the highlight staying on its repository; the view goes back to the picker
if the batch is deleted while it's open.

`j`/`k` and the arrows move, and `esc` goes back to the workspace picker. `enter` on a repository
whose workspace has a `batch: <name>` session closes the pickers, moves the chat to that workspace
and attaches to that session, as picking it in the
[session picker](../sessions/session-picker.md) does: read-only, with the offer to make it the
active session, when it isn't the workspace's active session, and a refusal opens that workspace's
session picker saying why. On a repository without one, such as one `queued`, `cloning`, or
`failed` before it was served, nothing is sent and the line under the list says
`Not started yet.`

The rules (`word_repo`, `find_batch_session`) and the `BatchList` controller live in
`orbit.tui.view.batches`, the picker's batch rows (`word_batch`, `find_batched_workspaces`) in
`orbit.tui.view.workspaces`, and the screen, `BatchScreen`, in `orbit.tui.batches`.

---
type: concept
title: Batches in the web app
description: The batches in the web app's workspace picker and the workspaces they hide, the batch view of one batch's repositories, which stops, resumes and deletes it and opens a repository's batch session, and the toast every tab shows as a batch finishes.
covers:
  - web/src/view/batches.ts
  - web/src/state/batches.ts
  - web/src/state/toasts.ts
  - web/src/control/batch.ts
  - web/src/ui/BatchView.tsx
  - web/src/ui/Toasts.tsx
---

# Batches in the web app

The web app shows the batches an `orbit serve` keeps (see [Running
batches](../batches/running-batches.md)) as the TUI's [batch view](../batches/batch-view.md)
does, in its words. It keeps them from `Catalog.batches` and follows `BatchChanged` and
`BatchDeleted` (see [Batches](../protocol/batches.md)): a batch changed replaces the one of its
name in place, a new one goes last, and a batch deleted goes, the others keeping their order.
Starting a batch from a file isn't offered yet.

## In the workspace picker

The [workspace picker](pickers.md#the-workspace-picker) lists a row per batch, after the
workspaces and the clones under way and before `Add a path or URL…`:

```
Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck
```

After its name come its state (`running`, `stopped` or `finished`), how many of its repositories
are `done`, then how many are running (`running` or `cloning`), `waiting`, `stuck` and `failed`,
each left out while it's zero. While a batch exists, the workspaces it holds are left out of the
list: each of its repositories' once served, and its hub's, the workspace at its `hub` path.
Deleting the batch brings them back.

`enter` or a click on a batch's row opens its batch view over the picker. `x` on it does nothing,
and it has no `Remove` button.

## The batch view

A modal titled `Batch`: the batch's row, then one row per repository, in the repository list's
order, such as `one · stage 2/4 Find bugs · running · phase 3`: its workspace's label once it's
served, else its list entry, its stage counted from 1 with its title, its state, with the reason
for one `waiting`, `stuck` or `failed`, and its run's phase once it has one. The rows change in
place as `BatchChanged` comes, the highlight staying on its repository; the view goes back to the
workspace picker once the batch is gone, as `BatchDeleted` or a `Catalog` without it says.

`j`/`k` or the arrows move, and `esc` or `Back` goes back to the workspace picker; the hint under
the list reads `j/k move · enter open · s stop · S stop now · r resume · x delete · esc back`.
`enter` or a click on a repository whose workspace has a `batch: <name>` session closes the
pickers and sends `Attach(workspace, session)`, putting the app on that session once its
`Snapshot` comes, read-only while it isn't the workspace's active session; a refusal opens that
workspace's [session picker](pickers.md#the-session-picker), saying why. On a repository without
one, such as one `queued`, nothing is sent and the line under the list says `Not started yet.`

## Stopping, resuming and deleting

The keys, and the buttons beside the hint, act on the batch as the TUI's do:

| Key | Button | Does | While the batch is |
|---|---|---|---|
| `s` | `Stop` | stops it, letting the running phases finish (`StopBatch`, `mode="finish"`) | `running` |
| `S` | `Stop now` | asks `Cancel the running work in <n> repositories?`, and on `y` stops it now (`mode="now"`) | `running` or `stopped` |
| `r` | `Resume` | resumes it (`ResumeBatch`) | `stopped` or `finished` |
| `x` | `Delete` | asks `Delete batch <name>? Its sessions are kept.`, and on `y` deletes it (`DeleteBatch`) | any state |

In the other states a key does nothing and its button is disabled. A question is a modal titled
`Stop the batch now` or `Delete the batch`, where `y` or its `stop now` or `delete` button
confirms, and `n`, `esc` or `cancel` answers no, sending nothing. A refusal, such as deleting a
running batch (`Stop the batch first.`), shows under the list until the next change is sent.

## The toast as a batch finishes

Every tab of the app, whatever it shows, shows a toast in the page's corner when `BatchFinished`
comes: `Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.`, bordered as news when none is
stuck or failed and as a warning otherwise. It goes on a click, or after five seconds, as long as
the TUI keeps it; several stack, oldest first. The web app rings no bell.

## The code

The wording and rules, ported from `orbit.protocol.batches`, `orbit.tui.view.batches`, the batch
rows of `orbit.tui.view.workspaces` and `orbit.tui.view.batch_end`, are pure functions in
`web/src/view/batches.ts`: `wordBatch`, `wordRepo`, `findBatchedWorkspaces`, `findBatchSession`,
`canAct`, `confirmStopNow`, `confirmDeleteBatch`, `putBatch`, `dropBatch` and
`wordBatchFinish`. The app's state (`web/src/state/app.ts`) keeps the `batches` and the
`toasts` (`web/src/state/toasts.ts`), and the open workspace picker its `batch` view
(`web/src/state/batches.ts`: the batch it shows, its highlight, its note and what it asks), which
`followBatchView` closes once the batch is gone and keeps on its repository as the batches change;
`listPickerRows` and `listUnbatched` give the picker's rows without the workspaces the batches
hold. `BatchControl` (`web/src/control/batch.ts`), owned by the workspace picker's controller,
opens a repository's batch session, sends the batch's commands and binds the view's keys, which
the picker hands over while the view is open; `web/src/ui/BatchView.tsx` and
`web/src/ui/Toasts.tsx` lay them out.

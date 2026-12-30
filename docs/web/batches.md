---
type: concept
title: Batches in the web app
description: The batches in the web app's workspace picker and the nav, beside every workspace, starting one from a batch file and its repository list chosen in the browser, the batch view, a page filling the centre column and the right panel's width with one batch's counts, progress bar, state chips, repository filter and repository table, which stops, resumes and deletes it and opens a repository's batch session, and the toast every tab shows as a batch finishes.
covers:
  - web/src/view/batches.ts
  - web/src/state/ids.ts
  - web/src/state/batches.ts
  - web/src/state/toasts.ts
  - web/src/control/batch.ts
  - web/src/ui/BatchView.tsx
  - web/src/ui/Toasts.tsx
  - web/src/view/batchFile.ts
  - web/src/view/batchStart.ts
  - web/src/control/batchStart.ts
  - web/src/ui/BatchStartDialog.tsx
  - web/src/view/nav.ts
---

# Batches in the web app

The web app shows the batches an `orbit serve` keeps (see [Running
batches](../batches/running-batches.md)). It keeps them from `Catalog.batches` and follows `BatchChanged` and
`BatchDeleted` (see [Batches](../protocol/batches.md)): a batch changed replaces the one of its
name in place, a new one goes last, and a batch deleted goes, the others keeping their order.
It starts a batch from a batch file and its repository list chosen in the browser (see [Starting
a batch from files](#starting-a-batch-from-files)).

## In the workspace picker

The [workspace picker](pickers.md#the-workspace-picker) lists a row per batch, after the
workspaces and the clones under way and before `Start a batch from a file…` and `Add a path or
URL…`:

```
Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck
```

After its name come its state (`running`, `stopped` or `finished`), how many of its repositories
are `done`, then how many are running (`running` or `cloning`), `waiting`, `stuck` and `failed`,
each left out while it's zero. Unlike the batch page's `Waiting` card, the line doesn't count
`queued` repositories as waiting: its done count
already says how many are left. The workspaces of its repositories and its hub stay in the list
as any other, whatever the batch's state, so their other sessions are always a pick away.

`enter` or a click on a batch's row opens its batch view, a page filling the centre column in the
picker's place. `x` on it does nothing,
and it has no `Remove` button.

## In the nav

The nav's Batches (see [the shell](shell.md#the-nav)) list each batch with its name, how many of
its repositories are done of all, such as `3/10`, and a bar of its repositories by state, each in
its pill's tone (`REPO_TONES`): done (green), running or cloning (blue), stuck (amber) and failed
(red), queued and waiting ones, plain, left as the bar's track (`countBatch` and `listBatchParts` in `web/src/view/nav.ts`). A click opens the
workspace picker and its batch view in its place, as `enter` on the batch's row in the workspace picker
does (`WorkspacePicking.pickBatch`). The batch the batch view shows has `aria-current="page"`, as
the session viewed does (`viewed` on `NavBatch`).

## Starting a batch from files

`enter` or a click on `Start a batch from a file…` opens a dialog titled `Start a batch`, with
`orbit.css`'s `.dialog` look, over the picker, and with it the browser's file chooser (an `<input
type="file" multiple>`, labelled `Batch file and repository list`), taking the [batch
file](../batches/batch-files.md) and, as it names one, its repository list, chosen together; files
dropped on the dialog are chosen too. The app reads them in the browser: the batch file is the
first chosen whose name ends in `.toml`, else the first naming a repository list (`repos`) that
no other chosen file names as its own, so a list chosen after its batch file, or before it, is
never read as the batch file, else the first; its list the file named
as the last part of its `repos`, such as `repos.txt` for `lists/repos.txt`. While that one isn't
among them, the dialog asks for it by name, `The batch file names its repository list repos.txt;
choose it too.`, and holds the batch file, so the list chosen next joins it; a file chosen again
takes the place of the one of its name.

The browser checks only what the server can't say for it: that the batch file is TOML, that its
`repos` names the list, and that it has no key a batch file doesn't have, at the top (`name`,
`repos`, `parallel`, `hub`, `stages`) or in a `[[stages]]` table (`title`, `goal`, `done`,
`handoff`), the fields of the generated `BatchSpec` and `StageSpec`, which the compiler keeps the
lists in step with, as the server drops such a key unread, so a misspelt `handof` would start a batch
without its handoff. The dialog says what the files give, a line each: a refusal shows its
problems as `orbit batch check` words them, such as `error: stages.0.handof: Extra inputs are not
permitted`; files read show `Batch bug-sweep: 2 repositories, 1 stage.`, or `2 repositories, 1
stage.` when the file gives no string `name`, counting no stages when `stages` isn't a list.
Everything else, required fields, types, ranges and the batch's rules, the server checks and
words as the batch starts (see [Wire format](../protocol/wire-format.md)), such as `spec.name:
Field required` or `Stage Map has no done; say when its goal is met.` The browser's files say nothing of where they are on the server's host, so an entry that's
a relative path or starts with `~` is refused here, `error: ../app: give an absolute path on the
server's host or a URL`, where `orbit batch start` makes it absolute from the
list's directory. Absolute paths and URLs go as they are; the hub is left to the server, which
refuses one that isn't absolute.

`enter` or `Start`, enabled once the files are read, every entry is anchored and no unknown key
is present, sends `StartBatch(spec)`, a control-plane command, its spec the batch file's table
with `repos` replaced by the list's entries and no defaults filled in; the server fills them. The
server's refusal, such as `invalid` with `spec.name: Field required` or for a path that isn't a
repository, shows in the dialog's alert, and the dialog stays open with the files chosen held. Accepted, the dialog closes and the batch's row comes with
`BatchChanged`; for a name a batch has already, the line under the picker's list says what the
update did, from `batch_update`, as `orbit batch start` words it: `Updated batch bug-sweep: 1
added, 0 dropped, 2 kept though removed (already started).` `esc` or `Back` goes back to the
picker; the hint reads `enter start · esc back`.

## The batch view

A page filling the centre column, over the conversation, with the nav beside it (decision 39 of
the plan [Web redesign](../plans/00064-feature-web-redesign.md)); the workspace picker doesn't
show while it's open, though its keys stay the picker's, handed to the view, and the page is still
a dialog named `Batch`, focused as it opens. While it shows, the right panel is hidden and the page
takes its width too; closing it, by `esc` back to the workspace picker or attaching to a
repository's session, puts the panel back as it was, the sidebar, the inspector or none, as
`ctrl+b` left it (decision 48; `isRightPanelShown` in `web/src/state/shown.ts`, which leaves the
`sidebar` state alone). Its head, like the top bar, gives the batch's name, its state as a pill
(running blue, stopped amber, finished green, `BATCH_TONES`), how many repositories and stages it
has (`100 repositories · 4 stages`, `wordBatchMeta`; the wire carries no batch file's path to
show) and the buttons (see [Stopping, resuming and deleting](#stopping-resuming-and-deleting)),
each with its key as a badge, then `Back` with `esc`. Under it, a card per count: `Done` of all,
then `Running` (`running` or `cloning`), `Waiting` (`waiting` or `queued`), `Stuck` and `Failed`
(`countDone`, `listBatchCounts`); a stacked bar of the repositories by state, as the nav's
(`listBatchParts`); and a table of the repositories, in the repository list's order, its columns
`Repository` (a `StatusIcon` of the state's look, named by the state, `findRepoLook`, before its
workspace's label once it's served, else its list entry, `nameRepo`), `Stage` (counted from 1
with its title, `2/4 Find bugs`), `State` (the state as a pill in its tone, `REPO_TONES`: running
and cloning blue, stuck amber, done green, failed red, queued and waiting plain, the tone each
state shows in on the cards and the bar too; then, muted, the
reason for one `waiting`, `stuck` or `failed`, such as `stuck` `the planner planned nothing more`,
or the phase a running one's run is in, `phase 3`, `wordRepoDetail`), and an `Open session`
button, which does what `enter` on its row does, or, for a repository without its batch session
yet, `no session yet`, muted, in its place; both run to the column's right edge. The rows change in place as `BatchChanged` comes, the
highlighted one tinted and the highlight staying on its repository; the view goes back to the
workspace picker once the batch is gone, as `BatchDeleted` or a `Catalog` without it says.
The cards keep their height, so the page scrolls rather than the table shrinking and hiding
rows, and the page leaves room under the last row for a toast, so a toast in the corner doesn't
cover it.

Between the bar and the table (decision 7 of the plan [Web UI tweaks and
fixes](../plans/00066-feature-web-ui-tweaks.md)), a row of chips, `orbit.css`'s `.segmented`
buttons, one `aria-pressed` at a time: `All <n>`, `Needs attention <n>` (`stuck` and `failed`),
`Running <n>` (`running` and `cloning`, as the `Running` card counts) and `Done <n>`, each counting
all the batch's repositories, whatever is filtered (`listRepoChips`); and at the row's right a
`Filter repositories…` box. The table shows the repositories in the pressed chip's states whose
list entry or name shown holds the box's text, whatever its case (`filterRepos`); with none, it
says `No repositories match.` (`wordNoMatch`). `All` is pressed and the box empty as the view
opens, so viewing another batch starts afresh; the filter is kept nowhere else. Pressing a chip or
typing highlights the first row shown. Keys typed in the box type, as in the composer's box, and
`esc` there hands focus back to the page, whose keys then work again.

`j`/`k` or the arrows move over the rows shown, and `esc` or `Back` goes back to the workspace picker. No line of key
hints shows under the table: the keys show in the buttons' badges and the [shortcut
sheet](keys.md#the-shortcut-sheet). A row's `Open session` button focused takes the highlight, and
focus follows the highlight while one has it; moved onto a row without a button, focus goes to the
page, so no other row's button keeps it. `enter`, or `Open session`, on a repository whose workspace has a `batch: <name>`
session closes the pickers and sends `Attach(workspace, session)`, putting the app on that session once its
`Snapshot` comes, read-only while it isn't the workspace's active session; a refusal opens that
workspace's [session picker](pickers.md#the-session-picker), saying why. On a repository without
one, such as one `queued`, nothing is sent and the line under the table says `Not started yet.`

## Stopping, resuming and deleting

The keys, and the buttons in the page's head, act on the batch:

| Key | Button | Does | While the batch is |
|---|---|---|---|
| `s` | `Stop` | stops it, letting the running phases finish (`StopBatch`, `mode="finish"`) | `running` |
| `S` | `Stop now` | asks `Cancel the running work in <n> repositories?`, counting those `running` or `cloning`, as the `Running` card does, and on `y` stops it now (`mode="now"`) | `running` or `stopped` |
| `r` | `Resume` | resumes it (`ResumeBatch`) | `stopped` or `finished` |
| `x` | `Delete` | asks `Delete batch <name>? Its sessions are kept.`, and on `y` deletes it (`DeleteBatch`) | any state |

In the other states a key does nothing and its button is disabled. A question is a dialog titled
`Stop the batch now` or `Delete the batch`, opening with `cancel` focused, where `y` or its
primary `stop now` or `delete` button confirms, and `n`, `esc`, `cancel` or `enter` on the
focused `cancel` answers no, sending nothing. A refusal, such as deleting a
running batch (`Stop the batch first.`), shows under the table until the next change is sent.

## The toast as a batch finishes

Every tab of the app, whatever it shows, shows a toast in the page's corner when `BatchFinished`
comes: `Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.`, as `orbit.css`'s toast with a
status icon of its tone (`TOAST_LOOKS`): a done tick as news when none is stuck or failed, and a
failed mark as a warning otherwise. It goes on a click, or after five seconds; several stack, oldest first. The web app rings no bell.

## The code

The wording and rules, `orbit.protocol.batches`' among them, are pure functions in
`web/src/view/batches.ts`: `wordBatch`, `wordBatchMeta`, `nameRepo`, `wordStage`,
`wordRepoDetail`, `REPO_TONES`, `findRepoLook`, `countDone`, `listBatchCounts`, `listRepoChips`,
`filterRepos`, `wordNoMatch`, `findBatchSession`,
`canAct`, `wordStopNow`, `wordDelete`, `putBatch`, `dropBatch` and
`wordBatchFinish`. The repository states are grouped there once, `RUNNING_STATES` (`running`,
`cloning`), `WAITING_STATES` (`waiting`, `queued`), `ATTENTION_STATES` (`stuck`, `failed`) and
`DONE_STATES`, with `REPO_STATES` holding every state (the `all` chip's), counted by
`countRepos`; each state's tone is `REPO_TONES` alone, which the pills, the cards and the nav's
bar all read, the bar through `listToneStates`, the states showing in a tone; `findRepoWorkspace` finds the workspace serving a
repository, for its name and its batch session, by its id through `findById`
(`web/src/state/ids.ts`), the one way the app finds an entry (a workspace, a session, a task, a
conversation entry) by id, in an index built once per array with the first of an id winning, so filtering and naming a batch's rows costs its repositories once rather than
repositories × workspaces. The app's state (`web/src/state/app.ts`) keeps the `batches` and the
`toasts` (`web/src/state/toasts.ts`), and the open workspace picker its `batch` view
(`web/src/state/batches.ts`: the batch it shows, its filter, its highlight among the rows shown,
and its note), which `followBatchView` closes once the batch is gone and keeps on its
repository among the rows shown as the batches change;
`listPickerRows` gives the picker's rows through `listWorkspaceRows`
(`web/src/view/workspaces.ts`): every workspace, the batches' among them, then the clones, the
batches, `start` and `add`. `BatchControl` (`web/src/control/batch.ts`), owned by the workspace picker's controller,
opens a repository's batch session, sends the batch's commands and binds the view's keys, which
the picker hands over while the view is open; `findShownBatch` works out the view, its batch and
the rows its filter keeps, which the app does once per render and hands to the page, while `isBatchShown` says whether the page shows without filtering; `web/src/ui/BatchView.tsx` and
`web/src/ui/Toasts.tsx` lay them out, the page passed to the shell's `Frame`
(`web/src/ui/Frame.tsx`) to fill the centre column (`Batch` in `web/src/app/App.tsx`). The
questions are the app's one confirm (see [The confirms](running.md#the-confirms)), built by
`confirmStopNow` and `confirmDeleteBatch` in `web/src/view/confirm.ts`; a question about a batch
closes as the batches change once its batch is gone, and while it stays the stop-now question is
rebuilt from the changed batch, so its count of running work stays live.

`web/src/view/batchFile.ts` reads a batch file, parsing TOML with `smol-toml`: `parseReposPath`,
`parseRepositoryEntries` and `classifyEntry` mirror `orbit.protocol.batches`' functions of those
names, and `parseBatchFile` gives the table with the list's entries, refusing only keys a batch
file doesn't have, in pydantic's words. `web/src/view/batchStart.ts` decides which file
chosen is which (`readChosen`, `keepChosen`), refuses the entries the browser can't anchor
(`findUnanchored`) and words the dialog. The open workspace picker keeps the dialog's `starting`
(`web/src/state/batches.ts`: the files chosen and the server's refusal); `BatchStarting`
(`web/src/control/batchStart.ts`), owned by the workspace picker's controller, reads the files,
sends `StartBatch` and binds `enter` and `esc`, and `web/src/ui/BatchStartDialog.tsx` lays it
out.

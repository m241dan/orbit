---
type: concept
title: Running, stopping and resetting from the web app
description: The web app's ctrl+r, ctrl+s, ctrl+x, alt+n and ctrl+f, and their buttons in the top bar, its ⋯ menu and the panel header, running the tasks, stopping the run or a role's turn, resetting a conversational role and releasing the merge hold, the y/n confirms before the last two, the one confirm that batch, report and session deletes share, firing triggers with ctrl+g, ctrl+d, ctrl+u, ctrl+a or the top bar's Triggers menu, each button and item showing its key, and where a refusal shows.
covers:
  - web/src/control/run-keys.ts
  - web/src/control/trigger-keys.ts
  - web/src/state/running.ts
  - web/src/state/triggers.ts
  - web/src/view/confirm.ts
  - web/src/ui/TopBar.tsx
  - web/src/ui/PanelHead.tsx
  - web/src/ui/TriggerMenu.tsx
  - web/src/ui/Dropdown.tsx
  - web/src/ui/Kbd.tsx
  - web/src/view/triggers.ts
---

# Running, stopping and resetting from the web app

The web app runs, stops and resets by key or with
the buttons of the top bar and the right panel's header (see
[The web app's shell](shell.md#the-top-bar-and-the-panel-header)), while it views a session with
no picker, modal or editor over it (`web/src/control/run-keys.ts`).

| Key | Button | Does | Sends |
|---|---|---|---|
| `ctrl+r` | Run, in the panel header | Run the tasks that haven't completed (see [Task runs](../tasks/runs.md)); nothing while the run already works | `RunTasks` |
| `ctrl+s` | Stop run, in the top bar | Stop the task run, on any tab | `CancelTurn` for the `work` lane |
| `ctrl+x` | Stop turn, in the top bar's `⋯` menu | Stop the turn of the conversational role whose tab is shown, else the planner's, leaving the run going | `CancelTurn` for that role's lane |
| `alt+n` | Reset, in the `⋯` menu | After a confirm, reset that role (see [Resetting the planner](../planning/resetting.md)) | `ResetConversation` |
| `ctrl+f` | Release hold, in the `⋯` menu while merges are held | Only while merges are held: after a confirm, release the hold (see [Merge holds](../verification/merge-holds.md)) | `ReleaseHold` |

`alt+n` resets where `ctrl+n` would, as browsers keep `ctrl+n` for a new window (see
[The web app's keys](keys.md)). The page takes each of these keys, so `ctrl+r` doesn't reload it
and `ctrl+s` doesn't save it. While you're typing in the prompt, `ctrl+r`, `ctrl+s`, `alt+n` and
`ctrl+f` still act; `ctrl+x` is left to the box, where it cuts.

The buttons and menu items send the same commands, through `RunControl.act`, each enabled while
its key would act: Run not while the run works (it then still looks enabled, marked
`aria-disabled`, a click doing nothing), and none while a picker, modal or the task editor
covers the page. The accent Run button, called `Run tasks`, sits in the right panel's header; Stop
run in the top bar, its icon and label; Stop turn, Reset and Release hold in the top bar's `⋯` menu, Release hold
listed only while merges are held. The `⋯` button is disabled while none of its items acts, and
its menu closes once the page is covered. Stop run, the sidebar toggle, Run and the menus' items
end their tooltips with their keys, named as [the keys](keys.md) name them: `Stop run (ctrl+s)`,
`Reset conversation (alt+n)`; the `⋯` menu's items show it as a badge too, the `Kbd` of
`web/src/ui/Kbd.tsx`, and the panel header's Run says it in its tooltip only, leaving the spend
beside it room. Triggers' tooltip is just `Triggers` and `⋯`'s
`More: stop turn, reset, release hold`. The top bar's buttons show no key badges, Stop run and the
sidebar toggle saying theirs in their tooltips only, so the session's name shows whole at 1440px
beside the running and merge-hold pills (decision 63). The Reports button, which opens the
workspace's [reports](reports.md) as `ctrl+k` does, is at the foot of the nav (see [The web app's shell](shell.md#the-nav)), enabled exactly when that key binds: while
a session is viewed with no picker or modal over it (`canOpenReports` in `web/src/state/app.ts`,
which `ReportsControl.open` checks too).

When each action applies is decided once, in `web/src/state/running.ts`: `findBoundActions` gives
the actions whose keys bind, and `findOfferedActions` those that act, which the buttons enable
and pressing a key or a button needs, and `listMoreActions` what the `⋯` menu lists, Release hold
only while the session's merge holds are non-empty, the same check `findBoundActions` makes, and
whether any listed action is offered, which enables its button. What covers the page is `findCover` in
`web/src/state/app.ts`, the same rule `listKeyLayers` follows, so a new modal stops the keys and
the buttons together. Whether the page takes actions at all, a session viewed with no picker or
cover over it, is one predicate, `isPageOpen` in `web/src/state/app.ts`, from which
`findBoundActions`, `isFiring` (the triggers) and `canOpenReports` all derive, so a new blocker
holds back the run actions, the triggers and the reports alike.

## The running pill

While the session viewed runs, the top bar shows a running pill (see
[The web app's shell](shell.md#the-top-bar-and-the-panel-header)) reading `2 agents`, or
`1 agent`, counting the agents its agents pane lists, its title and accessible name `Run in
progress · 2 agents`, and `Run in progress` alone while none runs (`wordRunPill` in
`web/src/view/sessions.ts`, from `findViewedRunning` in `web/src/state/app.ts`; decisions 51 and
80). The Triggers button shows a bolt, its label and a chevron, its accessible name and title
`Triggers`, the session's name giving way first beside both pills.

## The confirms

Resetting and releasing ask first, so a stray key doesn't end a conversation or land held work, in
a modal worded by `web/src/view/confirm.ts`:
`Reset the planner?`, saying the conversation ends and draft tasks stay, and the planner's role is
read again; `Release the merge hold?`, naming the sets that haven't passed and the findings not
fixed, as `stress hasn't passed.` Each shows as a dialog, its title and message at its head and
its buttons at its foot, `cancel` first and focused as it opens, and what `y` does, `reset` or
`release`, the primary button. `y` goes ahead; `n` and `esc` cancel, and so does `enter`, on the
focused `cancel`, so a stray `enter` sends nothing. The other confirms, deleting a batch, stopping
one now (`confirmDeleteBatch`, `confirmStopNow`), deleting a report (`confirmDeleteReport`) and
deleting a session (`confirmDeleteSession`, after the sessions list's own refusals, and sent from
the list's workspace and session), are the same one: the app's state holds a single `confirm`,
its title, message, yes-word and command, drawn as one `Modal`. It is a cover, so while it shows
only its keys are bound, above the pickers, the sessions list and the reports. `RunControl.answer`
closes it and routes its command by type to the feature that sends it: a batch's to `changeBatch`,
whose refusal shows in the batch view's note, a report delete to `deleteReport` in
`web/src/control/report-keys.ts`, a session delete's to `changeSession`, refused under the
sessions list, and the others sent with their refusal in the conversation. A
batch's confirm closes once its batch is gone from the batches, and a stop-now confirm is rebuilt
from each change of its batch, so its count of running work stays live. The merge
holds come from the session's `Snapshot` and each `SessionStateChanged` of it.

## Firing triggers

The web app fires triggers by hand (see
[Firing a trigger by hand](../triggers/commits.md#firing-a-trigger-by-hand)), each key sending
`FireTrigger` with its trigger's name, while it views a session with no picker, modal or editor
over it (`web/src/control/trigger-keys.ts`):

| Key | Fires | Does |
|---|---|---|
| `ctrl+g` | `super-review` | Ask for a [super review](../reviews/super-reviews.md) of the whole codebase now |
| `ctrl+d` | `knowledge-review` | Ask for a [knowledge review](../reviews/knowledge-reviews.md) of the docs bundle now |
| `ctrl+u` | `knowledge-sweep` | Ask for a [knowledge sweep](../reviews/knowledge-sweeps.md) of every concept and plan now |
| `ctrl+a` | `overview` | Ask for [the project overview](../tasks/project-overview.md) to be updated now, queuing an `overview-writer` task |

Each works while tasks run. A key is bound only while the Catalog lists its trigger (see
[Trigger tabs](../protocol/trigger-tabs.md)), so it does nothing while its trigger or its roles are
disabled, though the `?` sheet still lists it; the Triggers menu shows each by its trigger's label. The page takes these keys, so the browser doesn't find
(`ctrl+g`), bookmark (`ctrl+d`), view the source (`ctrl+u`) or select the whole page (`ctrl+a`).
While you're typing in the prompt, `ctrl+g` still fires, but `ctrl+d`, `ctrl+u` and `ctrl+a` are
left to the box, for their editing meaning.

The top bar's `Triggers` button opens a menu of every trigger the Catalog lists as `manual`, by its
label, in the Catalog's order: the four above, then each trigger the project sets `manual = true`
with a `label`, which the backend lists as `manual` (see
[Firing a trigger by hand](../triggers/commits.md#firing-a-trigger-by-hand)).
Each item shows its trigger's key as a badge and in its tooltip (`Super review (ctrl+g)`), and a
project's trigger, having none, shows just its label (`findTriggerKeyName`). Choosing one fires it
with `FireTrigger`, through `TriggerControl.fire`, and closes the menu. The button is disabled while a picker,
modal or the task editor covers the page, the menu closing with it, and left out while the
Catalog lists no manual trigger. Which keys bind, and which triggers the menu offers, is decided in
`web/src/state/triggers.ts` (`findTriggerKeys`, `listManualTriggers`, and `isFiring`, which
follows the same cover as the run actions); the button's and the menu's label is `TRIGGERS_LABEL`
in `web/src/view/triggers.ts`.

An accepted `FireTrigger` shows nothing of its own: what it queues or starts shows as its events
come.

## Refusals

A refusal of any of these commands, such as `RunTasks` while nothing is left to run,
`ResetConversation` while the role answers, or `FireTrigger` for the overview while the
`overview-writer` is disabled, shows in the conversation as an error line that's no
agent's; so does "Not connected" while the link is down.

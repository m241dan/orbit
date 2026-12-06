---
type: concept
title: Running, stopping and resetting from the web app
description: The web app's ctrl+r, ctrl+s, ctrl+x, alt+n and ctrl+f, and the toolbar above the sidebar, running the tasks, stopping the run or a role's turn, resetting a conversational role and releasing the merge hold, the y/n confirms before the last two, and where a refusal shows.
covers:
  - web/src/control/run-keys.ts
  - web/src/state/running.ts
  - web/src/view/confirm.ts
  - web/src/ui/Toolbar.tsx
---

# Running, stopping and resetting from the web app

The web app runs, stops and resets as the TUI does (see [Keys](../tui/keys.md)), by key or with
the toolbar at the top of the sidebar, while it views a session with no picker, modal or editor
over it (`web/src/control/run-keys.ts`).

| Key | Button | Does | Sends |
|---|---|---|---|
| `ctrl+r` | Run | Run the tasks that haven't completed (see [Task runs](../tasks/runs.md)); nothing while the run already works | `RunTasks` |
| `ctrl+s` | Stop run | Stop the task run, on any tab | `CancelTurn` for the `work` lane |
| `ctrl+x` | Stop turn | Stop the turn of the conversational role whose tab is shown, else the planner's, leaving the run going | `CancelTurn` for that role's lane |
| `alt+n` | Reset | After a confirm, reset that role (see [Resetting the planner](../planning/resetting.md)) | `ResetConversation` |
| `ctrl+f` | Release hold | Only while merges are held: after a confirm, release the hold (see [Merge holds](../verification/merge-holds.md)) | `ReleaseHold` |

`alt+n` stands for the TUI's `ctrl+n`, which browsers keep for a new window (see
[The web app's keys](keys.md)). The page takes each of these keys, so `ctrl+r` doesn't reload it
and `ctrl+s` doesn't save it. While you're typing in the prompt, `ctrl+r`, `ctrl+s`, `alt+n` and
`ctrl+f` still act, as they do in the TUI's prompt; `ctrl+x` is left to the box, where it cuts.
The footer lists the keys as the TUI's does, `ctrl+f Release merges` only while merges are held.

The toolbar's buttons send the same commands, each enabled while its key would act: Run not while
the run works, Release hold only while merges are held, and none while a picker, modal or the task
editor covers the page. Each button's tooltip names its key.

When each action applies is decided once, in `web/src/state/running.ts`: `findBoundActions` gives
the actions whose keys bind, and `findOfferedActions` those that act, which the toolbar enables
and pressing a key or a button needs. What covers the page is `findCover` in
`web/src/state/app.ts`, the same rule `listKeyLayers` follows, so a new modal stops the keys and
the buttons together.

## The confirms

Resetting and releasing ask first, so a stray key doesn't end a conversation or land held work, in
a modal worded as the TUI's (`web/src/view/confirm.ts`, ported from `orbit.tui.view.confirm`):
`Reset the planner?`, saying the conversation ends and draft tasks stay, and the planner's role is
read again; `Release the merge hold?`, naming the sets that haven't passed and the findings not
fixed, as `stress hasn't passed.` `y` goes ahead; `n` and `esc` cancel, and so does `enter`, on
the `cancel` button the modal focuses. While a confirm shows, only its keys are bound. The merge
holds come from the session's `Snapshot` and each `SessionStateChanged` of it.

## Refusals

A refusal of any of these commands, such as `RunTasks` while nothing is left to run or
`ResetConversation` while the role answers, shows in the conversation as an error line that's no
agent's, as the TUI shows it; so does "Not connected" while the link is down.

---
type: concept
title: The web app's keys
description: The keys the web app binds, matching the TUI's but where browsers force a difference, the storage halt's enter and esc, a held request's card's and the approval modal's a/h/d, the takeover modal's y/n/esc and the offer to make a session active's enter/esc, ctrl+k and the reports' keys, its pickers' (removing workspaces, renaming and deleting sessions, the explorer adding workspaces, the batch view and the dialog starting a batch, included), the settings pickers', the conversation's, its detail pane's, the task list's, the why modal's, the agents pane's, the task editor's and the prompt's included, alt+v switching to Flow and Flow's 1/2/3, j/k, enter and v, u for the usage breakdown by role, running, stopping and resetting, firing triggers, hiding the sidebar, moving between windows with h/j/k/l, the verification steps among them, the keys a window active leaves, the ? sheet listing every key by group, how a key pressed is named and bound, and the alt keys standing in for those browsers keep, and the parity test holding the table to the TUI's.
covers:
  - web/src/app/keys.ts
  - web/src/control/bindings.ts
  - web/src/control/key-layers.ts
  - web/src/control/moves.ts
  - web/src/control/tab-keys.ts
  - web/src/control/conversation-keys.ts
  - web/src/control/detail-keys.ts
  - web/src/control/task-keys.ts
  - web/src/control/agent-keys.ts
  - web/src/control/task-editor.ts
  - web/src/control/window-keys.ts
  - web/src/keys-parity.test.ts
  - web/src/control/run-keys.ts
  - web/src/control/trigger-keys.ts
  - web/src/control/spending-keys.ts
  - web/src/control/settings-keys.ts
  - web/src/control/approval-keys.ts
  - web/src/control/halt-keys.ts
  - web/src/control/takeover-keys.ts
  - web/src/control/report-keys.ts
  - web/src/control/batch.ts
  - web/src/control/batchStart.ts
  - web/src/view/windows.ts
  - web/src/control/app-keys.ts
  - web/src/control/nav-keys.ts
  - web/e2e/navRail.spec.ts
  - web/src/control/shortcut-keys.ts
  - web/src/control/flow-keys.ts
  - web/src/view/shortcuts.ts
  - web/src/ui/ShortcutSheet.tsx
  - web/src/ui/badges.test.ts
---

# The web app's keys

The web app takes the TUI's keys (see [Keys](../tui/keys.md)), but for three that browsers keep
for themselves: `ctrl+t` is `alt+t`, `ctrl+w` is `alt+w`, and `ctrl+n` is `alt+n`. Each works where
the TUI's does, and so while typing, and does what it does; see
[Differences from the TUI](#differences-from-the-tui) for the few the browser forces.
`web/src/keys-parity.test.ts` reads both pages and fails naming every key in the first column of
the TUI's table, or in its pickers' prose, that the table below lacks, the three `alt` keys
standing in for theirs.

## The keys

| Key | Where | Does |
|---|---|---|
| `alt+w` | anywhere, not while typing | Open the [workspace picker](pickers.md#the-workspace-picker) |
| `ctrl+p` | anywhere, not while typing | Open the [session picker](pickers.md#the-session-picker) of the workspace the app is on, once it views a session |
| `ctrl+b` | anywhere, not while typing | Hide the sidebar, so the conversation takes the full width; again, show it (see [Hiding the sidebar](task-list.md#hiding-the-sidebar)) |
| `alt+b` | anywhere no picker or modal is open, not while typing; nothing below 760px wide, where the nav is a drawer | Collapse the nav to its rail of icons; again, show it in full, the choice kept in the browser (see [The nav rail](shell.md#the-nav-rail)) |
| `ctrl+r` | viewing a session, no picker open, even while typing | Run the tasks that haven't completed (see [Running, stopping and resetting](running.md)) |
| `ctrl+s` | viewing a session, no picker open, even while typing | Stop the task run, on any tab |
| `ctrl+x` | viewing a session, no picker open, not while typing | Stop the turn of the conversational role whose tab is shown, else the planner's |
| `alt+n` | viewing a session, no picker open, even while typing | Reset that role, after you confirm |
| `ctrl+f` | viewing a session, merges held, no picker open, even while typing | Release the merge hold, after you confirm |
| `ctrl+g` | viewing a session, no picker open, even while typing; unbound, though the `?` sheet still lists it, while the `super-review` trigger or all its roles are disabled | Ask for a super review now (see [Firing triggers](running.md#firing-triggers)) |
| `ctrl+d` | viewing a session, no picker open, not while typing, where it's left to the prompt; unbound, though the `?` sheet still lists it, while the `knowledge-review` trigger or the `knowledge-reviewer` is disabled | Ask for a knowledge review now |
| `ctrl+u` | viewing a session, no picker open, not while typing, where it's left to the prompt; unbound, though the `?` sheet still lists it, while the `knowledge-sweep` trigger or the `knowledge-reviewer` is disabled | Ask for a knowledge sweep now |
| `ctrl+a` | viewing a session, no picker open, not while typing, where it's left to the prompt; unbound, though the `?` sheet still lists it, while the `overview` trigger or the `overview-writer` is disabled | Ask for the project overview to be updated now |
| `ctrl+o` | viewing a session, no picker open, even while typing | Pick the model of the conversational role whose tab is shown, or the planner's on any other tab (see [The web app's settings](settings.md)) |
| `ctrl+l` | viewing a session, no picker open, even while typing | Pick the workspace level new tasks start with, keeping their web access, kept with that role |
| `ctrl+y` | viewing a session, no picker open, not while typing | Pick that role's effort; while typing, it's left to the prompt |
| `ctrl+e` | viewing a session, no picker open, not while typing | Pick the planner's depth, on any tab; while typing, it's left to the prompt |
| `ctrl+k` | viewing a session, no picker open, not while typing | Open the workspace's [reports](reports.md), newest first |
| `?` | anywhere no modal is open, not while typing | Open the [shortcut sheet](#the-shortcut-sheet), listing every key by group |
| `esc` | shortcut sheet, even while typing in its filter box | Close it |
| `ctrl+c` | anywhere | Left to the browser, which copies the selection; closing the tab is how to quit (see [Differences from the TUI](#differences-from-the-tui)) |
| `j`, `down` / `k`, `up` | reports | Move the highlight down or up |
| `enter` | reports | Show the highlighted report |
| `x` | reports | Delete the highlighted report, after you confirm |
| `esc` | reports | Close them |
| `j` / `k` | a report shown | Scroll it |
| `y` | a report shown | Copy it to the clipboard |
| `esc` | a report shown | Go back to the list |
| `y` | reports' delete confirmation | Delete the report |
| `n`, `esc` | reports' delete confirmation | Cancel |
| `j`, `down` / `k`, `up` | a settings picker | Move the highlight down or up |
| `enter` | a settings picker | Pick the highlighted option |
| `esc` | a settings picker | Close it, picking nothing |
| `enter` | the [storage halt](storage-halt.md)'s modal | Try again, sending `ResumeStorage` |
| `j`, `down` / `k`, `up` | the storage halt's modal | Scroll the explanation |
| `esc` | the storage halt's modal | Close it, leaving the banner over the composer |
| `a` | a held request's card or the [approval modal](approvals.md); the card's not while typing | Allow the consultation or the agent's call it asks about |
| `h` | a held request's card or the approval modal, on a consultation; the card's not while typing | Allow it, and every other consultation its asker holds, for the rest of the hour |
| `d` | a held request's card or the approval modal; the card's not while typing | Deny it |
| `y` | a confirm | Go ahead |
| `n`, `esc` | a confirm | Cancel |
| `enter` | a confirm | Cancel: its `cancel` button is focused as it opens, so a stray `enter` sends nothing |
| `tab` / `shift+tab` | conversation, no picker open, no window active, not while typing | Show the next [tab](tabs.md), or the one before, wrapping round |
| `alt+t` | conversation, no picker open, not while typing | Show the planner's tab; again, each other conversational role's in turn, then back to the tab you were on |
| `t` | conversation, no picker open, no window active but the conversation, not while typing | Hide agents' dim messages, still thinking out loud, in every tab; again, show them |
| `u` | a conversational role's tab shown, viewing a session, no picker open, no window active, not while typing | Open the usage breakdown by role: each role's own spend and what it caused each consultant to spend (see [Usage](panels.md#usage)); on any other tab, nothing |
| `j` / `k` | usage breakdown | Scroll it |
| `esc` | usage breakdown | Close it |
| `enter` | conversation selected, no picker open | Activate it, marking the latest entry with the accent bar down its left side unless the tab holds a mark; again, collapse or expand the marked entry, or open the [detail pane](detail-pane.md) on a tool call or request (see [Moving through it](conversation.md#moving-through-it)) |
| `j`, `down` | conversation, active | Move the mark down |
| `k`, `up` | conversation, active | Move the mark up; on the first entry, or in a tab showing none, load earlier ones (on a conversational role's tab, that role's alone) (see [Paging back through history](conversation.md#paging-back-through-history)) |
| `esc` | conversation selected, no picker open | Close the detail pane if it's open; else leave, holding the marked entry, so the conversation stops following new output; with nothing active, let go of it, closing the detail pane, and follow the latest output again |
| `J` / `K` | conversation selected, detail pane open | Scroll the [detail pane](detail-pane.md) a line down or up |
| `y` | conversation or detail pane selected, detail pane open | Copy the whole of the pane's call to the clipboard |
| `tab` | conversation selected, detail pane open | Select and activate the detail pane, in place of showing the next tab |
| `j` | conversation selected but not active, detail pane open | Select the detail pane |
| `j` / `k` | detail pane, active | Scroll it a line down or up |
| `esc` | detail pane, active | Leave it, selected and still open |
| `enter` | detail pane selected | Activate it again |
| `k` | detail pane selected | Go back to the conversation |
| `esc` | detail pane selected, not active | Close it, selecting the conversation |
| `enter` | task list selected | Activate and hold the [task list](task-list.md), highlighting the running task |
| `j`, `down` / `k`, `up` | task list, active | Move the highlight down or up |
| `enter` | task list, active | Open the [task editor](task-editor.md) on the highlighted task, or a new task on `New task` |
| `a` | task list, active | Accept the highlighted task, if it's a draft |
| `x` | task list, active | Remove the highlighted task, without asking |
| `f` | task list, active | Show why the highlighted task failed, gave up or stopped, in a modal |
| `L` | task list, active | Narrow the list to each lane its tasks run in, in turn, then show them all again |
| `esc` | task list, active | Leave it, still held |
| `esc` | task list selected, held, not active | Let go, so it follows the running task again |
| `enter` | agents pane selected | Activate the [agents pane](agents-pane.md), highlighting the agent highlighted before, else the first |
| `j`, `down` / `k`, `up` | agents pane, active | Move the highlight down or up |
| `c` | agents pane, active | Cancel the highlighted agent's work, sending `CancelAgent` without asking |
| `esc` | agents pane, active | Leave it |
| `j`, `down` / `k`, `up` | why a task ended | Scroll the modal |
| `y` | why a task ended | Copy the task's reason and details to the clipboard, a toast saying so |
| `esc` | why a task ended | Close the modal |
| `tab` / `shift+tab` | task editor | Move to the next field, or the one before, wrapping round |
| arrows | task editor, on a picker | Pick the role, model, tool access or effort |
| `enter` | task editor, but in the prompt or on a button | Save the task |
| `ctrl+s` | task editor, even while typing | Save the task |
| `esc` | task editor, even while typing | Close it without saving |
| `i` | viewing a session, no picker open, not while typing | Select the [prompt](prompt.md) and start typing in it |
| `enter` | prompt selected, even while typing | Send the prompt to the role it talks to; while the session viewed is read-only, ask whether to make it the active session (see [Read-only views and orbits in the web app](read-only.md)) |
| `enter` | the offer to make the session viewed the active one | Make it the active session, if offered, sending `ActivateSession` |
| `esc` | the offer to make the session viewed the active one | Just look, sending nothing |
| `y` | the [takeover modal](read-only.md#taking-over-the-repository) | Take the repository over, sending `TakeOwnership(take=true)` |
| `n`, `esc` | the takeover modal | Stay read-only, sending `TakeOwnership(take=false)` |
| `shift+enter` | prompt selected, even while typing | Nothing: newlines can't be typed, only pasted |
| `esc` | prompt selected, even while typing | Stop typing |
| `h` `j` `k` `l` | viewing a session, no picker open, no window active, not while typing | Move between windows (see [Moving between windows](#moving-between-windows)) |
| `alt+v` | viewing a session, no modal or picker open, not while typing | Show [Flow](flow.md) in the conversation's place; again, the conversation |
| `1` / `2` / `3` | Flow selected, not while typing | Show Flow's Orbital, Metro or Trace tab |
| `j` / `k` | Flow selected, not while typing | Select the next or previous task of the tab shown, highlighting it in the task list, on its tab, or the tab's summary item, `landed` (see [Selection](flow.md#selection)) |
| `enter` | Flow selected, not while typing | Show the right panel, if `ctrl+b` hid it, held on the selected task's row; on the summary item, open the [Landed card](flow.md#orbital) instead |
| `v` | Flow selected, not while typing; unbound while the browser has no WebGL | Draw Flow in 3D, keeping the choice; again, in 2D (see [2D and 3D](flow.md#2d-and-3d)) |
| `j`, `down` | workspace or session picker | Move the highlight down |
| `k`, `up` | workspace or session picker | Move the highlight up |
| `enter` | workspace picker | Open the highlighted workspace's session picker; on a batch's row, open its [batch view](batches.md#the-batch-view); on `Start a batch from a file…`, open the dialog [starting a batch](batches.md#starting-a-batch-from-files); on `Add a path or URL…`, open the [explorer](pickers.md#adding-workspaces); on a clone's row, nothing |
| `x` | workspace picker | Stop serving the highlighted workspace, keeping its sessions or deleting them too, as you choose (see [Removing workspaces](pickers.md#removing-workspaces)); on any other row, a batch's included, nothing |
| `esc` | workspace picker | Close it, once the app is on a workspace |
| `enter` | workspace picker's remove question | Pick the focused choice, `Keep its sessions` at first |
| `esc` | workspace picker's remove question | Cancel, removing nothing |
| `j`, `down` / `k`, `up` | batch view | Move the highlight down or up |
| `enter` | batch view | Attach to the highlighted repository's batch session, or say it's not started yet |
| `s` | batch view | Stop the running batch, letting its running phases finish (see [Stopping, resuming and deleting](batches.md#stopping-resuming-and-deleting)) |
| `S` | batch view | Stop the running or stopped batch now, after you confirm |
| `r` | batch view | Resume the stopped or finished batch |
| `x` | batch view | Delete the batch, after you confirm |
| `esc` | batch view | Go back to the workspace picker |
| `y` / `n`, `esc` | batch view's question | Stop the batch now or delete it / answer no, sending nothing |
| `enter` | dialog starting a batch, even with its file chooser focused | Start the batch the files chosen give, once it checks out |
| `esc` | dialog starting a batch, even with its file chooser focused | Go back to the workspace picker |
| `j`, `down` / `k`, `up` | explorer | Move the highlight down or up |
| `enter` | explorer | List the highlighted directory, or open the session picker of a workspace served there |
| `l` | explorer | List the highlighted directory |
| `h` | explorer | List the directory above |
| `a` | explorer | Add the highlighted directory, or a symlink's target |
| `.` | explorer | Show hidden directories, or hide them |
| `/` | explorer | Type in the path or URL field |
| `esc` | explorer | Go back to the workspace picker |
| `enter` | explorer's field, while typing | Add the path or URL typed |
| `esc` | explorer's field, while typing | Go back to the listing |
| `tab` | explorer's field, while typing | Complete the path's last directory name (see [Adding workspaces](pickers.md#adding-workspaces)), focus staying in the field; `shift+tab` is left to the browser |
| `enter` | session picker | Pick the highlighted session, or name a new one on `New session` |
| `r` | session picker | Rename the highlighted session, in the name box (see [Renaming and deleting](pickers.md#renaming-and-deleting)) |
| `x` | session picker | Delete the highlighted session, after you confirm |
| `esc` | session picker | Close it, keeping the session viewed; at startup, go back to the workspace picker |
| `enter` | session picker's name box | Start the new session, or save the session's new name |
| `esc` | session picker's name box | Go back to the list |
| `y` | session picker's delete confirmation | Delete the session |
| `n`, `esc` | session picker's delete confirmation | Cancel |

A picker's row clicked, or focused with `tab`, takes the highlight, and while a row has focus,
focus follows the highlight as `j`/`k` or the arrows move it, so `enter` and `space` (the focused
button's own click) pick the same row.

The modals about the link take `enter` and `esc` themselves (see
[Connecting the web app](connection.md)), and while one shows, no other key is bound. While the [storage halt](storage-halt.md)'s modal shows, only its own keys
are bound, over the approval modal or any other. While the [approval modal](approvals.md) shows, only its own keys are bound, over a
confirm or any other modal, and `esc` doesn't answer it. While a held request's card shows
without the modal, its `a`, `h` (on a consultation) and `d` come first among the page's keys,
over the windows', lists' and conversation's that share them, wherever the focus is but not
while typing; every other key keeps working, so on a held call, which offers no `h`, `h` still
moves between windows. While the
[takeover modal](read-only.md#taking-over-the-repository) shows, only its own keys are bound, over
a confirm or any modal after it, and so while the offer to make the session viewed the active one
shows. While the modal saying why a task ended
shows, only its own keys are, and so while a confirm
shows (see [The confirms](running.md#the-confirms)), while the usage breakdown by role shows,
while a settings picker is open, while the reports are open, and while the
[shortcut sheet](#the-shortcut-sheet) shows.

While the task editor is open, only its keys are bound; `tab`, the arrows and `enter` work
through the browser's own focus and radio buttons, and the editor's own handler (see
[The web app's task editor](task-editor.md#keys)). A click on a task's row on the active list, or its `⋯`
menu, edits, accepts and removes it with the mouse (see [On the active list](task-list.md#on-the-active-list)).

## Moving between windows

The app has a selected window, whose keys work, its focus shown without a ring round it: the
right panel's cards, the task list, the verification steps and the agents pane, turn their head the
accent colour while selected or active, the task list and agents pane showing their highlighted row too once
active, as the mockups show it; the detail pane's inspector turns its head the accent colour; the
conversation and Flow mark their highlighted entry or item; the prompt keeps its ring. The windows
are the conversation,
which starts selected, its [detail pane](detail-pane.md) while it's open, the
[prompt](prompt.md), and the [task list](task-list.md) over the
[verification steps](panels.md#verification-steps) over the [agents pane](agents-pane.md) in the
sidebar. The detail pane is an inspector filling the right panel's column while it's open, but
the keys keep the TUI's order, where it sits between the conversation and the prompt. A click
selects a window.
`h`/`j`/`k`/`l` move between them as the TUI's do (`web/src/view/windows.ts`, ported from
`orbit.tui.view.windows`), the conversation's column on the left and the sidebar on the right:
`j` from the conversation selects the prompt, or the detail pane while it's open; from the pane
`k` goes back and `j` goes to the prompt; from the prompt `k` goes back to the conversation; `l`
from the conversation selects the task list, and `h` from the task list goes back to the
conversation; `l` from the prompt and `j` from the task list select the verification steps,
from which `h` selects the prompt, `k` the task list and `j` the agents pane, from which `k` goes
back and `h` selects the prompt. The verification steps, selected, bind no keys of their own, so
`enter` and `esc` there do nothing, as in the TUI. While `ctrl+b` hides the sidebar,
`h`/`j`/`k`/`l` skip the task list, the verification steps and the agents pane, and hiding it with
one of them selected selects the conversation. They skip them too while the detail pane is open,
since its inspector covers them, so `l` from the conversation, the pane or the prompt is an edge,
and the sidebar's keys, such as the task list's `enter`, `x` and `a`, can't act unseen; the pane
opens only from the conversation, so none of them is selected as it opens. The right panel's tab
shown leaves out the sidebar's windows it doesn't show, as the hidden sidebar's are: Reviews shows
no verification steps or agents pane, so `j` from the task list skips them to the prompt; Checks
shows no task list, so `l` from the conversation selects the verification steps. A move to a
window the tab doesn't show goes on to the next one down the sidebar, then the prompt, and is an
edge if that's where it started; switching to a tab that hides the window selected selects the
conversation (see [The web app's panels](panels.md)). While a window is active, the conversation, its
detail pane, the task list or the agents pane, its own keys take over, as the TUI's focused window
does: `h`/`j`/`k`/`l` don't move between windows, `tab`, `shift+tab` and `u` aren't bound, and nor
is `t` but in the active conversation, so `j` and `k` move the mark in the active conversation,
scroll the active pane and move the active list's and the active agents pane's highlight, and
`esc` leaves first (`findActiveWindow` in `web/src/state/app.ts`). A new Snapshot keeps the window selected, but for the detail pane, which
closes, selecting the conversation.

While [Flow](flow.md) shows, it's a window in the conversation's place: a move to the
conversation, its detail pane or the prompt reaches Flow, so `l` from Flow selects the task list
and `h` from the task list, the verification steps or the agents pane comes back to Flow, and
hiding the sidebar, or a tab hiding the window selected, selects Flow. With Flow selected, its own
`j`/`k` step its selection rather than move between windows; `h` and `l` still move. The
conversation's, the detail pane's, the prompt's and the tabs' keys aren't bound while Flow shows,
since none of them shows (`listViewingLayers` in `web/src/control/key-layers.ts`).

## Differences from the TUI

The look differs from the TUI's by decision 6 of [the web redesign plan](../plans/00064-feature-web-redesign.md),
while the commands, the refusals and the keys stay the TUI's, but for the few the browser
forces. Beyond the three `alt` keys standing in for `ctrl+t`, `ctrl+w` and `ctrl+n`:

- `ctrl+c` doesn't quit: in a browser it copies the selection, which the app leaves it to do, and
  a page can't close its own tab, so closing the tab is how to leave the app.
- `alt+b` is the web app's own: it collapses the nav on the left, which the TUI hasn't, to a rail
  of icons, and shows it in full again (see [The nav rail](shell.md#the-nav-rail)).

## The shortcut sheet

`?` opens a dialog, Keyboard shortcuts, listing every key of the table above by group, in three
columns, each key as a badge: Moving, Running, Settings and lists, Conversation, Flow, Detail
pane, Task list, Agents, Pickers, Batches, Reports and Dialogs (`listShortcutGroups` in
`web/src/view/shortcuts.ts`, drawn by `web/src/ui/ShortcutSheet.tsx`). Each group stays whole in
one column, the columns taking runs of groups in order, balanced by entry count
(`splitShortcutColumns`), and filled from the left, so no column before a filled one is empty.
The sheet fits the viewport: its head, the title, filter box and Close,
stays put while its body scrolls. A test holds it to the
table, failing on any key the table lists that the sheet lacks. Its filter box, focused as it
opens, narrows the list to the keys whose name or description holds what's typed, whatever its
case (`filterShortcutGroups`), and says so when none does. Its text is app state: the
`shortcuts` field of `web/src/state/app.ts` is closed, or open with its filter, which
`ShortcutsControl.filter` sets through `shortcutsFiltered`, and each opening starts empty. It opens wherever no modal is open,
over a picker too, but not while typing, so `?` typed in the prompt is just typed; while it shows,
only its own key is bound: `esc`, or its Close button, closes it, and the rest of what you type
goes to the filter box (`web/src/control/shortcut-keys.ts`). The composer's note says
`Press ? for shortcuts`, its `?` a badge that, unlike the badges of buttons and menu items whose
titles carry their keys, assistive technology reads (`Kbd`'s `reading="read"`), so every screen
reader reads the whole sentence.

## How keys are bound

Each key pressed is named as the TUI names it: `j`, `J`, `enter`, `esc`, `tab`, `shift+tab`,
`up`, `ctrl+p`, `alt+w`. A key held with `ctrl`, `alt` or `meta` is named by where it is on the
keyboard, not what it types, so `alt+w` is `alt+w` on a Mac too, where it types `∑`. The focused
window's bindings come first, then the app's; a key pressed while typing in an input, a text area
or editable text runs only a binding that says it works there (`worksWhileTyping` in
`web/src/control/bindings.ts`, beside `findBinding`). A key a binding takes isn't left to
the browser. A key an input method is composing with, such as the `enter` that confirms a
Japanese, Chinese or Korean conversion, runs no binding and is left to the input method.

Which keys are live, and in what order, is `listKeyLayers` in `web/src/control/key-layers.ts`: none
off the live page or while a modal asks about the link; while the storage halt's modal shows, only
its keys; while the approval modal shows, only its keys; while the offer of the repository
shows, only its keys; while a confirm shows, only its keys; while the offer to make the viewed
session the active one shows, only its keys; while the modal saying why a task ended shows, only
its keys; while the task editor is open, only its keys; while the usage breakdown shows, only its
keys; while a settings picker is open, only its keys; while the reports are open, only theirs;
while the shortcut sheet shows, only its `esc` (each a cover, in `findCover`'s order); with
nothing covering the page and the session picker open, only its keys, then the app's; with the
workspace picker open, only its keys (the explorer's while it's open over the picker, or the batch view's while that page fills the centre column and the picker hides, the picker's controller handing them to it), then the app's;
otherwise, while a request is held, its card's keys first, then, viewing a session and showing
the conversation, the detail pane's, the conversation's, the task list's, the agents pane's and the prompt's, or, while
[Flow](flow.md) shows, Flow's, the task list's and the agents pane's, then, on a workspace showing the conversation (not Flow), the tabs' (while a window is active, only `alt+t`,
and `t` in the active conversation), then, viewing a session with no window active, `u` and moving
between windows, then running and stopping and firing triggers, then, viewing a session, the
settings pickers' and `ctrl+k`, then `alt+b`, collapsing the nav to its rail
(`web/src/control/nav-keys.ts`), then the app's. Only
`listKeyLayers` decides that a picker, the place or a window active shuts a layer out; each controller checks only
its own condition, such as its window being selected. The pickers, lists and panes moving with
`j`/`k` take their moves from `bindMoves` in `web/src/control/moves.ts`, with `down`/`up` beside
them, but for the active detail pane, the usage breakdown and a report shown, which take only `j`/`k`. What covers the page, and which cover wins, is
`findCover` in `web/src/state/app.ts`, which the run actions and the triggers also follow. Naming a key (`nameKey`), whether
focus takes typing (`isTyping`) and the binding a key runs (`findBinding`) are pure rules in
`web/src/control/bindings.ts`; `pressKey` in `web/src/app/keys.ts` is only the edge running them
on the page's `keydown`.

The buttons and badges naming a key read it from the controller that binds it, so rebinding a key
renames them too: `findActionKey` in `web/src/control/run-keys.ts` for the run actions, and
exported constants for the others, such as `SWITCH_WORKSPACE_KEY`, `SEARCH_SESSIONS_KEY` and
`TOGGLE_SIDEBAR_KEY` in `web/src/control/app-keys.ts`, `TOGGLE_NAV_KEY` in
`web/src/control/nav-keys.ts`, `COPY_DETAIL_KEY` and `CLOSE_DETAIL_KEY` in
`web/src/control/detail-keys.ts`, `CANCEL_AGENT_KEY`, `ACCEPT_TASK_KEY`, `OPEN_SPENDING_KEY`,
`BATCH_ACT_KEYS` and `BATCH_BACK_KEY`, the reports' `OPEN_REPORTS_KEY`, `DELETE_REPORT_KEY`, `COPY_REPORT_KEY` and
`BACK_TO_REPORTS_KEY`, `CYCLE_CONVERSATIONS_KEY` and the prompt's `SEND_KEY`, each controller's
tests pinning its constants among its bindings. A button's title ends with its key through
`wordKeyedTitle` in `web/src/view/keys.ts`, but for the nav's Reports button, whose title is its key alone
(`OPEN_REPORTS_KEY`) and whose accessible name is `Reports`, and a badge draws it with `Kbd`, in `web/src/ui/Kbd.tsx`;
`web/src/ui/badges.test.ts` fails on a raw `<kbd>` in any other component under `web/src/ui/`.

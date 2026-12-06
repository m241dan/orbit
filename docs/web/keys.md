---
type: concept
title: The web app's keys
description: The keys the web app binds so far, its pickers', the conversation's and its detail pane's included, how a key pressed is named and bound, and the alt keys standing in for those browsers keep.
covers:
  - web/src/app/keys.ts
  - web/src/control/tab-keys.ts
  - web/src/control/conversation-keys.ts
  - web/src/control/detail-keys.ts
---

# The web app's keys

The web app takes the TUI's keys (see [Keys](../tui/keys.md)), but for three that browsers keep
for themselves: `ctrl+t` is `alt+t`, `ctrl+w` is `alt+w`, and `ctrl+n` is `alt+n`.

## So far

| Key | Where | Does |
|---|---|---|
| `alt+w` | anywhere, not while typing | Open the [workspace picker](pickers.md#the-workspace-picker) |
| `ctrl+p` | anywhere, not while typing | Open the [session picker](pickers.md#the-session-picker) of the workspace the app is on, once it views a session |
| `tab` / `shift+tab` | conversation, no picker open, not while typing | Show the next [tab](tabs.md), or the one before, wrapping round |
| `alt+t` | conversation, no picker open, not while typing | Show the planner's tab; again, each other conversational role's in turn, then back to the tab you were on |
| `t` | conversation, no picker open, not while typing | Hide agents' dim messages, still thinking out loud, in every tab; again, show them |
| `enter` | conversation selected, no picker open | Activate it, marking the latest entry `▌` unless the tab holds a mark; again, collapse or expand the marked entry, or open the [detail pane](detail-pane.md) on a tool call or request (see [Moving through it](conversation.md#moving-through-it)) |
| `j`, `down` | conversation, active | Move the mark down |
| `k`, `up` | conversation, active | Move the mark up; on the first entry, load earlier ones (see [Paging back through history](conversation.md#paging-back-through-history)) |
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
| `j`, `down` | workspace or session picker | Move the highlight down |
| `k`, `up` | workspace or session picker | Move the highlight up |
| `enter` | workspace picker | Open the highlighted workspace's session picker |
| `esc` | workspace picker | Close it, once the app is on a workspace |
| `enter` | session picker | Pick the highlighted session, or name a new one on `New session` |
| `esc` | session picker | Close it, keeping the session viewed; at startup, go back to the workspace picker |
| `enter` | session picker's name box | Start the new session |
| `esc` | session picker's name box | Go back to the list |

A picker's row clicked, or focused with `tab`, takes the highlight, and while a row has focus,
focus follows the highlight as `j`/`k` or the arrows move it, so `enter` and `space` (the focused
button's own click) pick the same row.

`r` and `x`, which rename and delete a session in the TUI's session picker, do nothing yet.

The modals about the link take `enter` and `esc` themselves (see
[Connecting the web app](connection.md)), and while one shows, no other key is bound.

## How keys are bound

Each key pressed is named as the TUI names it: `j`, `J`, `enter`, `esc`, `tab`, `shift+tab`,
`up`, `ctrl+p`, `alt+w`. A key held with `ctrl`, `alt` or `meta` is named by where it is on the
keyboard, not what it types, so `alt+w` is `alt+w` on a Mac too, where it types `∑`. The focused
window's bindings come first, then the app's; a key pressed while typing in an input, a text area
or editable text runs only a binding that says it works there. A key a binding takes isn't left to
the browser.

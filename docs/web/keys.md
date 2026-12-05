---
type: concept
title: The web app's keys
description: The keys the web app binds so far, how a key pressed is named and bound, and the alt keys standing in for those browsers keep.
covers:
  - web/src/app/keys.ts
---

# The web app's keys

The web app takes the TUI's keys (see [Keys](../tui/keys.md)), but for three that browsers keep
for themselves: `ctrl+t` is `alt+t`, `ctrl+w` is `alt+w`, and `ctrl+n` is `alt+n`.

## So far

| Key | Where | Does |
|---|---|---|
| `alt+w` | anywhere, not while typing | Open the [workspace picker](pickers.md) |
| `j`, `down` | workspace picker | Move the highlight down |
| `k`, `up` | workspace picker | Move the highlight up |
| `enter` | workspace picker | Pick the highlighted workspace |
| `esc` | workspace picker | Close it, once the app is on a workspace |

The modals about the link take `enter` and `esc` themselves (see
[Connecting the web app](connection.md)), and while one shows, no other key is bound.

## How keys are bound

Each key pressed is named as the TUI names it: `j`, `J`, `enter`, `esc`, `tab`, `shift+tab`,
`up`, `ctrl+p`, `alt+w`. A key held with `ctrl`, `alt` or `meta` is named by where it is on the
keyboard, not what it types, so `alt+w` is `alt+w` on a Mac too, where it types `∑`. The focused
window's bindings come first, then the app's; a key pressed while typing in an input, a text area
or editable text runs only a binding that says it works there. A key a binding takes isn't left to
the browser.

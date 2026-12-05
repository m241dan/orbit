---
type: concept
title: The web app's workspace picker
description: The web app's workspace picker, what it lists and leaves out for now, picking a workspace to attach to its active session, and where the app is.
covers:
  - web/src/ui/WorkspacePicker.tsx
  - web/src/ui/Conversation.tsx
  - web/src/state/place.ts
  - web/src/view/workspaces.ts
---

# The web app's workspace picker

Once the control plane's `Welcome` and `Catalog` arrive, the web app opens the workspace picker,
a modal over the page, while the app is on no workspace; `alt+w` opens it again later (the TUI's
`ctrl+w`, which browsers keep; see [The web app's keys](keys.md)), though not while typing in an
input.

## What it lists

The workspaces served, as the TUI's [workspace picker](../workspaces/workspace-picker.md) lists
them, one row each: its label, its path, its active session's name and whether that one is
`running` or `idle`, the agents running in it by role (`2 coders · 1 reviewer`), where its active
session waits in line for a coder (`waiting: 2nd`, `waiting: next`), and `read-only` while
another orbit owns its repository, such as `orbit · /src/orbit · today, running · 2 coders ·
waiting: 2nd`. The first row is highlighted. The picker sends `Watch(["control_plane"])` while
it's open, so `AgentsChanged` keeps the agents current, and `Watch([])` once it closes; each
`Catalog` and `SessionStateChanged` keeps the rows current, the highlight staying within them.

## Picking

`j`/`k` or the arrow keys move the highlight, and `enter` or a click on a row picks it; every row
is a button. Until the session picker comes, picking a workspace attaches to its active session:
the app sends `Attach(workspace, active session)`, and the `Snapshot` answering it puts the app
on that workspace and session, closes the picker, and replaces the list of workspaces with the
conversation window's frame, titled `Conversation — <session name>`, the name cut to 30
characters (empty below it for now). A refused `Attach`, or one sent while the link is down
(`Not connected`), shows why under the list and keeps the picker open; so does a workspace with
no active session, and any other refusal nothing else shows.

`esc` closes the picker once the app is on a workspace, and does nothing before. When a `Catalog`
no longer lists the workspace the app is on, the app is on none again and the picker opens, where
`esc` does nothing until a workspace is picked.

## Left out for now

`Add <path>` is never offered, as the web app runs in no repository. The clone rows, the batch
rows, `Start a batch from a file…`, `Add a path or URL…` and `x` to remove a workspace come in a
later phase.

## Differences from the TUI

`alt+w` opens the picker, where the TUI uses `ctrl+w`. `enter` attaches to the workspace's active
session rather than opening its session picker, until that lands. Where the TUI quits on `esc`
before a workspace is picked, the web app does nothing, so its hint leaves `esc` out:
`j/k move · enter open`, then `j/k move · enter open · esc close`.

## The code

The row wording, the conversation window's title and the waits are pure functions in
`web/src/view/workspaces.ts`, ported from `orbit.tui.view.workspaces`. Where the app is, the
workspace it's on, the session it views and the `Attach` it awaits, is a `Place` in
`web/src/state/place.ts`, ported from `orbit.tui.view.place`'s rules for a connected frontend:
pure functions of the `Catalog` and each `Snapshot`. The picker's state, open with its highlight
and note or closed, is part of the app's reducer in `web/src/state/app.ts`, and
`web/src/ui/WorkspacePicker.tsx` lays it out. Commands go through the `CommandDesk`
(`web/src/control/desk.ts`), as in `orbit.tui.view.commands`: it stamps each with a fresh
`command_id` and the envelope's `workspace` and `session` (none for a control-plane command such
as `Watch`, those it names for an `Attach`, else the place's), and matches `CommandAccepted` and
`CommandRefused` to what awaits them by id, a newer `Attach` superseding the older's follow-up.
What awaits each outcome is kept by `web/src/view/outcomes.ts`, ported from
`orbit.tui.view.outcomes`.

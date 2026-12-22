---
type: concept
title: Picking and switching sessions
description: What the catalog says of each saved session, and the backend's rules for viewing one, starting one, switching the active session, renaming and deleting.
covers:
  - src/orbit/agent/application/switcher.py
  - src/orbit/agent/domain/activity.py
---

# Picking and switching sessions

A frontend picks the session it views among its workspace's saved sessions, which the catalog
lists, or starts a new one; the web app does so in its session picker (see
[The web app's pickers](../web/pickers.md#the-session-picker)). This is what the backend lists
and allows.

## What the catalog lists

A workspace's entry in the catalog lists its saved sessions, each a `SessionSummary`: its name,
when it was last active, `active` on the workspace's active session, the one that runs its work,
its `state`, running while it runs work (a task run, a task in a lane of its own, a review or a
planner turn), its `activity`, such as its task run waiting for a coder with its place in line
(see [Taking turns](../tasks/taking-turns.md)), when and why its run waits to start again (see
[Pauses](../tasks/pauses.md)), how many connections view it (`viewers`), how many of its tasks
stand at each status, and what they cost. The catalog is sent again as these change, so a list
follows the sessions live, as it follows sessions another frontend starts, renames or deletes.

A session open in another orbit is listed as `locked`, and can't be opened (see
[Session locks](locks.md)). A saved session that can't be read is listed as `unreadable`, with
the reason, and can't be opened either.

## Picking

`Attach` views a session, and `NewSession` starts one, named as asked or, with no name, for the
date and time it started (see [Attaching](../protocol/attaching.md) and
[Activation](../protocol/activation.md)). Until the first session is picked on an orbit
running its backend in-process, any draft orbit added before the pick carries over into the
session picked, and the session it was added to is then deleted.

## Switching

Viewing a session never changes what runs. Picking another session switches what runs only when
the workspace's active session is idle and no other frontend views it: the session picked becomes
the active one, with `ActivateSession`. Otherwise, while the active session runs work or another
frontend views it, the session picked is viewed read-only, and what runs stays as it was (see
[Read-only views](read-only-views.md)).

Switching is refused while tasks run, a task runs in a lane of its own, a review runs or a
conversational role answers, so nothing is running when the session's contents are replaced; the
refusal says what runs, naming the roles answering (`Can't switch: the architect is answering.
Press ctrl+x to stop it.`). Any other frontend that was viewing the session left keeps it,
read-only. Opening a session never starts work (see [Opening a session](opening.md)).

## Renaming and deleting

`RenameSession` renames a session, the open one included; names needn't be unique.
`DeleteSession` deletes one: it leaves the store, with any stale lock, while Claude's own
conversation files stay.

The open session can't be deleted (`Can't delete the open session.`), nor can a session another
frontend views, and a session open in another orbit can be neither renamed nor deleted; an
unreadable one can be deleted but not renamed. The catalog is sent again after either.

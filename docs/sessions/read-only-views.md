---
type: concept
title: Read-only views
description: Viewing a session that isn't the active one, what the view says about the active session, and making it the active one.
covers:
  - src/orbit/agent/application/views.py
  - src/orbit/agent/application/session_state.py
  - src/orbit/agent/domain/activity.py
---

# Read-only views

Looking at a session never changes what runs. Each workspace has one active session, the one that
runs its work; a frontend attaches to a session to view it, and any frontend can view any of the
workspace's sessions. Viewers arriving or leaving never change a session's running state, and
creating or attaching to a session never starts work. Switching what the workspace runs is an
explicit act, allowed only while the active session is idle (see
[Picking and switching sessions](session-picker.md#switching)). A session is idle while no task run, task in a lane of
its own, review or conversational role's turn is in progress; a named set's run doesn't count as
running, as it runs on the base commit rather than in a session, so it never keeps you from
switching.

## What a view shows and allows

A read-only view shows the session as it was last saved, with its conversation's last events. You
can browse it, rename or delete it and page back through its history, but anything
that would change it or run work, such as a prompt, `ctrl+r` or editing a task, is refused with an
error naming the active session and how to switch. In the protocol, a connection viewing a session
that isn't the active one may attach, activate a session, start one, page through history, rename
and delete sessions, resume storage, read and delete the workspace's reports, and show one of
the viewed session's hidden scenarios or findings; anything else
is refused as `not_active` (see [Read-only views](../protocol/read-only-views.md)).

A refused prompt leaves the conversation, and its text stays in the prompt box, which clears only
once a prompt is accepted (and only if you haven't edited it since); the same goes for a prompt
sent while disconnected.

## The line above the prompt

While you view one, a line above the prompt says what the active session is doing, in the web app
a banner over the composer (see [The web app's panels](../web/panels.md#pauses-and-waits)):

- `viewing <name>; <active> is running <what> (enter to switch when it's idle)` while it runs
  work, where `<what>` names it (`a task`, `the review of a task`, `the planner`, joined when
  several; tasks go unnumbered, since the task list shows the session viewed, not the active
  one's);
- `viewing <name>; <active> is waiting for a coder: 2nd in line (enter to switch when it's idle)`
  while its task run waits for a coder, after what else runs (`is running the planner and waiting
  for a coder: next in line`);
- `viewing <name>; <active> is idle (enter to switch)` otherwise.

This is not the prompt title's `read-only` mark, which means another orbit owns the repository
(see [Owning the repository](../workspaces/owning-the-repository.md)): each has its own fix, and
both can show at once.

## Making it the active session

Picking a session that opens read-only asks, in a modal, whether to "Make this the active session"
or "Just look"; `enter` on the prompt, while it's selected, asks the same. Making it the active one
switches as picking does, and is refused, with an error, if work started meanwhile; "Just look" or
`esc` keeps the view.

While the active session runs work, the modal says `<name> is running <what>; you can switch once
it's idle.` (or `<name> is waiting for a coder: …` as the line above the prompt says it) and offers
only "Just look". If you picked the session and were held back so, the modal comes back once when
the active session turns idle, saying `<name> is idle now.`, with "Make this the active session"
highlighted and "Just look"; a frontend that only views the session without having picked it just
sees the line above the prompt change. If the session you view becomes the active one meanwhile,
say from another frontend, the modal closes.

The [attach and session lifecycle plan](../plans/00010-feature-attach-and-lifecycle.md) records
why views are read-only and switching is explicit, and the
[startup check in session views plan](../plans/00013-bugfix-startup-check-in-session-views.md) why
the startup check, since gone, didn't block switching and how the view names what the active session runs.

---
type: concept
title: The session picker
description: Picking, starting, switching, renaming and deleting sessions from the picker every chat starts with.
covers:
  - src/orbit/tui/sessions.py
  - src/orbit/tui/view/sessions.py
  - src/orbit/tui/view/session_picker.py
  - src/orbit/tui/view/typing_list.py
  - src/orbit/tui/view/opening.py
  - src/orbit/agent/application/switcher.py
  - src/orbit/agent/domain/activity.py
---

# The session picker

Every chat, in process or connected to an `orbit serve` (see
[Running orbit serve](../serving/orbit-serve.md)), starts with the session
picker, connected once you've picked the workspace (see
[The workspace picker](../workspaces/workspace-picker.md)).

The chat waits for the first catalog of the workspaces before it opens anything. Connected, that
opens the workspace picker; picking a workspace there opens its session picker, but with `--new`
or `--name` the chat attaches to that workspace's active session and then starts the new session.
A chat running its own control plane attaches to its repository's active session, then opens the
session picker, or with `--new` or `--name` starts the new session instead.

## What it lists

Connected, `Resume <name>` comes first and is highlighted: the session the control plane has
active, which runs its work, and `enter` on it views it. A chat running its own control plane has
no session to resume, so it has no `Resume`. The other saved sessions follow, the most recently
active first, then `New session`; with none saved, the picker offers only `New session`.

Each row shows the session's name, when it was last active (local time), `active` on the
workspace's active session, `running` while it runs work (a task run, a task in a lane of its own,
a review or a planner turn), or `waiting for a coder: 2nd in line` while its task run waits for a
coder (see [Taking turns](../tasks/taking-turns.md);
`next in line` when it's next), `run paused: usage limit on claude; starts again at 18:01` while
its run waits to start again (see [Pauses](../tasks/pauses.md)),
`viewed by N` when N other frontends view it, how many of its tasks stand at each status, by the
task list's icons (`3 ✅ 2 ⏳ 1 📝`), and what they cost (`1.2M tok · $0.84`, with credits as in
the task list); `●` marks the session this chat views. The marks follow the sessions live while
the picker is open, as do sessions another frontend starts, renames or deletes.

A session open in another orbit shows `open in another orbit`, dimmed, and can't be opened (see
[Session locks](locks.md)). A saved session that can't be read shows `unreadable:` and the reason,
and can't be opened either.

## Picking

`j`/`k` (or the arrow keys) move and `enter` picks the highlighted session. On `New session`,
`enter` asks for a name: `enter` starts the session, named for the date and time if you leave the
name empty, and `esc` goes back to the list. `esc` on the list quits orbit. The keys the list or the name box
answer to show under the picker, the box's while it's shown. Any draft orbit added
before you picked, such as a fix for a step that failed the startup check, carries over into the
session you pick, and the session it was added to is then deleted. The startup check doesn't keep
you from switching: it runs on the base commit rather than in a session, and if it fails after you
picked, its fix draft goes to the session active then. `--new` skips the picker and starts a new
session, and `--name NAME` starts one named `NAME`.

## Switching

`ctrl+p` opens the same picker later, the session this chat views first; there `esc` closes it and
keeps that session, as does picking it. Picking another session switches what runs only when the
active session is idle and no other frontend views it: the session you pick becomes the active
one, and its conversation shows in place of the one you left. Otherwise, while the active session
runs work or another frontend views it, picking a session shows it read-only, and what runs stays
as it was (see [Read-only views](read-only-views.md)).

Switching is refused while tasks run, a task runs in a lane of its own, a review runs or a
conversational role answers, so nothing is running when the session's contents are replaced; the
refusal says what runs, naming the roles answering (`Can't switch: the architect is answering.
Press ctrl+x to stop it.`). The picker opens again, saying what to stop under the list, and
nothing goes to the conversation; so does any other pick that's refused or can't be sent. Any
other frontend that was viewing the session you left keeps it, read-only. Opening a session never
starts work (see [Opening a session](opening.md)).

## Renaming and deleting

In the list, `r` renames the highlighted session, the open one included: it asks for the new name,
starting from the old one; `enter` saves it (an empty name keeps the old one) and `esc` goes back.
Names needn't be unique. `x` deletes the highlighted session after a `y`/`n` confirm (`esc` is
no): it leaves the store, with any stale lock, while Claude's own conversation files stay.

The open session can't be deleted, nor can a session another frontend views, and a session open in
another orbit can be neither renamed nor deleted; an unreadable one can be deleted but not
renamed. A refusal says why under the list, or in the name box's hint while it's shown, until the
next rename or delete; nothing goes to the conversation. The list refreshes after either. On
`New session`, `r` and `x` do nothing.

## The session's name in the conversation's title

The Conversation window's title ends with the open session's name, cut to 30 characters
(`Conversation — auth rework`). It follows a rename of the open session and a switch to another.

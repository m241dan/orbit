---
type: concept
title: Read-only views and orbits in the web app
description: The web app's offer to make a session viewed read-only the active one, from enter on the prompt or a pick that only views, offered again once the active session that held a pick back is idle, sending ActivateSession; and the takeover modal asking whether to take a freed repository, sending TakeOwnership, with its y/n/esc keys and buttons.
covers:
  - web/src/state/takeover.ts
  - web/src/control/takeover-keys.ts
  - web/e2e/read-only.spec.ts
---

# Read-only views and orbits in the web app

The web app shows the two kinds of read-only as the TUI does, each with its own fix: a session
viewed that isn't the workspace's active one (see [Read-only views](../sessions/read-only-views.md)),
and a workspace whose repository another orbit owns (see
[Owning the repository](../workspaces/owning-the-repository.md)). Both can show at once.

## Making the session viewed the active one

While the session viewed isn't the workspace's active one, the conversation's title says
`· read-only` and a banner over the composer says what the active session is doing (see
[The banners](prompt.md#the-banners)); the prompt's placeholder still names the role it talks to,
as the TUI's does. `enter` on the prompt, while it's selected, or the banner's Make active button,
sends nothing the prompt holds; it asks, in a modal titled `Not the active
session`, with the TUI's wording (`offerActivation` in `web/src/view/sessions.ts`, ported from
`orbit.tui.view.sessions`):

- while the active session is idle, `<viewed> is a read-only view; <active> is the active
  session, which runs work.`, offering `Make this the active session` and `Just look`;
- while it runs work, `<active> is <running what>; you can switch once it's idle.`, offering only
  `Just look`.

A pick in the [session picker](pickers.md#picking-a-session) that only views a session asks the same, once
its `Attach` is accepted. A pick held back so, while the active session runs, is offered again
once that session turns idle, as the TUI's is: the modal says `<active> is idle now.` and offers
`Make this the active session` and `Just look`, whether or not the first offer was closed. The
next `SessionStateChanged` or `Catalog` listing the active session idle, and not the session
picked, makes the offer, once; a `Snapshot` of another session, or of the one picked live, drops
it (`offerPicked` and `followHeldBack` in `web/src/state/app.ts`, `offerIdleNow` and
`findTurnedIdle` in `web/src/view/sessions.ts`, ported from `orbit.tui.view.place.Place`'s
`follow_state`). `Make this the active session`, a click or `enter`, sends
`ActivateSession(session)` (see [Activation](../protocol/activation.md)); a refusal, such as
`Can't switch: tasks are running. Press ctrl+s to stop them.`, shows in the conversation, as the
TUI shows it. `Just look`, or `esc`, closes the modal and sends nothing. The modal closes once a
`Snapshot` shows the session live, from here or another frontend, and the `Catalog` and the
Snapshot's `active` make it the active one, so `enter` sends the prompt again.

No session active (none the `Catalog` lists as active) offers nothing, as in the TUI.

## Taking over the repository

While another orbit owns the workspace's repository, the `Catalog` and the Snapshot's `read_only`
say so, and the prompt's title says `read-only`: `Prompt · planner · read-only` (see
[The web app's prompt](prompt.md)). When `OwnershipOffered` arrives for the workspace the app is
on, or a Snapshot has `ownership_offered` true, as on joining while an offer is open, a modal asks
whether to take the repository, with the TUI's wording (`TAKE_OVER_NOTICE` in
`web/src/view/confirm.ts`): `The repository is free`, `The orbit that owned this repository has
gone. Take over to run the work queued here and what you run from now on; stay read-only to leave
it for another orbit.`

The modal shows as a dialog, its title and message at its head and its buttons at its foot, `take
over` the primary one.

- `y`, or the `take over` button, sends `TakeOwnership(take=true)`.
- `n`, `esc`, or the `stay read-only` button, focused first so a stray `enter` keeps it so, sends
  `TakeOwnership(take=false)`.

The modal closes once answered (`web/src/state/takeover.ts`, following
`orbit.tui.view.takeover.TakeoverOffer`), and opens again if the answer is refused while the offer
is still open. `OwnershipTaken` clears `read-only` and settles the offer, and `OwnershipDeclined`
settles it, leaving the workspace read-only; either closes the modal, whichever frontend answered.
Its keys come after the storage halt's and the approval modal's, and before a confirm's (see
[The web app's keys](keys.md)).

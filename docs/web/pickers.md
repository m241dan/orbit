---
type: concept
title: The web app's pickers
description: The web app's workspace and session pickers, quick switchers over the nav's lists whose rows do what theirs do, what they list and leave out for now, picking a workspace and then a session to resume, view, switch to or start, adding workspaces from the explorer by path or URL and the clones' rows, removing workspaces, renaming and deleting sessions, and where the app is.
covers:
  - web/src/ui/WorkspacePicker.tsx
  - web/src/ui/Modal.tsx
  - web/src/ui/Explorer.tsx
  - web/src/control/explorer.ts
  - web/src/state/explorer.ts
  - web/src/view/explorer.ts
  - web/src/ui/SessionPicker.tsx
  - web/src/ui/rowFocus.ts
  - web/src/ui/Conversation.tsx
  - web/src/state/place.ts
  - web/src/control/picker.ts
  - web/src/control/app-keys.ts
  - web/src/control/sessions.ts
  - web/src/view/workspaces.ts
  - web/src/view/nav.ts
  - web/src/view/sessions.ts
  - web/src/view/usage.ts
  - web/src/control/desk.ts
  - web/src/view/outcomes.ts
  - web/src/view/keptHighlight.ts
---

# The web app's pickers

Once the control plane's `Welcome` and `Catalog` arrive, the web app opens the workspace picker
while the app is on no workspace; `alt+w` opens it again later (the TUI's
`ctrl+w`, which browsers keep; see [The web app's keys](keys.md)), though not while typing in an
input. Picking a workspace opens its session picker, and picking a session there puts the app on
it.

## The quick switchers' look

Both pickers are quick switchers: a compact `.dialog` near the top of the page (`.overlay
switching`, `.dialog switcher`), titled `Workspaces` or `Sessions`, listing their rows with the
nav's row look (`.nav-item`), the highlighted row tinted. A workspace's row leads with its avatar,
its initials and hue as the nav's (`findInitials`, `findHue` in `web/src/view/nav.ts`), the
initials drawn from a `data-initial` attribute so they aren't the row's words, and ends with a
running dot, named `Agents running`, while agents run in it; a clone's row leads with a running
spinner, and a batch's, `Start a batch from a file…` and `Add a path or URL…` with an icon.
What each workspace picker row shows, its key, lead, words, running dot and whether it can be
removed (only a workspace's can), is `describeRow` in `web/src/view/nav.ts`, its running rule
the nav's own (`isRunningIn`); the widget only lays it out. A
session's row leads with the nav's chat icon, `New session` with a plus, and the workspace's
active session shows its `active` note as the nav's `active` pill (`splitSessionLabel` in
`web/src/view/sessions.ts`, the row's words the same). What each session picker row lists, its
key, words, work, whether it's active, whether it opens and whether it can be renamed and deleted,
is `describeListedRow` in `web/src/view/sessions.ts`. A row's buttons (`Remove`, `Rename`,
`Delete`) are small ghost buttons that show while the row is pointed at, focused or highlighted,
and the name box is an `.input` beside a primary button. There is no filter box: the keys stay as
they are. The explorer and the dialog starting a batch take the `.dialog` look, head, body and
foot.

## The workspace picker

### What it lists

The workspaces served, as the TUI's [workspace picker](../workspaces/workspace-picker.md) lists
them, one row each: its label, its path, its active session's name and whether that one is
`running` or `idle`, the agents running in it by role (`2 coders · 1 reviewer`), where its active
session waits in line for a coder (`waiting: 2nd`, `waiting: next`), and `read-only` while
another orbit owns its repository, such as `orbit · /src/orbit · today, running · 2 coders ·
waiting: 2nd`; then a row for each clone under way (see [Adding workspaces](#adding-workspaces));
then a row for each batch, whose workspaces it leaves out (see [Batches in the web
app](batches.md)); then `Start a batch from a file…`, which opens the dialog [starting a
batch](batches.md#starting-a-batch-from-files) from files chosen in the browser; then `Add a path
or URL…`, last. The first row is highlighted. The app sends `Watch(["control_plane"])` while
either picker is open, so `AgentsChanged` keeps the agents current, and `Watch([])` once both
are closed; each `Catalog`, `SessionStateChanged` and `WorkspaceCloning` keeps the rows current,
the highlight staying on the row it was on, or where it was, within the rows, once that one's
gone (`web/src/view/keptHighlight.ts`, ported from `orbit.tui.view.common.kept_highlight`).

### Picking a workspace

`j`/`k` or the arrow keys move the highlight, and `enter` or a click on a row picks it; every row
is a button. A row clicked, or focused with `tab`, takes the highlight, and while a row has focus,
focus follows the highlight as `j`/`k` or the arrows move it, so `enter` and `space` pick the same
row; focus in the name box stays there. Picking a workspace closes the workspace picker and opens that workspace's session
picker, even when it has no session, where only `New session` is offered. A refusal nothing
else shows, such as of a `Watch`, shows under the list.

`esc` closes the picker once the app is on a workspace, and does nothing before. When a `Catalog`
no longer lists the workspace the app is on, the app is on none again and the picker opens, where
`esc` does nothing until a workspace is picked.

### Adding workspaces

`enter` or a click on `Add a path or URL…` opens the explorer, a dialog over the picker, as the
TUI's [explorer](../workspaces/explorer.md) does: it sends `ListDirectory(path=None)` and lists the
directory the server starts in (see [Browsing the server's directories](../protocol/browsing.md)),
its path as the heading, its directories below, repositories marked `⎇`, a workspace served
`(served)` and a symlink `→ <target>`, with the path or URL field above. `j`/`k` or the arrows
move; `enter`, `l` or a click on a row sends `ListDirectory` for that directory, and `enter` or a
click on a workspace served opens its session picker instead; `h` or the `Up` button lists the
directory above; `.` or the `Show hidden` button shows hidden directories, hidden at first, without
asking again; `esc` or `Back` goes back to the workspace picker. The explorer shows only the
listing last asked for: a listing for another path, as a symlink followed gives, shows once the one
asked for is accepted, and a late answer to an earlier one, accepted or refused, is left out, shown
nowhere. A listing of more than 2,000 directories says how many more there are, to be typed in the
field.

`a`, or a row's `Add` button, sends `AddWorkspace(path=…)` for that directory, or for a symlink's
target. `/` or a click puts the focus in the field, where `enter` or the field's `Add` button adds
what's typed, trimmed: a repository's whole URL (`https://…`, `ssh://…`, `file://…` or
`user@host:path`) as `AddWorkspace(url=…)`, else `AddWorkspace(path=…)`; `esc` goes back to the
listing. `tab` in the field completes the path's last directory name, as the TUI's does: from the
listing shown when the path is in that directory, else from a listing of the path's directory
asked for alone with `ListDirectory`, which the explorer doesn't move to, a refusal showing in the
field's hint; hidden directories complete only while they're shown. One match completes with a
trailing `/`; several complete as far as they agree, listed under the field. A URL, or a path with
nothing to complete, is left as it is. Focus stays in the field, and `shift+tab` moves it as the
browser does. Accepted, the explorer closes: a workspace added by its path opens its session picker as
soon as a `Catalog` lists it, the deepest workspace holding the path being the one added; a clone
goes on in the picker, in its row. A refusal (`invalid`, `unknown`, a path outside the server's
`browse_root`) shows why under the listing for an add from it, or in place of the field's hint for
what was typed, and the explorer stays open.

A clone's row says `Cloning <name>… 42%`, or git's phase while it gives no percentage, as each
`WorkspaceCloning` reports it, the URL standing in for a missing name; the row goes once the clone
is served, the `Catalog` listing its workspace in its place. If it fails, the `ErrorOccurred`
naming its `url` removes the row and, for the clone this picker asked for, shows its message
(such as git's `git_failed` lines) under the list. Every clone's row goes once a lost link is back,
as clones under way stop with the server.

### Removing workspaces

`x` on a workspace's row, or its `Remove` button, asks whether to stop serving it, as the TUI's
[workspace picker](../workspaces/workspace-picker.md) asks: `Stop serving <label>`, saying `Its
sessions can be kept, for when it's added again, or deleted with it.`, with three choices.
`Keep its sessions`, focused at first, sends `RemoveWorkspace(workspace)`; `Delete its sessions
too` sends it with `purge=true`, and for a clone the server made names the directory that goes too
(`Delete its sessions too, and its clone directory /var/orbit/clones/y`; see
[Purging](../serving/purging.md)); `Cancel`, or `esc`, removes nothing. `x` on a clone's row or on
`Add a path or URL…` does nothing. Choosing to remove clears the note under the list; once
accepted, the next `Catalog` leaves the workspace out. A refusal shows under the list, worded as
the server words it (see [Removing and purging a
workspace](../protocol/workspaces.md#removing-and-purging-a-workspace)): the workspace busy with
work, or viewed by another frontend; another orbit owning the repository when purging; a clone
holding unpushed work, listing what would be lost; or a purge that removed the workspace but
couldn't finish, naming `orbit db forget`. Removing the workspace the app is on leaves the picker
open, now working as at startup: the app is on none, and `esc` does nothing until a workspace is
picked.

### Left out for now

`Add <path>` is never offered, as the web app runs in no repository.

## The session picker

### What it lists

As the TUI's [session picker](../sessions/session-picker.md) lists them: from the workspace
picker, `Resume <name>` first and highlighted, the workspace's active session; then the other
saved sessions, in the `Catalog`'s order, the most recently active first; then `New session`.
`ctrl+p` opens it later for the workspace the app is on, with the session the app views first,
marked `●`, in place of `Resume`.

Each row shows the session's name, when it was last active (local time, `Dec 5 10:02`), `active`
on the workspace's active session, `running` while it runs work, or the wait it's in instead
(`waiting for a coder: 2nd in line`, `next in line` when it's next, `waiting for checks`,
`waiting for memory: 1.2 GB free, needs 2 GB`), `run paused: usage limit on claude; starts again
at 18:01` while its run waits to start again, `viewed by N` when N other frontends view it, how
many of its tasks stand at each status, each count beside the task list's `StatusIcon` for that
status, named by `findStatusLook`'s word (`done`, `running`, `pending`), finished work first and
statuses at none left out, and what they cost (`1.2M tok · $0.84`, or `0.62 credits`). A session open in another orbit shows only when it
was last active and `open in another orbit`, and one that can't be read `unreadable:` and the
reason; both rows are dimmed and can't be opened, so picking one does nothing. The rows follow
each `Catalog` and `SessionStateChanged` while the picker is open, and the highlight stays on
the session it was on as they move, as in the TUI; once that session is gone it stays where it
was, within the sessions, and on `New session` it stays there.

### Picking a session

`j`/`k` or the arrow keys move the highlight, and `enter` or a click on a row picks it; a row
clicked, or focused with `tab`, takes the highlight, as in the workspace picker. Picking a
session closes the picker and sends what the TUI sends for it:

- `Resume <name>` sends `Attach(workspace, active session)`.
- Picking the session the app views sends nothing, keeping it.
- Another session sends `Attach(workspace, session)` and then, while the workspace's active
  session is idle and no other frontend views it, `ActivateSession(session)`, switching what
  runs to it. The `ActivateSession` is addressed to the session it activates, as the `Attach`
  has the connection view that one by then. While the active session runs work or another frontend views it, only the
  `Attach` goes, a read-only view (see [Read-only views](../protocol/read-only-views.md)); once
  it's accepted, a modal offers to make it the active session (see
  [Read-only views and orbits in the web app](read-only.md)).

The `Snapshot` answering an `Attach` puts the app on that workspace and session, closing the
pickers, and replaces the list of workspaces with the conversation window, showing the session's
conversation (see [The web app's conversation](conversation.md)). Its `h2`,
`Conversation — <session name>`, the name cut to 30 characters, with `· read-only` after it while
the session viewed isn't the workspace's active one, isn't drawn: it's visually hidden, kept only
as the window's accessible name (see [The title](conversation.md#the-title)).

`New session` shows a box for its name, focused, with a `Start` button: `enter` or `Start`
starts the session with `NewSession(name)`, named for the date and time when the box is empty
(`NewSession(name=None)`), first attaching to the workspace's active session if the app isn't on
that workspace; `esc` in the box goes back to the list. Until the new session's `Snapshot` or a
refusal answers the `NewSession`, the app awaits it as it awaits an `Attach`: a `Catalog` meanwhile
doesn't open the workspace picker, and that `Snapshot` puts the app on the new session with both
pickers closed. Unlike an `Attach`, the link doesn't send a `NewSession` again on reconnecting,
so the wait ends when the link is reported down: the new connection's `Catalog` opens the
workspace picker again while the app is on no workspace. While the link reads reconnecting, a
`NewSession` is refused with `Not connected` even once a retry's socket to the relay is open,
until the control plane speaks on it, so one the relay loses with its socket is never awaited.

A refused pick, or one sent while the link is down (`Not connected`), opens the picker again,
with the refusal under the list, such as `Can't switch: the architect is answering. Press ctrl+x
to stop it.`, and nothing goes to the conversation. The commands of a pick stop at the first one
that can't be sent.

`esc` on the list closes the picker and keeps the session viewed, as picking it does; at startup,
before the app views any session, `esc` goes back to the workspace picker instead, as the web app
has no quit.

### Renaming and deleting

As in the TUI (see [Renaming and deleting](../sessions/session-picker.md#renaming-and-deleting)),
`r` in the list renames the highlighted session, the open one included: the name box shows,
focused, starting from the old name, its hint `enter rename · esc back` and its button `Save`
in place of `Start`; `enter` or `Save` saves it with `RenameSession(session, name)`, the name
trimmed, and an empty name keeps the old one, sending nothing; either way the picker goes back to
its list, staying open. `esc` goes back to the list too. The box's `enter` and its button both go
through `SessionPicking.submit` (`web/src/control/sessions.ts`), which saves while renaming and
starts a new session otherwise, and the button's label comes from `labelNameBox` in
`web/src/view/sessions.ts`. `x` deletes the highlighted session after a `y`/`n` confirm,
`Delete "old"? Its tasks and review state are gone for good.`, where `esc` is no and `y` sends
`DeleteSession(session)`. Both go to the picker's workspace, at the session the app views there,
or else its active session. Each saved session's row also has `Rename` and `Delete` buttons for
the mouse, which highlight the row and do what `r` and `x` do. On `New session`, `r` and `x` do
nothing, and it has no buttons.

The rules of the TUI's picker hold, and the app refuses what the backend would refuse before
sending anything, with the backend's words: the open session can't be deleted (`Can't delete the
open session.`), nor one another frontend views (`Can't delete "old": 1 other frontend views
it.`); a session open in another orbit can be neither renamed nor deleted (`Can't rename "old":
it's open in another orbit.`); an unreadable one can be deleted, but not renamed (`Can't rename
the session s2: <reason>.`). A row's buttons are disabled where its key would be refused so. A
refusal, the app's own or the control plane's, shows under the list, or in place of the name
box's hint while the box shows, until the next rename or delete; nothing goes to the
conversation. The list follows the `Catalog` that follows either, as it follows every `Catalog`,
and so does the conversation window's title when the session viewed is renamed.

## In the nav

The nav's lists (see [the shell](shell.md#the-nav)) list what the pickers list, and the pickers are
quick switchers over the same lists: a row of the nav does what the same row of a picker does,
through the same controller. A session's row picks it as the session picker's row does, with the
same commands (resume, view read-only, switch) and the same local refusals, at the session picker
as `ctrl+p` would open it on the workspace open (`findListedSessions` in
`web/src/state/app.ts`), but a refusal says why under the nav's Sessions heading
(`navRefused`), cleared by the next pick there, by any `Attach` or `NewSession` sent, from the
nav, a picker or a batch view, and once the app moves to another workspace (`leaveNavNote` in
`web/src/state/app.ts`). Its menu's Rename opens the session picker on its
name box, renaming that session, and Delete opens the session picker asking the same confirmation;
`New session` opens the session picker on its name box, naming a new session. A workspace's row
opens the workspace picker and picks its row, which opens its session picker; its Remove opens the
workspace picker asking the remove question; `Add a path or URL…` opens the explorer over the
workspace picker, and a batch's row its batch view, the page filling the centre column.

A session's row in the nav ends with the `active` pill on the workspace's active session, as the
picker's row has its `active` note, and on every other session with how long ago it was last
active, muted (`.meta`), as decision 50 of the redesign has it: `now` under a minute, then `12m`
under an hour, `3h` under a day, `2d` under a week, then the date, `Nov 28`, with the year once it
isn't this year, `Nov 28, 2025`, in local time; a session without a readable `last_active` shows
nothing there (`wordAge` in `web/src/view/sessions.ts`, from the session's `lastActive` that
`describeNavLists` keeps). The nav reads the app's `Clock` as it draws, and draws its sessions
again every minute while one of them shows its age (`useTicking`), so the ages move on as the
clock runs, with nothing else changing. `SessionPicking`'s `open`, `startNew`,
`pickListed`, `renameListed` and `removeListed`, and `WorkspacePicking`'s `open`,
`pickWorkspace`, `removeWorkspace`, `pickBatch` and `add`, find the row by its id and do what the
picker's row does, so the nav sends no command a picker doesn't.

## Differences from the TUI

The look differs from the TUI's by decision 6 of [the web redesign plan](../plans/00064-feature-web-redesign.md),
while the commands, the refusals and the keys stay the TUI's. Beyond that:

`alt+w` opens the workspace picker, where the TUI uses `ctrl+w`. The web app's workspace picker
has no path box: a clone that fails shows its message under the list, where the TUI shows it in
the path box's hint with the URL back in the box; the explorer's field takes paths and URLs. Each
explorer row and the field have an `Add` button, and the explorer `Up`, `Show hidden` and `Back`
buttons, and each workspace's row a `Remove` button, for the mouse. Where the TUI quits on `esc`
before a workspace or session is picked, the web app does nothing in the workspace picker and goes
back to it from the session picker, so their hints read `j/k move · enter open · x remove` and
`j/k move · enter open · r rename · x delete · esc back`, then `j/k move · enter open · x remove ·
esc close` and `j/k move · enter open · r rename · x delete · esc close` once the app views a
session. The web app refuses a rename or delete the
backend would refuse before sending it, with the backend's words, where the TUI sends it for the
backend to refuse: a local refusal the user reads the same either way.

## The code

The row wording, the conversation window's title and the waits are pure functions in
`web/src/view/workspaces.ts`, ported from `orbit.tui.view.workspaces`; the session picker's rows,
their wording and what a pick or a new session sends, and why a rename or delete is refused, are pure
functions in `web/src/view/sessions.ts`, ported from `orbit.tui.view.sessions`, with tokens and cost worded by
`web/src/view/usage.ts`, as `orbit.tui.view.usage` words them. Where the app is, the workspace
it's on, the session it views and the `Attach` or `NewSession` it awaits, is a `Place` in
`web/src/state/place.ts`, ported from `orbit.tui.view.place`'s rules for a connected frontend:
pure functions of the `Catalog` and each `Snapshot`. Both pickers' state, each open with its
highlight and note or closed, and the session picker's workspace, whether it opened at startup,
and what it shows over its list (`box`, one union: just the list, the name box naming a new
session or renaming a saved one with the name typed, or the confirmation asking whether to
delete one), is part of the app's reducer in `web/src/state/app.ts`, whose
`listSessionRows` derives the session picker's rows once, for the reducer keeping the highlight on
its session and the controller picking the highlighted row, so both index the same order;
the session picker's controller, `SessionPicking` in `web/src/control/sessions.ts`, as
`orbit.tui.view.session_picker`, highlights a row clicked or focused, takes what's typed in the name box, sends a pick's or a new
session's commands until one fails to send, renames and deletes saved sessions, refusing locally
what the backend would refuse, and binds the picker's keys, the delete confirmation's while it
asks; the workspace picker's
controller, `WorkspacePicking` in `web/src/control/picker.ts`, as
`orbit.tui.view.workspace_picker.WorkspacePicker`, holds what picking a row and highlighting a row clicked or focused do, asking
whether to remove a workspace and sending the `RemoveWorkspace` chosen, the keys the picker binds,
and watching the control-plane stream, and owns the explorer's controller,
`ExplorerControl` in `web/src/control/explorer.ts`, as `orbit.tui.view.explorer.Explorer`, which
lists directories, sends adds and binds the explorer's keys. The picker's rows, the clones'
wording and progress, what's typed adding by path or URL and which workspace a path added are
pure functions in `web/src/view/workspaces.ts`; the explorer's wording and paths are in
`web/src/view/explorer.ts`, with the completion rules (`findCompletionParent`, `completePath`)
ported from `orbit.tui.view.explorer`'s, and its state, the listing shown and awaited, the
highlight, hidden directories, the field and its notes, the listing asked for to complete from and
the candidates, in `web/src/state/explorer.ts`, held in the open workspace
picker beside what it awaits of an add (`adding`) and the workspace it asks whether to stop
serving (`removing`), whose title, choices and `RemoveWorkspace` are pure functions in
`web/src/view/workspaces.ts`, ported from `orbit.tui.view.workspaces`, and whose question is a
`web/src/ui/Modal.tsx`, its first choice focused and `esc` picking `Cancel`; and the clones under way in the app's
`cloning`, cleared on each `Welcome`; `web/src/control/app-keys.ts` holds the
app's own keys and when to watch (while either picker is open), so the page frame
(`web/src/app/App.tsx`) only wires the two; and `web/src/ui/WorkspacePicker.tsx` and `web/src/ui/SessionPicker.tsx` lay them out. Commands go
through the `CommandDesk` (`web/src/control/desk.ts`), as in `orbit.tui.view.commands`: it stamps
each with a fresh `command_id` and the envelope's `workspace` and `session` (none for a
control-plane command such as `Watch`, those it names for an `Attach`, else the place's, or those
a send names, as the commands of a pick name the picked workspace and the session viewed
there), and matches `CommandAccepted` and
`CommandRefused` to what awaits them by id, a newer `Attach` superseding the older's follow-up.
What awaits each outcome is kept by `web/src/view/outcomes.ts`, ported from
`orbit.tui.view.outcomes`, along with the ids of the commands a newer one of their kind, and
`scope` where it's given, superseded, each
forgotten once its outcome arrives: that late outcome, acceptance or refusal, is left out, not
shown as a note, while a refusal nothing ever awaited still is.

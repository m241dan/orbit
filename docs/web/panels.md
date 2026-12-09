---
type: concept
title: The web app's panels
description: The cards in the web app's sidebar beside the task list, in the order of the panel header's Tasks or Run view, the verification steps with their status icons, a running step's time, a set's or the startup check's title and a failed set's output, the usage limits as meters once reported with the breakdown of spend by role in their head, and the review status under the agents pane; the session's spend in the conversation's corner and the viewing and paused banners over the composer; what each follows, and where they differ from the TUI.
covers:
  - web/src/view/panels.ts
  - web/src/view/limits.ts
  - web/src/view/spend.ts
  - web/src/control/spending-keys.ts
  - web/src/ui/Panels.tsx
  - web/src/ui/PanelHead.tsx
  - web/src/ui/SpendingModal.tsx
  - web/src/state/conversation.ts
  - web/src/state/app.ts
  - web/src/view/status.ts
  - web/src/ui/StatusIcon.tsx
---

# The web app's panels

Under the [task list](task-list.md), the sidebar shows the panels of the session viewed, each a
card as `orbit.css` draws the right panel's (`.card`, headed by its title), in the order of the
redesign's mockup: the verification steps, the [agents pane](agents-pane.md), with the review
status in its head, then the usage limits. That's the Tasks view; the panel header's switch also
offers Run, which puts the verification steps first, above the task list, then the usage limits
and the agents pane, for long check runs (`listPanelCards` in `web/src/view/panels.ts`). The cards
sit in the right panel's body (`.panel-body`), which scrolls when they're taller than it. The switch is the app's `panelView`, Tasks until
the user picks Run, and kept across each `Snapshot` (see
[The web app's shell](shell.md#the-top-bar-and-the-panel-header)). The merge holds show in the task list's title, as the TUI's
do (see [Merge holds](#merge-holds)). Each follows the session's events and starts afresh from
each `Snapshot`; `ctrl+b` hides them with the sidebar.
The verification steps are a window, as the TUI's are, between the task list and the agents pane:
`h`/`j`/`k`/`l` reach them and a click selects them, outlining them in the accent colour, though
they have no keys of their own (see [Moving between windows](keys.md#moving-between-windows)). The
other panels aren't windows: `h`/`j`/`k`/`l` don't move to them and a click doesn't select them. The rules are `web/src/view/panels.ts`, ported from
`orbit.tui.view.panels`, and the panels `web/src/ui/Panels.tsx`.

## Verification steps

The panel named `Verification steps`, its accessible name, is headed `Verification`, with the
title of the run it shows muted beside it on the same line (`.sub`): the title the steps came
with, else `task 8` while task 8 is verifying (`wordRunTitle` in `web/src/view/panels.ts`), else
nothing. It shows the steps as the last `VerificationChanged` reported
them, or the `Snapshot`'s `steps`, `steps_title` and `steps_output` (see
[Verification events](../protocol/verification-events.md) and
[Verification steps](../verification/steps.md)). Each step is a row (`.step`) with its status icon
and its name, the icon from the rule a task's status takes (`findStatusLook` in
`web/src/view/status.ts`, see [the task list](task-list.md#rows)): pending is `pending`, passed
`done`, failed `failed`, cancelled `stopped`, skipped `skipped`, each named by its word. A running
step's icon turns, by CSS alone, and its row ends with how long it has run (`.dur`), as a turn's
time reads (`12s`, `2m05s`), timed from when the app was told it started and moving on each second
while it runs.

When the steps check something other than the current task, the `title` names it beside the head: the
[startup check](../verification/startup-check.md)'s run, or a [check set](../verification/check-sets.md)'s,
such as `mutation`. A set's failed run carries its failing step's output, of which the panel shows
the last 10 lines under the steps in a code block, as the TUI does; the set's next report without output drops it.
A long output scrolls within the panel, which takes at most 40% of the sidebar's height, its lines
kept whole and scrolling sideways when they're wide.

While no steps are configured, and so no `VerificationChanged` comes, it says `No verification
steps — work with the planner to set them up.`

## Usage

The panel titled `Usage` shows the subscription limits the last `UsageChanged` reported, whichever
runtime reported it, as the TUI's does (see [The usage panel](../sessions/usage-panel.md) and
[Session state](../protocol/session-state.md)); the handshake sends the latest after each
`Snapshot`, and a later one replaces it. It shows only once a `UsageChanged` has come, as the TUI's
stays hidden till then, and doesn't name the runtime. Each limit, **Session** then **Week**, is a
meter (`.meter`): its label and the percent used, and when it resets in local time, `Session 42%`
and `resets 3:40pm` for today or `Week 80%` and `resets Mon 9:00am` for another day, over a bar
green below 75%, amber from 75% and red from 90%. Unless the fetch was fine, the labels and bars
are dimmed, as the last good
numbers, and a line says why: `usage: rate limited, retrying 1:05pm` or `usage unavailable:
offline`; a fetch with no limits says `no usage limits reported`. The reset times are read again
each minute, so they name the weekday once the day has changed. The rules are
`web/src/view/limits.ts`, ported from `orbit.tui.view.panels`' `usage_lines`.

`u` on a conversational role's tab opens the breakdown of usage by role (see
[What tasks spend](../tasks/spending.md)), and so does the `Usage by role` button in the head of
the usage panel, showing `u` as its badge, which shows only there, and so once usage is reported: a modal titled `Usage by role` listing, for each role with usage,
what it spent itself and, a line each, what it caused each consultant to spend (`planner: $0.42
itself`, `  caused experimenter: $1.10`), or `Nothing spent yet.`. `j`/`k` scroll it, and `esc` or
its `Close` button closes it; while it shows, no other key is bound. It follows the session viewed's
`role_spent` and `caused_spent`, from the `Snapshot` and each `SessionStateChanged` of that session,
one that says none of either keeping what's known (`web/src/view/spend.ts`,
`web/src/control/spending-keys.ts`, `web/src/ui/SpendingModal.tsx`).

## What the session spent

The conversation's lower right corner says what the tab shown spent, as the TUI's transcript's
corner does (`findCorner` in `web/src/state/app.ts`): on All the session's total, `session $2.00`,
in dollars, credits (`session $2.00 · 0.50 credits`) or both; on a conversational role's tab what it
spent itself, then what it caused each consultant to spend, named up to two and counted beyond, and
the sum, `planner $0.42 · via experimenter $1.10 · $1.52`, or just its own figure when it caused
nothing; on another pinned role's tab its own total; on an agent's tab what its task has cost. It
says nothing while nothing was spent.

## Pauses and waits

While the run of the session viewed waits to start again by itself, after a usage limit or an
outage, an amber banner over the composer says so (see
[The banners](prompt.md#the-banners)), with the runtime it's paused on and when it starts again in
local time: `run paused: usage limit on claude; starts again at 18:01`, `run paused: claude's API
isn't answering; trying again at 14:20`, or `run paused; starts again at 14:20` for a reason the app
doesn't know (see [Pauses](../tasks/pauses.md)). It follows the session's `paused_until`,
`paused_for` and `paused_runtime`, and goes once they clear (`findPaused` in
`web/src/state/app.ts`). A run waiting for a coder or for checks shows on the task list's rows, as
the TUI's does, without its `⏳`: `waiting: 3 coders busy` on the task about to run, `waiting for
checks: 2nd in line` on a task whose checks wait (see [Taking turns](../tasks/taking-turns.md) and
[The web app's task list](task-list.md)), and the session picker says the same.

While the app views a session read-only, one that isn't the active session, a line above the
prompt, over the paused line, says what the active session is doing, as the TUI's does: `viewing
old; today is idle (enter to switch)`, `viewing old; today is waiting for a coder: 2nd in line
(enter to switch when it's idle)`, `viewing old; today is running the planner and a task (enter
to switch when it's idle)`, or `viewing old, not the active session (enter to switch)` while no
session is active; `enter` on the prompt offers the switch (see
[Read-only views and orbits in the web app](read-only.md)). It follows the catalog's sessions, their names, `state` and `activity`, and goes
once the session viewed is the active one (`findViewingMark` in `web/src/state/app.ts`,
`viewingMark` and `runningWords` in `web/src/view/sessions.ts`).

## Review status

The [agents pane](agents-pane.md)'s head says whether the session's review is paused, at its right,
where the TUI's agents pane has its border's subtitle, from the last `ReviewStatus` or the `Snapshot`'s
`review` (see [Review status](../protocol/review-status.md) and
[Batches and rounds](../reviews/batches.md)): `review: active`, `review: active · 2 open` while
review batches are open, or `review: paused`. It says nothing while the session has no review, as
when reviews are off (`reviewLine` in `web/src/view/agents.ts`, ported from
`orbit.tui.view.agents.review_line`).

## Merge holds

The session's `merge_holds` and `waiting_to_merge`, from the `Snapshot` and each
`SessionStateChanged` (see [Merge holds](../verification/merge-holds.md) and
[Session state](../protocol/session-state.md)), show as the TUI shows them: the
[task list](task-list.md)'s title names the sets and counts the blocking findings holding merges,
`Task list · merges held: stress failed`, several sets joined with commas, then `blocking finding`
or `blocking findings` (`titleTaskList` and `wordMergesHeld` in `web/src/view/tasks.ts`, ported
from `orbit.tui.view.tasks`' `task_list_title` and `merges_held`), and each task whose work waits
says `waiting to merge` on its row. Both go once the holds lift and the work lands; releasing a
hold by hand is [`ctrl+f`](running.md), whose confirmation names the sets and findings.

## Where they differ from the TUI

- The usage panel's head has a `Usage by role` button, doing what `u` does, shown on a
  conversational role's tab where `u` works: a mouse affordance beside the TUI's key.
- The panel header's Tasks / Run switch reorders the panels, where the TUI's are fixed.
- Steps show as `orbit.css`'s status icons named by a word, and limits as meters, where the TUI
  shows emoji, the Braille spinner and bars of characters.

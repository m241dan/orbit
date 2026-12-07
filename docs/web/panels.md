---
type: concept
title: The web app's panels
description: The panels in the web app's sidebar under the task list, the verification steps with their icons, a running step's time, a set's or the startup check's title and a failed set's output, the usage limits by runtime with the breakdown of spend by role, the review status, and the merge holds with the work waiting to merge; the session's spend in the conversation's corner and the viewing and paused lines by the prompt; what each follows, and where they differ from the TUI.
covers:
  - web/src/view/panels.ts
  - web/src/view/limits.ts
  - web/src/view/spend.ts
  - web/src/control/spending-keys.ts
  - web/src/ui/Panels.tsx
  - web/src/ui/SpendingModal.tsx
  - web/src/state/conversation.ts
  - web/src/state/app.ts
---

# The web app's panels

Under the [task list](task-list.md), the sidebar shows the panels of the session viewed, in the
TUI's order: the verification steps, the usage limits, the review status, then the merge holds,
with the [agents pane](agents-pane.md) between the usage limits and the review status.
Each follows the
session's events and starts afresh from each `Snapshot`; `ctrl+b` hides them with the sidebar.
The verification steps are a window, as the TUI's are, between the task list and the agents pane:
`h`/`j`/`k`/`l` reach them and a click selects them, outlining them in the accent colour, though
they have no keys of their own (see [Moving between windows](keys.md#moving-between-windows)). The
other panels aren't windows: `h`/`j`/`k`/`l` don't move to them and a click doesn't select them. The rules are `web/src/view/panels.ts`, ported from
`orbit.tui.view.panels`, and the panels `web/src/ui/Panels.tsx`.

## Verification steps

The panel titled `Verification steps` shows the steps as the last `VerificationChanged` reported
them, or the `Snapshot`'s `steps`, `steps_title` and `steps_output` (see
[Verification events](../protocol/verification-events.md) and
[Verification steps](../verification/steps.md)). Each step is a line with its status's icon:
`⏳` pending, `✅` passed, `❌` failed, `🛑` cancelled, `⏩` skipped. A running step shows the
spinner and how long it has run, as a turn's time reads (`◜ Unit tests · 12s`, `2m05s`), timed
from when the app was told it started and moving on each second while it runs.

When the steps check something other than the current task, the `title` names it above them: the
[startup check](../verification/startup-check.md)'s run, or a [check set](../verification/check-sets.md)'s,
such as `mutation`. A set's failed run carries its failing step's output, of which the panel shows
the last 10 lines under the steps, as the TUI does; the set's next report without output drops it.
A long output scrolls within the panel, which takes at most 40% of the sidebar's height, its lines
kept whole and scrolling sideways when they're wide.

While no steps are configured, and so no `VerificationChanged` comes, it says `No verification
steps — work with the planner to set them up.`

## Usage

The panel titled `Usage` shows the subscription limits the last `UsageChanged` of each runtime
reported, under the runtime's name, such as `claude` (see [The usage panel](../sessions/usage-panel.md)
and [Session state](../protocol/session-state.md)); the handshake sends the latest after each
`Snapshot`, and a later one replaces it. Each limit, **Session** then **Week**, is a header with the
percent used and when it resets in local time, `Session  42%  resets 3:40pm` for today or
`Week  80%  resets Mon 9:00am` for another day, over a bar green below 75%, yellow from 75% and red
from 90%. Unless the fetch was fine, the headers and bars are dimmed, as the last good numbers, and a
line says why: `usage: rate limited, retrying 1:05pm` or `usage unavailable: offline`; a fetch with
no limits says `no usage limits reported`. The reset times are read again each minute, so they name
the weekday once the day has changed. A runtime of the workspace's roles whose usage isn't known
(`usage_known` false, see [Handshake](../protocol/handshake.md)), and that reports no limits, shows
under its name as `usage unknown`. Before any of that, the panel says `usage not fetched yet`. The
rules are `web/src/view/limits.ts`.

The panel's `By role` button opens the breakdown of usage by role, as `u` does on a conversational
role's tab (see [What tasks spend](../tasks/spending.md)): a modal titled `Usage by role` listing,
for each role with usage, what it spent itself and, a line each, what it caused each consultant to
spend (`planner: $0.42 itself`, `  caused experimenter: $1.10`), or `Nothing spent yet.`. `j`/`k`
scroll it, and `esc` or its `Close` button closes it; while it shows, no other key is bound. It
follows the session viewed's `role_spent` and `caused_spent`, from the `Snapshot` and each
`SessionStateChanged` of that session, one that says none of either keeping what's known
(`web/src/view/spend.ts`, `web/src/control/spending-keys.ts`, `web/src/ui/SpendingModal.tsx`).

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
outage, a line above the prompt says so, with the runtime it's paused on and when it starts again in
local time: `run paused: usage limit on claude; starts again at 18:01`, `run paused: claude's API
isn't answering; trying again at 14:20`, or `run paused; starts again at 14:20` for a reason the app
doesn't know (see [Pauses](../tasks/pauses.md)). It follows the session's `paused_until`,
`paused_for` and `paused_runtime`, and goes once they clear (`findPaused` in
`web/src/state/app.ts`). A run waiting for a coder or for checks shows on the task list's rows, as
the TUI's does: `⏳ waiting: 3 coders busy` on the task about to run, `⏳ waiting for checks: 2nd in
line` on a task whose checks wait (see [Taking turns](../tasks/taking-turns.md) and
[The web app's task list](task-list.md)), and the session picker says the same.

While the app views a session read-only, one that isn't the active session, a line above the
prompt, over the paused line, says what the active session is doing, as the TUI's does: `viewing
old; today is idle (ctrl+p to switch)`, `viewing old; today is waiting for a coder: 2nd in line
(ctrl+p to switch when it's idle)`, `viewing old; today is running the planner and a task (ctrl+p
to switch when it's idle)`, or `viewing old, not the active session (ctrl+p to switch)` while no
session is active. It follows the catalog's sessions, their names, `state` and `activity`, and goes
once the session viewed is the active one (`findViewingMark` in `web/src/state/app.ts`,
`viewingMark` and `runningWords` in `web/src/view/sessions.ts`).

## Review status

The panel titled `Review` says whether the session's review is paused, as the TUI's agents pane
does, from the last `ReviewStatus` or the `Snapshot`'s `review` (see
[Review status](../protocol/review-status.md) and [Batches and rounds](../reviews/batches.md)):
`review: active`, `review: active · 2 open` while review batches are open, or `review: paused`.
It doesn't show while the session has no review, as when reviews are off.

## Merge holds

The panel titled `Merge holds` follows the session's `merge_holds` and `waiting_to_merge`, from
the `Snapshot` and each `SessionStateChanged` (see [Merge holds](../verification/merge-holds.md)
and [Session state](../protocol/session-state.md)). Each hold is a line: a set's names the commit
it failed on and why, `stress failed on 1a2b3c4: Stress tests failed`, and a blocking finding's
the lens that raised it and the finding, `bugs-reviewer's blocking finding on 9f8e7d6: Fix the
race`. A last line names the tasks whose work waits, `waiting to merge: tasks 3 and 5`. It shows
only while merges are held or work waits, and goes once the holds lift and the work lands;
releasing a hold by hand is [`ctrl+f`](running.md).

## Where they differ from the TUI

- The TUI shows the review status as its agents pane's subtitle, and the merge holds in the task
  list's title and the waiting tasks' rows; the web app gives each a panel of its own, the review
  status beneath its [agents pane](agents-pane.md), whose title says only `Agents`, and the merge
  holds in lines that name what holds them and the tasks waiting.
- The TUI hides the usage panel until usage is fetched; the web app shows it from the start, saying
  `usage not fetched yet`, so its `By role` button is always there. That button opens the breakdown
  on any tab, where `u` works, as in the TUI, only on a conversational role's tab.
- The usage panel names each runtime above its limits, and shows a runtime whose usage isn't known
  as `usage unknown`; the TUI shows one runtime's limits unnamed.
- The line by the prompt of a session viewed read-only says `ctrl+p to switch` where the TUI's says
  `enter to switch`: the web app switches through the session picker, which makes the session
  picked the active one while the active one is idle.

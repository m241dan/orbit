---
type: concept
title: The web app's panels
description: The panels in the web app's sidebar under the task list, the verification steps with their icons, a running step's time, a set's or the startup check's title and a failed set's output, the review status, and the merge holds with the work waiting to merge, what each follows, and where they differ from the TUI.
covers:
  - web/src/view/panels.ts
  - web/src/ui/Panels.tsx
  - web/src/state/conversation.ts
  - web/src/state/app.ts
---

# The web app's panels

Under the [task list](task-list.md), the sidebar shows the panels of the session viewed, in the
TUI's order: the verification steps, the review status, then the merge holds. Each follows the
session's events and starts afresh from each `Snapshot`; `ctrl+b` hides them with the sidebar.
They aren't windows: `h`/`j`/`k`/`l` don't move to them and a click doesn't select them, as the
TUI's side panels can't be focused. The rules are `web/src/view/panels.ts`, ported from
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

- The TUI shows the review status as a line of its agents pane, and the merge holds in the task
  list's title and the waiting tasks' rows; the web app gives each a panel of its own, as its
  agents pane is still to come.
- The usage panel is still to come.

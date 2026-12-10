---
type: plan
title: Web UI tweaks requirements
status: in-progress
date: 2026-12-10
---

# Web UI tweaks requirements

The requirements agreed for the web app's open fixes and tweaks, listed in
`design/web-redesign/web-ui-tweaks-and-fixes.md` (the tweaks doc); the tasks below build them.

## Goal

The web app matches its mockups (`design/web-redesign/*.html`), Flow stays readable in sessions with
many tasks, and the planner can take an uploaded doc as input. Done means, as the tweaks doc says:

1. Every row under Layout and alignment and Flow drawings is fixed, and the screen captures
   (`design/web-redesign/screenshots/actual/`, made by `npm run screens` in `web/`) are recaptured
   and show it.
2. Every row under To check is either fixed in the app or traced to the capture fixture
   (`web/e2e-screens/support/scene.ts`, `web/e2e-screens/screens.spec.ts`) and fixed there, with
   the cause noted in its row.
3. Flow's Live window works on every tab as the tweaks doc describes, with tests for the window's
   pure rules.
4. A text file, PDF or image attached in the web composer or the TUI reaches the planner, which
   plans from it.
5. The checks in `.orbit/config.toml` pass, and `docs/web/` describes the new behaviour.

The work runs in the tweaks doc's four phases, each landing before the next is planned: 1, fix what's
broken (Layout and alignment, To check, recapture); 2, the Flow drawings; 3, Flow's time window;
4, uploads. The tweaks doc's Decisions table holds for all of them. Each task sets its row's
Status in the tweaks doc to `Done`, and a To check row's to `Done (app: <cause>)` or
`Done (fixture: <cause>)`.

## Phase 1: layout and alignment

1. Focus: the 1px accent rings round whole windows go (the conversation, Flow, the right panel's
   cards and the inspector); focus shows on the window's highlighted row, as the mockups do. The
   verification card and the inspector, which have no rows, show focus by their head turning the
   accent colour. The composer keeps its ring (the mockup has it). The `selected`/`active`
   classes stay for tests; only their drawing changes (over keeping a quieter ring: it still cuts
   across the top bar).
2. Task list: a draft's `Accept` sits at the row's right edge; the row's hidden `⋯` menu no
   longer takes room beside it, so the title wraps only at Accept.
3. Working rows: the call's clock and the turn's clock are two fixed-width, right-aligned
   columns, so rows with one time and rows with two line up; an agent with no tool call running
   but an open request to orbit says `waiting on <tool>` as its activity, as the agents card does.
4. Agents card: the avatar aligns to the row's first line, the activity text is clamped to two
   lines, and the task list card absorbs the panel's spare height so the agents card shows whole
   at the panel's foot.
5. Pipeline counter: the `›` separators sit on the numbers' line.
6. Batch view: `Open session` runs to the right edge as `no session yet` does; the page leaves
   room under its last row for the toast; the table card no longer shrinks and hides rows, the
   page scrolls instead; the sidebar marks the batch being viewed as it marks the session viewed.
7. Batch filters: a row of chips over the repository table, `All <n>`, `Needs attention <n>`
   (stuck and failed), `Running <n>` (running and cloning, as the page's Running count is) and
   `Done <n>`, one pressed at a time, `All` by default; and a `Filter repositories…` box matching
   repository names case-insensitively, combined with the chip. Filters reset when another batch
   is viewed and aren't stored. With nothing matching, the table says `No repositories match.`
   `j`/`k` move over the rows shown (over a chip for every state: the mockup has these four).
8. Shortcut sheet: three columns, each group whole in one column (balanced by entry count);
   the head stays and the body scrolls inside the sheet, which fits the viewport.
9. Task editor: Effort's options stay on one row; the heading reads `Edit task <id>` with a
   subtitle under it, the task's status (`Draft`) and, when the planner edited it, ` · edited by
   <role>`, by the task list's rule.
10. Reviews tab: no card inside the tab's card (reviews are separated by a divider); every
    review opens collapsed, the highlight still opening the one it lands in; each lens task is
    titled by its lens (`Bugs`, `Tests`, …, `Merge pass`), other rows keeping their titles; the
    tab counts reviews, not review tasks (as the tweaks doc decides).
11. Sidebar: the workspace activity spinner has a visible track, so it reads as a whole ring in
    light and dark themes.
12. Top bar: `Stop run` and `Triggers` show their labels again, revising the web redesign's
    decision 80; the session's name gives way first on a narrow bar. Run stops looking disabled
    while a run is going: it looks enabled and a click then does nothing, as its key does (over
    hiding it: the mockup always shows it).
13. Left nav: collapses to a 56px icon rail as the Flow mockups draw it (the brand, the
    workspace's badge, sessions, batches, new workspace, and Reports, Theme and the connection dot
    at its foot), the centre taking the width; a button at the nav's top toggles it, and so does
    `alt+b` anywhere no modal or picker is open, not while typing; it's web only, listed under the
    differences from the TUI, on the shortcut sheet and in `docs/web/keys.md`; the rail's icons
    keep their tooltips and clicks; the choice is kept in the browser's storage under
    `orbit.navRail`, like the theme; below 760px, where the nav is a drawer, the toggle does
    nothing. `h`/`j`/`k`/`l` never visit the nav, so nothing changes there.
14. The composer's text box grows a line at a time as its text wraps, up to 8 lines, then
    scrolls, refitting when its width changes; its send arrow is centred in its circle (app.css's
    old-button padding pushed it right). Both came up beside the tweaks doc.

## Phase 1: to check

15. The agent's message without a header: in the app, a notice by the same agent no longer
    carries the speaker on, so the message after it is headed, as `docs/web/conversation.md`
    says; the heading shows the role tag beside the name. Times can't show: events carry none. In
    the fixture, agent-3's summary comes after its calls, in a finished turn, so it isn't drawn as
    thinking. The task card is there but scrolled out of view: the fixture's opening is trimmed so
    it shows (over a sticky task card: a new behaviour no row asks for).
16. `0 tok`: a usage with no tokens shows only its cost (`$0.22`), in the web app and the TUI alike.
17. A failed check's task (`unverified`) shows the red `!` as Flow and the TUI do, and its
    reason ends with a `why?` link opening the why modal, as `f` does.
18. `waiting to merge`: the fixture marked running and verifying tasks waiting; it's fixed. The
    task list and the pipeline counter take waiting to merge only for completed tasks, as Flow
    does, so the three can't disagree.
19. `0:00` clocks: the captures froze the clock; they run it instead, and push agent-4's live
    work after time has passed, so clocks read real times. The app still times work from when it
    connected, as events carry no times.
20. The inspector: a successful Edit, MultiEdit or Write shows its diff without the tool's raw
    output (shown only when the call failed), and each edit's diff opens with a
    `@@ -a,b +c,d @@` hunk header once its line numbers are known.

## How it will be built

Phase 1, in landing order:

1. This record.
2. The composer: its box fits its text's height; the send button's padding.
3. Focus on rows: window rings go; head tint for the verification card and inspector.
4. The task row's Accept at the right edge.
5. Working rows: `callClock` and `turnClock` columns; `waiting on <tool>`.
6. The agents card and the pipeline separators.
7. The batch view's layout and the sidebar's viewed batch (`NavBatch.viewed`).
8. The batch view's filters.
9. The shortcut sheet's columns.
10. The task editor's Effort row and heading.
11. The Reviews tab: flat, collapsed, lens titles, counting reviews.
12. The sidebar spinner, the top bar's labels and Run.
13. The left nav's rail (`orbit.navRail`, `alt+b`).
14. Conversation headings after notices, with the role tag; the fixture's agent-3 turn and
    opening.
15. Usage with no tokens, web and TUI.
16. The red `!` and `why?` for unverified tasks.
17. Waiting to merge for completed tasks only; the fixture's waiting lists.
18. The inspector's edit output and hunk headers.
19. The captures' running clock; recapture every screen.

Phases 2 to 4 are planned once phase 1 lands; the last task of phase 4 sets this record's
`status: done`.

## Deferred

- Times in message headings and per-step durations: events and steps carry no times; a protocol
  change.
- Seeding clocks from the Snapshot's wire times, so a reload doesn't reset them to `0:00`.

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

## Phase 2: Flow drawings

21. Ring labels, Orbital 2D and 3D: each ring's label sits in the middle of the widest angular
    gap clear of every spoke and every fix arc, the gap nearest the top on a tie
    (`findClearAngle` in `web/src/view/flow/orbital.ts`, shared by both), over a fixed angle at
    the top, where the first spoke runs.
22. Orbital 2D's layout keeps every spoke label inside the area and clear of the legend's box,
    choosing the largest radius that does, so the drawing fills more of the area (over a flat
    side margin for labels). The rings are drawn stronger, and each spoke marks every ring it has
    passed with a small dot in the ring's colour, as the mockup does.
23. Metro 2D's fix branches start at Code, beside their label, as the mockup draws them: a fix
    line has no track or node before Code, its label and `fix F1` end just left of its Code node,
    and its dashed branch, in the warning colour, leaves its source column on the column's left,
    turns above the fix row and drops into the Code node; sibling branches run side by side. The
    merge note (`3 findings → 2 fixes`) starts just right of its column, so no branch crosses it
    (over the mockup's centred note, which its own branches cross).
24. Trace 2D's time axis is a header row that sticks to the top of the waterfall while it
    scrolls; the Why card stretches to the Gates card's height.
25. Orbital 3D's task labels sit at least past the Lenses ring, hung from the side their angle
    faces (the 2D drawing's rule, moved to `web/src/view/flow/`), so labels of short spokes no
    longer pile round the core.
26. Metro 3D spreads its lanes so their offsets across the trunk, as the camera first sees
    them, are evenly spaced and distinct, and each line's label is pushed outward on its lane's
    side, so labels of near lines don't overlap.
27. The skyline gives each task group a lane of fixed depth, its lens and merge-pass rows packed
    as slivers inside it, and lowers the tallest block so one block hides at most about one lane;
    `merges held` shows once per hold, over the hold's latest-ending path block (over one per
    path task, which overlapped).
28. Layout checks live in each view's own tests; the screens spec keeps failing only on data
    drift. A generic screen-space label nudge is deferred, as the fixes above clear the
    overlaps the captures show.

## Phase 3: Flow's Live window

29. Flow's tool row gains a `Live · Session` switch, Live the default, kept in the browser's
    storage under `orbit.flowWindow` like the 2D/3D choice; clicks only, no key (over a new key:
    the doc names none). Session draws as before phase 3, its caps included.
30. Live is the last 30 minutes (`LIVE_WINDOW`, fixed) plus anything still open, and follows now
    on the 5-second clock Trace already uses, which ticks for every tab while Live.
31. Each task's age (`findTaskAge` in `web/src/view/flow/window.ts`): in flight when it has no
    `ended_at` or its stage is still open (held at Land, at Lenses or Merge pass: Flow's own
    stages, so a held task never folds away); recent when it ended inside the window; history
    when it ended before it. `ended_at` is the landing time (tasks keep no merged time). Recent
    work fades with age (`fadeByAge`: full at now, about 40% at the window's edge).
32. History folds into one summary per tab, `<n> landed earlier`, which opens the Landed card
    listing that tab's history tasks, on every tab (over Orbital only, as before).
33. The caps (15 spokes, 30 lines, 30 Trace tasks) stay in both modes as limits on what grows,
    applied after history folds (over dropping them: nothing else would bound a crowded window).
34. Trace 2D in Live: the axis spans the window; older work is one collapsed `earlier` row,
    first, opening the Landed card. In both modes groups sort by start time and landed groups
    start collapsed, a click opening them; Gates by landing lists the window's landings in Live
    with a `Show all` button listing every landing.
35. Metro 2D in Live orders lines by last activity, newest at the top (last activity is
    `ended_at`, else `started_at`; a task with neither counts as now; ties by newest task); a
    recent line fades; history leaves its row and is one `<n> landed earlier` stub row at the
    foot, opening the Landed card.
36. Orbital in Live places spokes by start time round the dial, newest at the top, angle in
    proportion to the start's age over the window, starts older than the window at the end of
    the dial, unstarted tasks just before the top, spokes kept a least gap apart; so a new task
    doesn't move the others. Landed spokes shorten and fade with age, and fold into the landed
    spoke when they leave the window. Session keeps even spacing.
37. Metro 3D's `x` is real time in both modes: a line leaves the trunk at `started_at` and
    rejoins it at `ended_at`, stations are markers along each line, and a `now` plane leads; an
    untimed line sits at now. In Live the axis spans the window.
38. In Live the 3D camera follows now on Metro and the skyline: each tick it keeps the `now`
    plane in view, until the user moves the camera, as the fit already holds once moved. The
    skyline's axis is Trace's, so it windows with it.
39. The screens fixture gains work that ended before the window, so the captures show the
    summaries.

Deferred: a key for the window switch; animation of lines sliding into the trunk.

## Phase 4: attaching docs for the planner

40. `SendMessage` gains an optional `attachments` list, each a `name`, a `media_type` and its
    `content` in base64, riding the existing WebSocket (over a new HTTP endpoint). Its `text` may
    be empty when it carries attachments. `MessageSent` gains `attachments`, each the stored
    `name`, `media_type` and `size` in bytes, never the content (over echoing content: it would
    fill the event log and replays). Both are additive and optional, so the protocol version
    stays (as phase 1 of the web redesign's additive fields did); an older backend drops them.
41. Kinds and limits, written once in `orbit.protocol.attachments` and kept in step by hand in
    the web app as `web/src/link/closes.ts` is with `orbit.web.closes`: text (`.md`, `.txt`,
    `.toml`, `.json`, `.yaml`, `.yml`; valid UTF-8 without NUL bytes) at most 5 MB; PDFs (content
    starting `%PDF-`) at most 20 MB and 100 pages; images (`.png`, `.jpg`, `.jpeg`, `.gif`,
    `.webp`, by their magic bytes) at most 5 MB; at most 5 files and 40 MB per message. The kind
    is decided by content, the extension having to agree. Frontends check names, sizes and counts
    before sending; the control plane checks everything again, PDF pages included.
42. Only the planner takes attachments: a `SendMessage` with attachments to another role is
    refused, `<Role> can't take attachments; only the planner reads them.` (over handing them to
    any role: tasks must stay self-contained). The web composer's attach button is disabled, with
    that reason as its tooltip, while it talks to another role.
43. The control plane refuses the whole message (`CommandRefused`, `invalid`) naming the first
    file at fault and why (`spec.docx: not a text file, PDF or image`, `big.pdf: over 100 pages`,
    `6 files: at most 5 per message`); nothing is stored then.
44. Accepted files are stored as they are in the workspace's `.orbit/uploads/`, one file each,
    under a stable name `<date>-<slug>.<ext>` (`2026-12-10-web-ui-fixes.md`, the date the UTC
    day it arrived, `-2`, `-3` … on a clash), written whole before the turn starts; a failed
    write refuses the message and removes what was written. The directory is excluded through
    the repository's `.git/info/exclude`, as orbit's verifier excludes its files (over editing
    the user's `.gitignore`). Nothing is committed, so coders' worktrees never see uploads.
45. The planner's turn names its attachments: the prompt opens with a note listing each stored
    path and kind (`Attached: .orbit/uploads/2026-12-10-web-ui-fixes.md (text)`); queued turns
    merged into one keep all their attachments. The planner reads them with its runtime's read
    tool, from the checkout it runs in; later phases re-read them by the same name.
46. The planner's instructions say to plan from attached docs as from a long prompt, at every
    depth, cite an upload by its path in the plan's record, and write every task to stand alone,
    since coders never see uploads.
47. Runtimes declare which kinds they read (`Capabilities.attachments`): Claude Code reads text,
    PDFs and images; Kiro text only until probed. For a runtime without PDFs, orbit stores the
    PDF's extracted text beside it (`<name>.pdf.txt`) and names that too; an image for such a
    runtime is refused, `Kiro can't read images.` PDF pages and text come from `pypdf`, a new
    dependency used only in External.
48. Uploads stay until removed by hand, and go when their workspace is removed with purge.
49. Web composer: a paperclip button beside Send and dropping files on the composer attach them;
    each shows as a chip above the text box, `name · size`, with a ✕ removing it; a file the
    composer refuses isn't attached and the refusal shows in the prompt's note; `enter` sends
    the text with the chips; the chips clear with the text once accepted, by the rule the text
    clears by. No key (over a key: none is needed for a button).
50. TUI: `@path` in the prompt attaches a file on the TUI's own machine (relative to its working
    directory, `~` expanded, `@"…"` for paths with spaces); `tab` while typing completes the
    path after `@` from local files and folders; a line above the prompt shows each attached
    file as `name · size` or its refusal; deleting the token removes it; on send the tokens are
    taken out of the text and the files sent in `attachments`. An `@` not followed by an
    existing file stays text. No attach key (over a key: the web's key table would have to
    match).
51. A sent message shows its attachments under it in both frontends' conversations, as chips on
    the web and a `📎 name · size` line in the TUI, from `MessageSent`, live and on replay.

Deferred: habitats' read-only copy of uploads for the planner's user (habitats aren't built);
probing which kinds Kiro's read tool takes; removing uploads from a frontend; checking the 40 MB
against a lowered `max_message_mb` before sending.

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

Phase 2, in landing order:

20. This section.
21. Orbital 2D: `findClearAngle` for ring labels, stronger rings and passed-ring dots.
22. Orbital 2D: a layout fitting spoke labels clear of the legend.
23. Metro 2D: fix branches from Code (`MetroLine.start`, `MetroBranch.lane`), the merge note
    to the right.
24. Trace 2D: the sticky axis header and the Why card's height.
25. Orbital 3D: ring labels by `findClearAngle`; task labels past the Lenses ring, anchored by
    `anchorLabel`.
26. Metro 3D: lanes spread by projected offset; labels pushed outward.
27. Skyline: lanes per group, a lower tallest block, one `merges held` per hold.
28. Recapture the Flow screens.

Phase 3, in landing order:

29. This section.
30. The window: `FlowWindow` (`"live" | "session"`), `orbit.flowWindow`, `findTaskAge`,
    `fadeByAge`, `LIVE_WINDOW`; `now` reaches every tab; the Landed card for every tab's history;
    Orbital's landed spoke folds history in Live.
31. Trace 2D in Live: the windowed axis, the `earlier` row, sorting, collapsed landed groups,
    `Show all`.
32. Metro 2D in Live: last-activity order, fading, the `landed earlier` stub.
33. Orbital in Live: spokes by start time, landed spokes shortening and fading.
34. Metro 3D: real-time `x`, station markers, the `now` plane.
35. The 3D camera following now in Live.
36. The fixture's earlier work; recapture the Flow screens.

Phase 4, in landing order:

37. This section.
38. The protocol: `Attachment`, `AttachedFile`, `SendMessage.attachments`,
    `MessageSent.attachments`, and `orbit.protocol.attachments` (kinds, limits, `sniff_kind`,
    `check_attachments`, wording); the schema and web types regenerated.
39. The backend: checking, storing in `.orbit/uploads/`, the excluded directory, the planner's
    prompt note and instructions, `Capabilities.attachments`, PDF text for runtimes without
    PDFs, `MessageSent` with the stored files.
40. Purge removes the workspace's uploads.
41. The web composer's attach button, drop and chips; chips on sent messages.
42. The TUI's `@path`, its completion and chips line; the attachments line on sent messages.
43. Close the plan: the tweaks doc's Features row, this record's `status: done`.

## Deferred

- Times in message headings and per-step durations: events and steps carry no times; a protocol
  change.
- Seeding clocks from the Snapshot's wire times, so a reload doesn't reset them to `0:00`.

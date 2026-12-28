---
type: concept
title: The web app's Flow view
description: The Flow view in the conversation's place, shown by alt+v or the top bar's Conversation · Flow switch, its tool row of the Orbital, Metro and Trace tabs, the All, Work, Review and Needs attention filter chips, the Live · Session switch, what each filter keeps, Live's window and each task's age in it, Orbital's rings, Prove among them and Scenarios while scenarios exist, spokes, agent dots and fix arcs with its landed spoke, its spokes by start time in Live, fading, and the Landed card any tab's summary of earlier work opens, Metro's map of stations, Prove among them and Scenarios while scenarios exist, lines, branches and capacity chips, its lines by last activity in Live, fading, over a landed earlier stub, Trace's gates by landing, Scen. among them while scenarios exist, the hidden scenarios stage and the scenario gate it reads, the sentence on why merges are held and its span waterfall, its keys 1/2/3, j/k and enter, the selection it shares with the task list and the conversation, the state kept across Snapshots, the empty state, the drawing dimmed while the link is down, and working the same read-only.
covers:
  - web/src/view/flow/filters.ts
  - web/src/view/flow/words.ts
  - web/src/view/flow/stages.ts
  - web/src/view/flow/scenarioGate.ts
  - web/src/view/flow/window.ts
  - web/src/view/flow/orbital.ts
  - web/src/view/flow/labels.ts
  - web/src/view/flow/area.ts
  - web/src/view/flow/metro.ts
  - web/src/view/flow/trace.ts
  - web/src/state/flow.ts
  - web/src/state/flow-view.ts
  - web/src/ui/flow/FlowView.tsx
  - web/src/ui/flow/OrbitalDrawing.tsx
  - web/src/ui/flow/LandedCard.tsx
  - web/src/ui/flow/MetroDrawing.tsx
  - web/src/ui/flow/TraceDrawing.tsx
  - web/src/ui/flow/areaSize.ts
  - web/src/control/flow-keys.ts
  - web/e2e/flow.spec.ts
---

# The web app's Flow view

Flow draws the session's tasks as they move through orbit, in the centre in place of the
conversation (see [the web redesign](../plans/00064-feature-web-redesign.md), decisions 23 and
65–68). It keeps the shell: the nav and the right panel stay as they are, and the
[banners](prompt.md) still show, under it.

## The switch

The top bar's segmented switch, `Conversation · Flow` (`fieldset.views`, labelled `View`, in
`web/src/ui/TopBar.tsx`), shows the view the centre shows pressed, each button its icon and label,
as the mockups draw them, its tooltip saying it with `alt+v`, `Flow (alt+v)`; the session's name
still shows whole at 1440px beside the pills (decisions 73 and 80, see
[the shell](shell.md#the-top-bar-and-the-panel-header)). A click shows its view; `alt+v` switches between them, anywhere no modal
or picker is open, viewing a session, but not while typing, so `alt+v` in the prompt switches
nothing. In Flow, the centre shows Flow's tool row and drawing in place of the conversation's tab
strip, timeline, working row and composer.

Showing Flow closes the [detail pane](detail-pane.md), whose inspector is about a conversation
entry. A held request's card, at the end of the timeline, can't be seen in Flow, so a
request held while Flow shows, or one whose card showed alone, is asked about in the
[approval modal](approvals.md) too.

## The tool row

The tool row (`FlowView` in `web/src/ui/flow/FlowView.tsx`) holds the tabs, the filter chips,
then, at its end, the switch between Live and Session:

- The tabs Orbital, Metro and Trace (`role="tablist"`, labelled `Flow tabs`), Metro the default,
  each tooltip naming its key, `Trace (3)`. Orbital draws its [rings and spokes](#orbital),
  Metro its [map](#metro) and Trace its [gates and waterfall](#trace).
- The filter chips All, Work, Review and Needs attention (`aria-pressed`, labelled `Filters`), All
  the default.
- The segmented `Live · Session` switch (`fieldset.flow-windows`, labelled `Window`), Live the
  default, worked by clicks alone, with no key; see [Live and Session](#live-and-session).

The drawing area is a region labelled `Flow` (`section.flow`), drawn as SVG. The app reads no
stored 2D or 3D choice: a browser that kept `orbit.flow3d` from before opens the same drawing, the
key left in its storage.

## Live and Session

Flow shows the work of the last 30 minutes and whatever is still open, Live, by default; a click
on the switch's `Session` shows the whole session, drawn as before the window came, with every
tab's caps (decisions 29–33 of [the web UI tweaks](../plans/00066-feature-web-ui-tweaks.md)). The
choice is the `window` of `Flow` (`FlowWindow` in `web/src/view/flow/window.ts`: `live` or
`session`), kept in the browser's storage under `orbit.flowWindow` (`FLOW_WINDOW_KEY`) by
`FlowControl.chooseWindow`, which dispatches `flowWindowChosen`; the app reads it as it starts
(`startFlow`), anything but `session` starting Live. Reconnecting keeps it, and choosing a window
closes the Landed card.

- **The window** is `LIVE_WINDOW`, 30 minutes, fixed, and follows now: while Live, every tab
  draws again on the 5-second clock Trace's waterfall runs on (`isFlowMoving` is true for every
  tab), and `drawFlow` builds Trace's and Orbital's drawings once per source and time, Orbital
  keeping its last drawing, the same object, while its spokes, in order, keep their words, angles
  and fades (`isSameOrbital`), so a session of only unstarted or folded work doesn't rebuild the
  SVG on an idle tick, while a started spoke turning or a landed one fading redraws it; Metro,
  likewise built once per source and time, keeps its last drawing while its items, in order, its
  lines' fade steps, its `history`'s count and its `leftOut` note stay the same (`isSameMetro`),
  so only a recent line stepping fainter or a task folding, even one past the line limit,
  redraws it, and a tick between fade steps rebuilds no SVG. In Session, Orbital and Metro draw
  once per source, with no clock (`isFlowMoving` reads the window and the drawing alone), and
  Trace moves while a span is open.
- **A task's age** (`findTaskAge(task, place, now)`): `in flight` while it has no `ended_at`, or
  its stage is still open, held at Land, at Lenses, at Merge pass or at Scenarios on Flow's own stages, so held
  work never folds away; `recent` once it ended within the window; `history` once it ended before
  it. `listHistory` lists the tasks that landed and are history; a failed task never joins it,
  however long ago it ended, and keeps its own spoke. A task has landed (`isLanded`) when it
  stands at Done, the one rule Orbital's outcomes read too. Every tab splits its tasks with
  `splitLive(tasks, window, now)`, its `history` and its `rest`, each in task order, nothing
  folding in Session, and fades recent work through `fadeInWindow`, given its own fader (Metro's
  stepped, Orbital's linear); the folded tasks are listed as `TitledTask`s, an id and a title,
  by `listTitles` in `web/src/view/tasks.ts`, as the waiting-to-merge card's lines are. `ended_at` is the landing time; times are read by `readTime`, which Trace
  uses too. Recent work fades with age (`fadeByAge`: 1 at now, down linearly to 0.4,
  `EDGE_FADE`, at the window's edge, and never fainter).
- **History folds** into one summary per tab, `3 landed earlier` (`wordLandedEarlier`), whose
  item keeps the id `landed`; selecting it and pressing `enter`, or clicking it, opens the
  [Landed card](#orbital) listing that tab's history (`listLandedCard`, for whichever tab shows).
  Orbital's [landed spoke](#orbital), Metro's [history stub](#metro) and Trace's
  [history row](#trace) are their summaries. Metro and Trace carry it as `history`, a
  `FlowHistory` (`buildHistory`: its `label` and its `tasks`), none when nothing folds.
- **The caps** (15 spokes, 30 lines, 30 Trace tasks) stay in both windows, applied after history
  folds. Metro's and Trace's note on the tasks a cap leaves out is their `leftOut`
  (`wordLeftOut`).

## Filters

`filterFlowTasks(tasks, filter, context, index)` in `web/src/view/flow/filters.ts` decides which
of the session's tasks a filter keeps, in their order, Review reading the reviews from the
session's review index (decision 68):

| Filter | Keeps |
|---|---|
| All | every task |
| Work | the tasks not yet landed: every one but those completed |
| Review | the tasks a review task reviewed that runs, or that reported findings; not a task never reviewed, nor one whose reviews ended clean |
| Needs attention | the tasks that failed (`error`), gave up, went unverified or are drafts waiting to be accepted; those completed and listed waiting to merge (`listWaitingToMerge`) while merges are held; those whose agent has a call held for approval; and those whose [scenario gate](#the-hidden-scenarios-stage) is `failing` |

Needs attention reads its `context` from the app's state (`findFlowContext` in
`web/src/state/flow-view.ts`): the work waiting to merge, the holds on merges, the agents with a call
held for approval, the task each running agent works on, from the agents pane, and the session's
scenarios.

Every tab builds from the same `FlowTasks` (`selectFlowTasks` in `filters.ts`): the session's
tasks, those the filter keeps, and the session's review index (`buildReviewIndex`), built once
and passed to the filter and the tab's builder, which build no index of their own. The app works
out the tasks Flow shows (`listFlowTasks`, from a `FlowSource` of the session's tasks rather than
its whole conversation) again only when the tasks, Flow's filter, the merge holds, the work
waiting to merge, the held requests, the session's scenarios or the agents' tasks change: `web/src/state/flow-view.ts`
remembers the last `FlowTasks` it built, and each tab's last drawing with the time it drew at
(Trace's, and Orbital's and Metro's while Live, built again when the time
moves, Orbital's and Metro's kept while they show the same), so
the drawing area, the Landed card and `j`/`k`'s order of one source share a single build. A transcript
event, or an agent opening a call or spending more, leaves the list and Flow's drawing as they
are: `FlowBox` in `web/src/app/App.tsx` keeps the agents' rows it had while `isSameFlowAgents`
says each agent still works on the same task.

## Orbital

Orbital draws the work as spokes around the plan (decisions 24, 25, 31, 71 and 72). Its view
model, `buildOrbital(tasks, context)` in `web/src/view/flow/orbital.ts`, is pure: from the
session's Flow tasks and the filter's context, it lays the drawing out in unit polar
coordinates, each point an angle in degrees clockwise from the top and a radius from 0 to 1, with
the `items` `j`/`k` step through, the spokes' ids clockwise from the top. `drawFlow` in
`web/src/state/flow-view.ts` builds it for the drawing area, and `orderFlow` reads that drawing's
`items` for `j`/`k`.

- **The core** reads `Plan` and the count of Work tasks the filter keeps, `3 tasks` (`count`):
  the spokes before any fold, so under All the review tasks kept are not counted.
- **Rings**: Code, Verify, Lenses, Prove and Merge pass, at fixed, evenly spaced radii outward
  (0.3 to 0.9 of the unit), Prove always drawn, empty for a review with no provers; the drawing's
  `rings` (`listOrbitalRings`). While the session has a scenario that isn't retired, a Scenarios
  ring joins outside Merge pass and the six radii are re-spaced evenly over the same 0.3 to 0.9,
  Merge pass then at 0.78; a session with no scenarios, or only retired ones, draws the five as
  before.
- **Spokes**: one per Work task the filter keeps (fixes included, review tasks drawing none),
  in Session evenly around in task order (`placeAround`), labelled `#7 token bucket`, a fix (`fixes` set, or filed from a
  finding) noted `fix` under its label. A spoke reaches the ring of the stage its task reached,
  by the rule Metro places its lines by (`placeTask` in `web/src/view/flow/stages.ts`, which both
  share): a queued task reaches no ring yet, ending at the core; running, Code; verifying, or
  waiting to merge, Verify; landed with lenses running or waiting, Lenses; landed with a prover
  running or waiting and no merge pass started, Prove; at or past its merge pass, Merge pass;
  held at the [Scenarios stage](#the-hidden-scenarios-stage), Scenarios; landed, the outer ring,
  Merge pass or, while scenarios exist, Scenarios. A spoke is marked failed at whichever ring its
  task failed, by the same rule (Metro's [table](#metro)): Code or Verify for a failed, given-up,
  unverified or cancelled task, Lenses for a landed task with a lens failed and no findings, Merge
  pass for one whose merge pass failed, Scenarios for one whose scenario gate is `failing`; a
  landed one is marked landed. The landed spoke reaches the outer ring too.
- **Live's dial** (decision 36): while [Live](#live-and-session), spokes sit by start time
  (`started_at`) round the dial, so a new task, starting at the top, doesn't move the others. A
  started spoke's angle is its start's age over the window of the way to the dial's end,
  `DIAL_END`, 330° (`clamp(age / LIVE_WINDOW, 0, 1) × DIAL_END`), so a start older than the window
  sits at the end; the landed spoke sits at the end, those starts just before it. Unstarted tasks
  sit counter-clockwise just before the top, the newest nearest it, `LEAST_GAP` (8°) apart, closer
  when many would reach past a quarter turn. The started spokes are kept `LEAST_GAP` apart, older
  ones pushed clockwise, never past the landed spoke or the unstarted ones (the gap narrowed evenly
  if even that can't fit them); spokes and `items` run clockwise from the top.
- **Fading**: each spoke carries a `fade`, from `fadeByAge`: 1 in flight and in Session, fainter as
  Live's recent work ages, down to about 40% at the window's edge. A recent landed spoke's length
  is scaled by its fade, never below half the Merge pass ring's radius (`LANDED_LEAST_SHARE`), so
  its node stays clear of the core; a recent failed one fades at its full length. A spoke's
  station marks shrink with its line: each point on it, its passed rings' dots (`listPasses`),
  an agent's dot and a fix arc's ends, sits at its ring's radius scaled by the spoke's shortening,
  the ring it reached at its node, so a shortened spoke's Merge pass dot and a fix's arc start at
  its node rather than out on the empty guide; a full-length spoke's sit on their rings. A
  spoke's group is drawn at its fade's opacity.
- **Agents**: a dot per running agent, labelled with its id, on the spoke of the task it works on
  at the ring that task reached, or, for a lens, prover or merge pass agent, on the spoke of the
  task it reviews at Lenses, Prove or Merge pass; a prover (origin `prove`) is never drawn at
  Lenses.
- **Arcs**: a fix filed from a reviewed task's finding (`findIndexedFiledFrom`) draws an arc from
  that task's spoke at Merge pass to its own at Code, carrying the fix's task id (`fix`). A fix
  whose reviewed task the filter drops has no arc.
- **The landed spoke**: with more than 15 spokes (`MAX_SPOKES`), the landed tasks fold into one
  spoke, at the top in Session and at the dial's end in Live, `10 landed` (its item id `landed`, `LANDED_SPOKE`), the rest keeping theirs;
  with 15 or fewer, or none landed, nothing folds. While [Live](#live-and-session), the landed tasks
  whose work is history fold into it too (failed ones keep their spokes), whatever their count, and it reads `3 landed earlier`
  (its label `landed-earlier` rather than `landed`);
  the cap then applies to the rest. An arc with one end folded runs from or to the landed spoke;
  one with both ends folded, a landed fix of a landed task, draws nothing.

`OrbitalDrawing` in `web/src/ui/flow/OrbitalDrawing.tsx` draws it as an SVG (`img`, labelled
`Orbital`) scaled to the drawing area's size and redrawn when it's resized (`useAreaSize`). Its
centre and unit radius come from `layOrbitalArea(size, spokes, legend)` in
`web/src/view/flow/orbital.ts` (decision 22), pure, sizes and boxes in pixels (`AreaSize` and
`ViewBox` in `web/src/view/flow/area.ts`, which Metro's drawing reads its size with too): it estimates each spoke label's box from its
anchor and its cut text (`cutText` in `web/src/view/wording.ts`, counting code points, so an
emoji counts as one, to `ORBITAL_LABEL_CHARS`, 22), about 7px a character (`FLAT_LABEL_FONT`, which Metro's
line labels share; every Flow label's cut length, font and width estimate, `measureLabelWidth`,
is declared once in `web/src/view/flow/labels.ts`, a leaf module `imports.test.ts` keeps free of
relative imports, beside a check that no two flow modules export the same name) and 12px high, plus 14px for a note, and takes the
largest unit, not below 80px, at which the spokes' guides and every label box lie inside the area
and every label box keeps clear of the legend's box (`findLegendBox`, 290px wide at the bottom
left); the centre stays in the middle unless moving it up, down or sideways lets the drawing grow,
and an area too small even for 80px centres the drawing at it. The candidate centres at a unit,
each distinct stop across against each down, are tried nearest the middle first, the first across
and then down among those equally near, and the first clear one is taken, so where the middle is
clear it is the only one checked; none is tried when the guides and labels can't fit the area
across or down at all. Each is checked against the label and guide boxes measured once at the
origin, summing their edges with the centre rather than building moved boxes, and the drawing memoises the layout on the area's width and height and the spokes, so
choosing another spoke with j/k doesn't lay it out again; thirty open spokes still fit. Where each spoke's label and note
are drawn comes from the same module, `placeSpokeLabel(spoke, scale)`: the label's point 14px past
its guide, its text's baseline 4px under it and its note's 18px, and its anchor, so the drawing and
the boxes the fit estimates can't drift apart. The
rings are dashed circles in their role colours (`--role-2` Code, `--role-3` Verify, `--role-4`
Lenses, `--role-5` Prove, `--role-1` Merge pass, `--role-6` Scenarios), drawn strongly enough to read at a glance. Every ring's label sits
along its ring, centred at the same angle, the model's `ringLabelAngle`: the middle of the widest
angular gap clear of every spoke, by 8° (`SPOKE_MARGIN`) either side, and of every fix arc, the
shorter way between its ends (`findClearAngle` in `web/src/view/flow/orbital.ts`, 0° at the top,
clockwise); on a tie the gap nearest the top wins, then the smaller angle, and with no spokes, or
no gap clear, the labels sit at the top. A label on the lower half is turned to read upright. Each
label's width counts too (`fitRingLabels`): it's estimated from its characters at the label
font's per-character width (`measureRingLabel`, 0.8em of 11px each, `RING_LABEL_FONT` in
`web/src/view/flow/labels.ts`), padded by 4px either end,
and turned into degrees at its ring's radius for the drawing's unit; a ring's label is drawn only
when that half-width keeps clear of every spoke and fix arc, so where no gap is wide enough, as
with many spokes on a small drawing, the labels that don't fit are left out and the legend alone
names their rings. The core glows softly and stands still, under `prefers-reduced-motion` as
ever. Each spoke runs a faint guide out past the outer ring and a line in its stage's colour from
the core to the ring it reached, `--error` when it failed and `--ok` once landed, with a small dot
in each ring's colour where it passes that ring, up to the ring it reached; its label sits past
the outer ring, cut with an ellipsis, the whole in the spoke's `<title>` tooltip. Fix arcs are dashed amber (`--warn`), sweeping round the core with an
arrow at the fix, each keyed by its fix's task id (`data-fix`). A legend at the foot says `Spoke = task · ring = stage · dot = agent`, the
colours of the rings drawn, a row each, and the dashed arc's meaning; with the Scenarios ring it's a
row taller (`placeLegend` and `findLegendBox(height, ringCount)`, whose ring count has no default, so the drawn legend and the box the layout keeps clear of always count the rings drawn), and the layout keeps the labels clear of it. The selected item's spoke is emphasised
(`aria-current`), and a click on a spoke selects its task, as `j`/`k` do.

Selecting the landed spoke, with `j`/`k`, marks it alone, the task list marking no row; `enter`
on it, or a click on it, shows the Landed card (`LandedCard` in `web/src/ui/flow/LandedCard.tsx`,
a region labelled `Landed`) at the top of the right panel, showing the panel if `ctrl+b` hid it,
listing the folded tasks by id and title (`listLandedCard` in `web/src/state/flow-view.ts`, reading
the `folded` of the Orbital drawing `drawFlow` last drew, at the time it drew at), worked out again when the tasks or the agents' tasks change, not on each agent's call or spend. A click on
one selects it, highlighting it in the task list, and closes the card; selecting anything else,
in Flow or the task list, moving the task list's highlight, another filter or another tab closes
it too, and it stays closed when the highlight or the filter comes back.

## Metro

Metro draws the work as a metro map (decisions 24, 25, 32, 69 and 72, and 35 of
[the web UI tweaks](../plans/00066-feature-web-ui-tweaks.md)). Its view model,
`buildMetro(tasks, context, window, now)` in `web/src/view/flow/metro.ts`, is pure: from the
session's Flow tasks and the filter's context, in Flow's window at `now`, it lays the map out in
abstract units, a column per station and a row per line (`rows` counts the lines), with the
`items` `j`/`k` step through, the lines' task ids top to bottom, then `landed` for the history stub,
if there is one. It places every mark by its station's column, the notes and chips included, so the
drawing repeats no column of its own. `drawFlow` in `web/src/state/flow-view.ts` builds it for the drawing area, and `orderFlow`
reads that map's `items` for `j`/`k`.

- **Stations**: Draft, Code, Checks, Land, Lenses, Prove, Merge pass and Done, a column each,
  Prove always drawn; the map's `stations` (`listMetroStations`). While the session has a
  scenario that isn't retired, a Scenarios column stands between Merge pass and Done; a session
  with no scenarios, or only retired ones, draws the eight as before.
- **Lines**: one per Work task the filter keeps (fixes included, review tasks drawing none). In
  Session, in task order, as the task list orders them, so a fix comes after the task it fixes;
  at most the latest 30 (`MAX_METRO_LINES`), as Trace keeps its latest 30. In Live, the tasks that landed before the window (`listHistory`) leave their
  rows and fold into the history stub, and the rest run by last activity, the latest at the top: a task's
  `ended_at`, else its `started_at`, a task with neither, as a queued one, counting as now, and
  on a tie the newer task first; the cap keeps the 30 at the top. Each line carries its `fade`:
  for Live's recent work `stepFadeByAge`, one of 12 even fades (`FADE_STEPS`) from 1 down to
  `EDGE_FADE` (1, 0.945, … 0.455, 0.4), a step fainter for each whole 2.5 minutes (`FADE_STEP`) the
  task had ended by the clock snapped down to a multiple of that (`findFadeStepStart`), full if it
  ended after or within the step, and `EDGE_FADE` through the window's last 2.5 minutes, as faint
  as Orbital's `fadeByAge` at the edge; every line
  reads the same snapped clock, so all of them step on the same tick, at most once per 2.5
  minutes however many lines there are; 1 for work in flight and in Session.
  Past that, the map's `leftOut` note says how many are left out, `2 earlier tasks aren't shown;
  Metro keeps the latest 30.`, over the map, and a fix of a task left out has no branch. Each carries
  its task's id and title, the station it reached and how (`placeTask` in
  `web/src/view/flow/stages.ts`, the rule Orbital's spokes share):

  | Task | Stands |
  |---|---|
  | a draft, waiting to be accepted | at Draft, drafted: a hollow node in its line's colour |
  | queued | at Draft, here now |
  | running | at Code, here now |
  | verifying | at Checks, here now |
  | failed, gave up, unverified or cancelled | failed, a red `!` at Code if it ended before `verify_started_at`, else at Checks, its `reason` under it |
  | completed and waiting to merge | held at Land |
  | landed with lenses running or waiting | at Lenses, here now |
  | landed with its lenses ended, a prover running or waiting and its merge pass not started (none, or queued) | at Prove, here now |
  | landed with a lens failed, none running or waiting, no findings and no merge pass | failed at Lenses, the failed lens task's `reason` under it, else `lens failed` |
  | landed with its merge pass failed | failed at Merge pass, the merge pass task's `reason` under it, else `merge pass failed` |
  | landed with findings and its merge pass not done, queued or not, even with a lens failed | at Merge pass, here now |
  | landed with no review, a clean review, or its merge pass done, even with a lens failed, and a scenario it needs waiting | at Scenarios, here now |
  | the same, and a scenario it needs failing or disputed | failed at Scenarios, `scenario failing` under it |
  | the same, and every scenario it needs passing, or none needing it | at Done, passed |

  A line is solid up to its station and dotted beyond. A reviewed line carries its strip's lens
  letters under Lenses, `F B T L S P`, and, starting just right of Merge pass, so no branch
  crosses it, `2 findings → 2 fixes` when its review reported findings. A failure's reason sits beside those notes, or on a tier of its own below
  them when one shares its column (`tier`, `below` for a failure at Lenses, or at Merge pass with
  findings), so no two notes share a place. Rows sit far enough apart, even on a packed map, that
  a reason on the lower tier stays clear of the next row's nodes.
- **Branches**: a fix filed from a reviewed task's finding (`findIndexedFiledFrom`) branches,
  dashed, from that task's Merge pass, labelled with its findings, `fix F1`, or `fix F1, F2` for
  a fix filed from several, even when it also has `fixes` set; any other fix (`fixes` set)
  branches from its fixed task's Checks, labelled `fix of checks`. A fix whose
  source line the filter drops has no branch. A fix with a branch starts at Code (its line's
  `start`, 0 for any other line): it has no track or node before Code, a queued fix's reached
  node shows at Code (its line's `reached`, the station's column but at least `start`, while
  `column` stays at Draft), and its label and branch label, in the warning colour, end just left of its
  Code node, one above the line and one below. Its branch, dashed in the warning colour, leaves
  its source column on the column's left, turns above the fix row, midway between the row above's
  lowest note and the fix row's ring, and drops into the Code node's top, its corners rounded
  (`routeBranch` in `metro.ts`). In Live a fix, active later than its source, usually runs above
  it, so its branch rises: up from above the source's node, turning below the fix row, midway
  between the fix row's lowest note and the next row's ring, and up into the Code node's foot.
  Branches at one column run side by side, 6px apart (`lane`), whichever line they leave: a
  branch's lane is one outside the outermost lane of the branches whose verticals, from source
  row to turn, run past its turn, so a branch turning across another's vertical runs outside it
  without crossing it, even when overlaps chain (falling branches placed from the latest-turning
  up, rising ones from the earliest-turning down); a branch crossing none, as one leaving the row
  where another's vertical ends does, takes the column's first lane, nearest the column.
- **Capacity chips**: `checks busy` while any task verifies, else `checks free`, under Checks;
  `2 reviews running`, the review tasks running or verifying, under Lenses.

`MetroDrawing` in `web/src/ui/flow/MetroDrawing.tsx` draws the map as an SVG (`img`, labelled
`Metro`) scaled to the drawing area's size, and redraws it when the area is resized (a
`ResizeObserver`); it grows taller and scrolls when its lines need more room. Its colours come
from the CSS variables: each line a stable per-task role hue (`--role-1` to `--role-6`), a failed
one `--error`, a held one `--warn`. Each line's label, `#7 token bucket`, is cut with an ellipsis
to its space, the three columns a line starting at Draft may span, or the room left of a fix's
Code node for a branching fix, the whole in the line's `<title>` tooltip. Each line's group is
drawn at its `fade` as its opacity, so Live's recent work fades with age. The selected task's
line is emphasised (`aria-current`), and a click on a line or one of its station nodes selects
its task, as `j`/`k` do. In Live, the stub of its `history` (the tasks that landed before the
window, for the Landed card, and its label) is a muted row at the foot below the
lines, `3 landed earlier` ending before a short track into Done; `j`/`k` reach it last, and
selecting it, `enter` or a click opens the [Landed card](#orbital), as Orbital's landed spoke
does. Session draws no stub.

## Trace

Trace draws what each landed task passed, why merges are held, and when the work ran (decisions
22, 24, 25, 33, 70 and 72, and 34 of [the web UI tweaks](../plans/00066-feature-web-ui-tweaks.md)).
Its view model, `buildTrace(tasks, context, now, window)` in `web/src/view/flow/trace.ts`, is
pure: from the session's Flow tasks, the filter's context, the time now and the
[window](#live-and-session) it builds three parts, and the `items` `j`/`k` step through. `drawFlow`
in `web/src/state/flow-view.ts` builds it with the clock's time and Flow's window; `j`/`k` take the
same order from the Trace last drawn, as its `items` read no clock.

- **Gates by landing**: one row per Work task the filter keeps that has a `commit`, newest landing
  first (by `ended_at`, a later task first without one), with its id and its commit's first seven
  characters, then a cell per gate: Checks, passed, failed, running or pending by the task's
  status; F, B, T, L, S and P, each lens's square of its [lens strip](task-list.md), clean, finding,
  blocking, running, waiting or failed, or none when that lens didn't review it; Prove, the
  provers' square, passed once done, or `Provers: none` when no prover reviewed it; and Merge, the
  merge pass's, passed once done, or `Merge pass: none`; and, while the session has a scenario
  that isn't retired, Scen., the task's [scenario gate](#the-hidden-scenarios-stage): passed,
  failed, waiting, or `Scenarios: none` when no scenario needs the task. The card's `columns`
  (`GATE_COLUMNS`, with `Scen.` after Merge while scenarios exist) head the cells.
  While Live, the card lists only the landings inside the window (`windowGates`: those whose work
  isn't history), with a `Show all` button under the list switching to every landing, and `Show
  window` back; the choice resets when the window switch changes. Session lists every landing.
- **Why merges are held**: absent while nothing holds merges; else one sentence naming each hold's
  set and reason and the completed tasks listed waiting to merge (`listWaitingToMerge`), so a
  running or verifying task listed waiting isn't named, `Merges are held by stress: stress failed.
  Waiting to merge: #8, #14.`
- **The waterfall**: for each of those tasks with a `started_at`, by when it started (a stable
  sort, so equal starts keep task order), a group: its own
  span, from `started_at` to `ended_at`, or to now while it runs, with its `verify` span under it
  when `verify_started_at` is set; then, when its review tasks started, a `review of #7` group,
  from their earliest start to their latest end, or to now while one runs, noted `6 lenses · 2
  findings`, counting neither the provers nor the merge pass as lenses, each lens task and prover
  under it labelled by its role (`prover`) and the merge pass as `merge pass`, each
  noted with its findings, `F1 blocking`; a review group always comes right after its task's. A fix, being a Work task, is a group of its own, noted
  `fix of #7`. Each span carries its task's total tokens, a review's the sum of its tasks'. Each group first shows as its task's age says (`showByAge`): open while in
  flight, collapsed once it landed, recent or history; a click on its caret records the user's
  choice for that group, kept while the drawing lives, and `listCollapsed(groups, choices)` gives
  the groups collapsed. The axis runs from the earliest start, or in Live from the window's edge,
  `now − LIVE_WINDOW`, every span clipped to start there, to now, or to the latest span's start or end when the
  control plane's clock runs ahead of the browser's, so it's never inverted and every span fits, with ticks at round minutes, as
  many as six: steps of 1 minute to a day, then of as many whole days as keep them to six,
  counted on the clock of the time zone the ticks are worded in, so hour steps fall on its round
  hours and day steps on its midnights, across a change of clocks too; a time the change
  skips ticks once the clock has jumped past it, so a day whose midnight is skipped ticks at its
  first instant, `Sep 6 01:00` in Santiago. Each
  tick is worded in the view, `10:40` under a day's step and `Dec 10 00:00`, with its date, from
  a day's, in the time zone `buildTrace` is given, the browser's by default. The spans of the completed tasks listed waiting to merge and of open fixes filed for blocking findings
  are marked as the path to the hold lifting. Tasks with no `started_at` are left out, and those
  that ran without times, from before the upgrade, are counted: `2 earlier tasks have no times
  and aren't shown.`; queued tasks (`draft`, `pending`) aren't counted, as they will get times.
  The waterfall keeps the latest 30 of those tasks with times (`MAX_TRACE_TASKS`), in task
  order, each with its verify and review, so redrawing it each tick stays cheap however long the
  session runs and the axis starts at the earliest span it keeps; the earlier ones are counted
  in a note, `2 earlier tasks aren't shown; the waterfall keeps the latest 30.`, and drop out of
  the `items` too. The gates keep a row for every landed task. While Live, the tasks that landed and
  whose work is history (`listHistory`, as Orbital folds them) leave the waterfall, its cap and its untimed note before any of that, and are one
  history row (`history`), `1 landed earlier`, first, with no bar and no caret; its item is
  `landed`, first in the `items`, and selecting it opens the Landed card listing those tasks, as
  Orbital's landed spoke does; a failed task keeps its own group however long ago it ended.
  Session keeps every task's groups.
  The waterfall draws no hidden-scenario spans: a scenario shows in Trace only in the Gates
  card's Scen. column, since the protocol carries no times for a scenario's run (`ScenarioChanged`
  and the Snapshot's `scenarios` carry its state, never when it ran), a hidden set's output being
  kept from events and spans (decision 27 of
  [hidden scenarios](../plans/00112-feature-hidden-scenarios.md)).
  The ETA chips wait for their feature.

`TraceDrawing` in `web/src/ui/flow/TraceDrawing.tsx` draws the Gates card, a grid of coloured
cells with its legend, each cell's tooltip naming its gate and look (`Security: blocking`), a
Scen. cell's naming each scenario needing the task on a line of its own, `S3 failing: Refunds
settle`, the only place Flow draws a scenario's title (no sentence nor title is drawn on a spoke or
line), the
Why card beside it while merges are held, stretched to the Gates card's height, and the
waterfall card below: the time axis's ticks as a header row (`.trace-axis`) that sticks to the
top of Trace's scroll while the rows pass under it, then a label per row, cut with an ellipsis and
whole in its tooltip, beside an SVG of bars on the time axis, the bars and ticks scaled to the
width of the axis's cell and redrawn when it's resized (`useAreaSize` in
`web/src/ui/flow/areaSize.ts`, which Metro shares). A browser test in `web/e2e/flow.spec.ts` holds the bars' SVG and the
axis's SVG to that cell's width and the `now` tick inside it, as jsdom measures nothing. Each group's caret closes and opens its rows without selecting its task. The history row's label comes first and its lane is left empty. Bar
colours come from the CSS variables, code `--role-2`, checks `--role-3`, review `--role-4`, the
path's outlined in `--warn`. The selected task's rows are marked, and a click on a row or a bar
selects its task. While a span the waterfall draws is open (the Trace's `motion` is
`running`), it runs on to now, `FlowBox` in `web/src/app/App.tsx` reading the clock again every
five seconds (`useClockedDrawing` in `web/src/ui/ticking.ts`); `isFlowMoving` in
`web/src/state/flow-view.ts` reads it from the drawn Trace's `motion`, without the clock or a second
build, so a task
the filter drops, a task that isn't Work, or one older than the waterfall keeps, left without an
`ended_at`, doesn't keep the clock ticking.

## The hidden scenarios stage

Flow draws the [hidden scenarios](../verification/scenarios.md) the session keeps (from the
Snapshot's `scenarios` and each `ScenarioChanged`, see [the panels](panels.md#scenarios)) as a
stage after Merge pass (decision 39 of [hidden scenarios](../plans/00112-feature-hidden-scenarios.md)).
A task's scenario gate comes from the scenarios that aren't retired whose `needs` include the
task, drafts among them, since an unapproved scenario still runs and its result shows (decision 7).
`buildScenarioIndex(scenarios)` in `web/src/view/flow/scenarioGate.ts` works them all out at once, a
`ScenarioIndex` holding whether any scenario isn't retired (`shown`) and, per task id, its scenarios
in the list's order and its gate; `findTaskScenarios(index, taskId)` looks a task up, a task no
scenario needs getting none and the gate `none`. `drawFlow` builds the index once per `scenarios`
array (`keepScenarioIndex` in `web/src/state/flow-view.ts`, reused while the same array is drawn,
Live's ticks included) and hands it to every tab in `FlowContext.scenarios`, so a draw looks each
task up rather than scanning the scenarios for it:

| Scenarios needing the task | Gate |
|---|---|
| none | `none` |
| any failing or disputed | `failing` |
| all passing | `passing` |
| otherwise, any waiting | `waiting` |

`placeTask` reads it: a task that would stand at Done stands at Scenarios, here, while its gate is
`waiting`, and failed there, while it's `failing`; `passing` and `none` reach Done. Nothing else is
placed by it. A task at Scenarios is still open, so it never folds into Live's history while it
waits, and a failed one never does. The stage is drawn, as Metro's column, Orbital's ring and
Trace's Scen. gate, only while the session has a scenario that isn't retired (the index's `shown`),
so a session with none, or only retired ones, draws every tab as before.

## Keys

Flow is in the conversation's place, and its keys act whenever it shows, before the task list's
and the agents pane's, but not while typing (`FlowControl` in `web/src/control/flow-keys.ts`; see
[Which pane takes a key](keys.md#which-pane-takes-a-key)):

- `1`, `2` and `3` show Orbital, Metro and Trace.
- `j` and `k` step the selection through the shown tab's items, in the order the tab gives
  (`orderFlow` in `web/src/state/flow-view.ts`): on Metro its map's lines, top to bottom, then, in
  Live, its history stub; on Trace, in Live,
  its [history row](#trace) first, then the waterfall's tasks, top to bottom, each once; on Orbital its spokes, clockwise from the top,
  the landed spoke included.
  With nothing selected, either selects the first.
- `enter` shows the selected task in the right panel, as [Selection](#selection) says, or, on
  Orbital's landed spoke, Metro's [history stub](#metro) or Trace's [history row](#trace), the
  [Landed card](#orbital).

While Flow shows, the conversation's, the detail pane's, the prompt's and the tabs' keys aren't
bound, since none of them shows.

## Selection

Flow, the task list and the conversation share the selection (decision 67):

- Flow's selection is the task list's highlight, while it's on a task: the highlight is the one
  owner of the selected task, and `findFlowSelection` in `web/src/state/app.ts` reads it. So
  showing Flow takes the list's highlight as its selection, and moving the highlight in the list,
  as `j`/`k` on a held list do, moves Flow's selection and the task its `j`/`k` step
  from. A tab with rows of its own moves the highlight onto one, as for the list; Checks, which
  has no task list, leaves it, and Flow's selection, where it was.
- Selecting a task in Flow, with `j`/`k` or a click, highlights its row in the
  [task list](task-list.md), switching the right panel to the tab holding it, Work or Reviews,
  and widening the list to every lane if the lane it's narrowed to leaves the task out; the list
  shows that highlight while Flow shows, keeping its row in view, without being held.
  `findMarkedTaskRow` decides the row the list marks: its highlight while a click holds it, else
  Flow's selection while Flow shows, else none.
- `enter` shows the right panel, if `ctrl+b` hid it, and holds the task list on the selected
  task's row, as a click on it does.
- Going back to the conversation marks the selected task's header entry, its latest, in the tab
  shown, when the tab shows one, as a click on it would.

## State

The centre's view (`conversation` or `flow`), Flow's tab (`orbital`, `metro` or `trace`), its
filter (`all`, `work`, `review` or `attention`), its `window` (`live` or `session`) and the shown
tab's summary of earlier work, Orbital's landed spoke, if chosen (`fold`: `selected`, or `open`
with its Landed card; `isFoldChosen`, on any tab), cleared whenever the task list's highlight
or the filter moves (`leaveFold`) and whenever another tab or window shows, live in the app's reducer, in the `flow` field
of `web/src/state/app.ts` (`Flow` in `web/src/state/flow.ts`); the selected task is the task
list's highlight, in its `taskList` field. A new Snapshot keeps them, and the highlight on a task
it still lists (`keepTaskList` in `web/src/state/taskList.ts`), dropping it otherwise.

## Empty, disconnected and read-only

- With no tasks in the session, the drawing area says `No tasks yet. Ask the planner for some.`.
- While the link is down, the drawing keeps its last state, dimmed and `aria-busy`, and undims on
  reconnect (`findFlowLook`), the banners saying the link is down as ever (see
  [Connecting the web app](connection.md)).
- Flow sends no commands, so it works the same on a session viewed
  [read-only](read-only.md).

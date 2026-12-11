---
type: concept
title: The web app's Flow view
description: The Flow view in the conversation's place, shown by alt+v or the top bar's Conversation · Flow switch, its tool row of the Orbital, Metro and Trace tabs, the All, Work, Review and Needs attention filter chips, the 2D · 3D switch and the Live · Session switch, what each filter keeps, 2D and 3D with v, the choice kept, Live's window and each task's age in it, WebGL missing or lost and reduced motion, Orbital's orrery, Metro's time tunnel and Trace's skyline in 3D, Orbital's rings, spokes, agent dots and fix arcs with its landed spoke, its spokes by start time in Live, fading, and the Landed card any tab's summary of earlier work opens, Metro's map of stations, lines, branches and capacity chips, its lines by last activity in Live, fading, over a landed earlier stub, Trace's gates by landing, the sentence on why merges are held and its span waterfall, its keys 1/2/3, j/k, enter and v, the selection it shares with the task list and the conversation, the state kept across Snapshots, the empty state, the drawing dimmed while the link is down, and working the same read-only.
covers:
  - web/src/view/flow/filters.ts
  - web/src/view/flow/words.ts
  - web/src/view/flow/stages.ts
  - web/src/view/flow/window.ts
  - web/src/view/flow/orbital.ts
  - web/src/view/flow/orbital3d.ts
  - web/src/view/flow/labels.ts
  - web/src/view/flow/metro.ts
  - web/src/view/flow/metro3d.ts
  - web/src/view/flow/trace.ts
  - web/src/view/flow/trace3d.ts
  - web/src/view/flow/framing.ts
  - web/src/view/flow/space3d.ts
  - web/src/view/flow/summary3d.ts
  - web/src/state/flow.ts
  - web/src/state/flow-view.ts
  - web/src/ui/flow/FlowView.tsx
  - web/src/ui/flow/OrbitalDrawing.tsx
  - web/src/ui/flow/LandedCard.tsx
  - web/src/ui/flow/MetroDrawing.tsx
  - web/src/ui/flow/TraceDrawing.tsx
  - web/src/ui/flow/areaSize.ts
  - web/src/ui/flow/three/*.ts
  - web/src/ui/flow/three/*.tsx
  - web/src/link/webgl.ts
  - web/src/link/frames.ts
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
entry, and selects Flow in place of the conversation or the prompt, a window of the sidebar
staying selected. A held request's card, at the end of the timeline, can't be seen in Flow, so a
request held while Flow shows, or one whose card showed alone, is asked about in the
[approval modal](approvals.md) too.

## The tool row

The tool row (`FlowView` in `web/src/ui/flow/FlowView.tsx`) holds the tabs, the filter chips,
then, at its end, the switch between 2D and 3D and the switch between Live and Session:

- The tabs Orbital, Metro and Trace (`role="tablist"`, labelled `Flow tabs`), Metro the default,
  each tooltip naming its key, `Trace (3)`. Orbital draws its [rings and spokes](#orbital),
  Metro its [map](#metro) and Trace its [gates and waterfall](#trace).
- The filter chips All, Work, Review and Needs attention (`aria-pressed`, labelled `Filters`), All
  the default.
- The segmented `2D · 3D` switch (`fieldset.flow-dimensions`, labelled `Drawing`), 2D the default,
  each tooltip naming `v`, `3D (v)`; see [2D and 3D](#2d-and-3d).
- The segmented `Live · Session` switch (`fieldset.flow-windows`, labelled `Window`), Live the
  default, worked by clicks alone, with no key; see [Live and Session](#live-and-session).

The drawing area is a region labelled `Flow` (`section.flow`).

## 2D and 3D

Flow draws in 2D, as SVG, by default; `v` while Flow is selected, not while typing, or a click on
the switch's `3D`, draws it in 3D with Three.js, and `v` or `2D` again goes back (decisions 25–28
and 74–78 of [the web redesign](../plans/00064-feature-web-redesign.md)). The choice lives in the
reducer, the `dimension` of `Flow` in `web/src/state/flow.ts`, and is kept in the browser's
storage under `orbit.flow3d` (`FLOW_3D_KEY`) through the `Preferences` port, written by
`FlowControl.chooseDimension`; the app reads it as it starts (`startFlow`), so a reload with `3d`
kept opens Metro in 3D. Reconnecting keeps it. Orbital draws in 3D as its
[orrery](#orbital-in-3d), Metro as its [time tunnel](#metro-in-3d) and Trace as its
[skyline](#trace-in-3d).

- **Without WebGL** (`checkWebGL` in `web/src/link/webgl.ts`, asking a canvas for a `webgl2` or
  `webgl` context as the app starts), the `3D` button is disabled with the tooltip
  `3D needs WebGL`, `v` isn't bound, and a kept `3d` shows 2D, the choice left in storage.
- **WebGL lost** mid-session (`webglcontextlost` on the canvas): the tab drops to 2D and a warning
  toast says `3D stopped: the browser lost WebGL.`, the choice kept in storage untouched, so the
  next visit tries 3D again. Three.js failing to load, or its renderer failing to start, falls
  back the same way.
- **Reduced motion** (`prefers-reduced-motion: reduce`, through the `Media` port): the scene
  doesn't turn, Orbital's agent dots don't pulse, and flying to an item jumps there at once.
- **Lazy loading**: Three.js is pinned in `web/package.json` (`three`, with `@types/three`) and
  imported only through `loadThreeKit` in `web/src/ui/flow/three/load.ts`, a dynamic `import()`
  of `kit.ts` made once however often 3D is switched on, and made again on the next try after it
  fails, so a dropped connection doesn't keep 3D off until a reload; Vite puts it in a chunk of
  its own that the first page load doesn't fetch.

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
  SVG or the 3D stage on an idle tick, while a started spoke turning or a landed one fading
  redraws it; Metro, likewise
  built once per source and time, keeps its last drawing while its items, in order, its
  lines' fade steps, its `history`'s count, its `leftOut` note and, in 3D only, its axis's step
  (`axisEnd`, see [Metro in 3D](#metro-in-3d)) stay the same (`isSameMetro`), so only a recent
  line stepping fainter, a task folding, even one past the line limit, or in 3D the axis moving
  on a step redraws it; a tick between steps rebuilds neither the SVG nor the 3D scene, and the
  2D SVG, which draws no axis, ignores the axis's steps. In Session, Orbital draws once per
  source, Metro in 2D likewise, with no clock, while in 3D it still ticks and redraws as its
  axis moves on a step (`isFlowMoving` and `drawMetro` read Flow's `dimension`), and Trace moves
  while a span is open.
- **A task's age** (`findTaskAge(task, place, now)`): `in flight` while it has no `ended_at`, or
  its stage is still open, held at Land, at Lenses or at Merge pass on Flow's own stages, so held
  work never folds away; `recent` once it ended within the window; `history` once it ended before
  it. `listHistory` lists the tasks that landed and are history; a failed task never joins it,
  however long ago it ended, and keeps its own spoke. A task has landed (`isLanded`) when it
  stands at Done, the one rule Orbital's outcomes read too. Every tab splits its tasks with
  `splitLive(tasks, window, now)`, its `history` and its `rest`, each in task order, nothing
  folding in Session, and fades recent work through `fadeInWindow`, given its own fader (Metro's
  stepped, Orbital's linear); the folded tasks are listed as `FlowTaskRef`s, an id and a title,
  by `listTitles` in `web/src/view/tasks.ts`, as the waiting-to-merge card's lines are. `ended_at` is the landing time; times are read by `readTime`, which Trace
  uses too. Recent work fades with age (`fadeByAge`: 1 at now, down linearly to 0.4,
  `EDGE_FADE`, at the window's edge, and never fainter).
- **History folds** into one summary per tab, `3 landed earlier` (`wordLandedEarlier`), whose
  item keeps the id `landed`; selecting it and pressing `enter`, or clicking it, opens the
  [Landed card](#orbital) listing that tab's history (`listLandedCard`, for whichever tab shows).
  Orbital's [landed spoke](#orbital), Metro's [history stub](#metro) and Trace's
  [history row](#trace) are their summaries, and in 3D the orrery's landed spoke and the
  `summary` part of the [tunnel](#metro-in-3d) and the [skyline](#trace-in-3d). Metro and Trace carry it as `history`, a
  `FlowHistory` (`buildHistory`: its `label` and its `tasks`), none when nothing folds.
- **The caps** (15 spokes, 30 lines, 30 Trace tasks) stay in both windows, applied after history
  folds. Metro's and Trace's note on the tasks a cap leaves out is their `leftOut`
  (`wordLeftOut`).

### The 3D host

`FlowScene` in `web/src/ui/flow/three/FlowScene.tsx` is the 3D host every tab's scene shares, a
`figure` labelled for its tab, `Orbital in 3D`, `Metro in 3D` or `Trace in 3D`, filling the drawing area. As it first shows it
loads Three.js and opens a stage (`ThreeStage` in `web/src/ui/flow/three/stage.ts`, the adapter
over Three.js), which puts in it a canvas and an HTML label layer over it (Three.js's
`CSS2DRenderer`), each label pinned to a point in the scene (a `Point3` of
`web/src/view/flow/space3d.ts`, which every tab's layout places its content with). The three
scenes draw alike through `web/src/ui/flow/three/parts.ts`: a task's label is `l3`, `l3 err` or
`l3 warn` by its tone and names its task in `data-task`, and every mesh material is the same
glowing recipe (`makeMaterial`), lines taking a `LineBasicMaterial` and Metro's glows a
`SpriteMaterial`, each scene choosing its glow, opacity and side; and what a scene shares it makes
through `makeOnce`, once a key on first asking, and `makeLazily`, once on first asking:

- The camera frames the scene itself (decision 81): as a scene builds, as the tab changes, and as
  the bounds of the layout's outline change by more than a tenth while the camera is still where
  it was last fitted (`decideRefit` in `web/src/view/flow/framing.ts`, which the stage asks with
  what it last fitted and whether the camera has moved since), it stands where the layout's
  `outline`, the points of its content, projected from its tab's angle (`VIEW_ANGLES`: the tunnel
  from a little above and to the side of its start, the skyline from above at 35°, the orrery at
  50°), fills the view inside a margin of 6% each side, and the orrery's another whole cut spoke
  label's width across (`WIDEST_ORRERY_LABEL` in `web/src/view/flow/labels.ts`, a leaf module that
  `imports.test.ts` keeps free of relative imports, as it keeps `framing.ts` from importing
  `orbital3d.ts`, and in which every Flow label's cut length, font and width estimate,
  `measureLabelWidth`, are declared once, while a check beside it holds that no two flow modules
  export the same name; its
  `ORRERY_LABEL_CHARS`, 26, at `.l3`'s per-character width plus its padding, since a label hangs from the
  side its angle faces) and 24px up for its spoke labels past its rings (`LABEL_REACHES`, read by `measureMargin`). It's `fitScene` in
  `web/src/view/flow/framing.ts`, pure: from the view's aspect and field of view it finds the
  nearest distance at which every point's projection fits, then slides the camera across and up
  so the projected content sits in the middle, so a scene seen in perspective fills the view
  rather than its bounding box. What isn't content stays out of the outline: the `now` plane's
  height, the labels over roofs, spokes and lines, and the cards. The cards over the
  scene (each `.flow-legend`: Metro's legend at the top left, Trace's tokens card at the top right,
  Orbital's legend at the bottom left and its selected task's card at the top right) are measured
  as the camera fits, and the scene fits beside them or above or below them, whichever lets it
  come nearer, keeping clear only as much of the band they cover as leaves every point of the
  outline out from under them, so a scene whose corner is free of a card may reach past its edge.
  The fit measures only the points that can bind it, the corners of the outline's hulls across
  and back and up and back in the camera's frame (`listBindingPoints` names them), so a skyline's
  blocks inside the city cost nothing past placing them; whether a share of the band is clear
  still checks every point, and the whole view is checked once before the band's share is halved.
  Once the user moves the camera, by a drag, the wheel or flying to an item, a new layout leaves
  it where it is until the tab changes. The host is sized before it first shows, so the first fit
  is for the drawing area's own shape.
- In Live the camera follows now on Metro and Trace (decision 38): each scene carries the window
  it was built in (`Scene3d`'s `window`), and while the camera is still where it was last fitted,
  a show whose `now` plane stands anywhere other than where it stood at the last fit fits again
  (`decideFollow` in `web/src/view/flow/framing.ts`, which `decideRefit` asks, naming it a
  `follow`), from the angle the camera views from now rather than its tab's (`selectFitAngle`,
  reading it with `readViewAngle`), so a scene turning on its own keeps its turn instead of
  snapping back to `VIEW_ANGLES` on every tick; a first show, a tab or window switch, or much
  changed bounds still fit from the tab's angle. The fit takes
  the `now` plane's point along with the outline (`addNowToOutline`), so a skyline whose blocks
  end before now still shows its `now` plane. Moving the camera stops the following, as it stops
  refitting; switching tab, or window on Metro or Trace, fits again and resumes it. Session and
  Orbital keep the rule above.
- The camera orbits under a drag and zooms on the wheel (Three.js's `OrbitControls`), and the
  scene turns slowly on its own until the first pointer or wheel event on it, then stays still.
- A double-click picks the item under it, by a raycast against each spoke and lens block in Orbital, each line's marker in Metro and each span's block in Trace, and selects
  it, as a click does in 2D; selecting an item, so `j`/`k` too, marks its label and flies the
  camera to it over 600ms, keeping the angle it views from.
- A resize draws at the new size, the camera keeping its target.
- Its colours are read from the CSS variables (`--role-2`, `--warn`, `--error`, …) as it draws,
  and again when the theme changes: the app passes the theme it shows down to `FlowScene` as a
  prop, and a change has the stage `recolour`, drawing what it shows again with the colours read
  now, the camera kept where it is.
- Once the stage has rendered its first frame the `figure` carries `data-drawn="true"`, which the
  screen captures wait for.
- While the link is down it's dimmed with the rest of the drawing.
- It shows a scene as keyed parts (`PlannedPart` in `stage.ts`, each with a `sign` saying all it
  draws) and updates by key: showing the next scene keeps each part whose sign is unchanged, its
  objects and labels the same instances, draws the new and changed ones, and frees those changed
  or gone. Metro's parts are its trunk, its ticks, its `now` plane, Live's summary while there's
  history, and each line; Orbital and Trace are drawn whole,
  afresh on every show (`makeWhole`). Recolouring draws every part afresh.
- It counts which parts hold each geometry, material and texture, and frees one once no part
  shown holds it, so a part dropped frees what only it used, each once; it disposes everything,
  labels and renderer included, when it goes, the glow's texture last.

It turns, flies and pulses on animation frames (the `Frames` port in `web/src/link/frames.ts`),
asking for one only while it turns, flies, or shows objects that pulse (a scene's `pulses`, such
as Orbital's agent dots) with motion allowed, those set back to their size once motion is
reduced, and its WebGL renderer comes from a factory the tests
replace with a fake recording renders.

## Filters

`filterFlowTasks(tasks, filter, context, index)` in `web/src/view/flow/filters.ts` decides which
of the session's tasks a filter keeps, in their order, Review reading the reviews from the
session's review index (decision 68):

| Filter | Keeps |
|---|---|
| All | every task |
| Work | the tasks not yet landed: every one but those completed |
| Review | the tasks a review task reviewed that runs, or that reported findings; not a task never reviewed, nor one whose reviews ended clean |
| Needs attention | the tasks that failed (`error`), gave up, went unverified or are drafts waiting to be accepted; those completed and listed waiting to merge (`listWaitingToMerge`) while merges are held; and those whose agent has a call held for approval |

Needs attention reads its `context` from the app's state (`findFlowContext` in
`web/src/state/flow-view.ts`): the work waiting to merge, the holds on merges, the agents with a call
held for approval and the task each running agent works on, from the agents pane.

Every tab builds from the same `FlowTasks` (`selectFlowTasks` in `filters.ts`): the session's
tasks, those the filter keeps, and the session's review index (`buildReviewIndex`), built once
and passed to the filter and the tab's builder, which build no index of their own. The app works
out the tasks Flow shows (`listFlowTasks`, from a `FlowSource` of the session's tasks rather than
its whole conversation) again only when the tasks, Flow's filter, the merge holds, the work
waiting to merge, the held requests or the agents' tasks change: `web/src/state/flow-view.ts`
remembers the last `FlowTasks` it built, and each tab's last drawing with the time it drew at
(Trace's, Orbital's while Live, and Metro's while Live or in 3D, built again when the time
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
- **Rings**: Code, Verify, Lenses and Merge pass, at fixed radii outward. Hidden scenarios and
  Prove, in the mockup, wait for the features they draw.
- **Spokes**: one per Work task the filter keeps (fixes included, review tasks drawing none),
  in Session evenly around in task order (`placeAround`), labelled `#7 token bucket`, a fix (`fixes` set, or filed from a
  finding) noted `fix` under its label. A spoke reaches the ring of the stage its task reached,
  by the rule Metro places its lines by (`placeTask` in `web/src/view/flow/stages.ts`, which both
  share): a queued task reaches no ring yet, ending at the core; running, Code; verifying, or
  waiting to merge, Verify; landed with lenses running or waiting, Lenses; at or past its merge
  pass, or landed, Merge pass. A spoke is marked failed at whichever ring its task failed, by
  the same rule (Metro's [table](#metro)): Code or Verify for a failed, given-up, unverified or
  cancelled task, Lenses for a landed task with a lens failed and no findings, Merge pass for one
  whose merge pass failed; a landed one is marked landed.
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
  its node rather than out on the empty guide; a full-length spoke's sit on their rings. 2D draws a
  spoke's group at its fade's opacity, 3D its tube.
- **Agents**: a dot per running agent, labelled with its id, on the spoke of the task it works on
  at the ring that task reached, or, for a lens or merge pass agent, on the spoke of the task it
  reviews at Lenses or Merge pass.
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
`web/src/view/flow/orbital.ts` (decision 22), pure: it estimates each spoke label's box from its
anchor and its cut text (`cutText` in `web/src/view/wording.ts`, counting code points, so an
emoji counts as one, to `ORBITAL_LABEL_CHARS`, 22), about 7px a character (`FLAT_LABEL_FONT`, which Metro's
line labels share) and 12px high, plus 14px for a note, and takes the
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
Lenses, `--role-1` Merge pass), drawn strongly enough to read at a glance. Every ring's label sits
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
rings' colours and the dashed arc's meaning. The selected item's spoke is emphasised
(`aria-current`), and a click on a spoke selects its task, as `j`/`k` do.

Selecting the landed spoke, with `j`/`k`, marks it alone, the task list marking no row; `enter`
on it, or a click on it, shows the Landed card (`LandedCard` in `web/src/ui/flow/LandedCard.tsx`,
a region labelled `Landed`) at the top of the right panel, showing the panel if `ctrl+b` hid it,
listing the folded tasks by id and title (`listLandedCard` in `web/src/state/flow-view.ts`, reading
the `folded` of the Orbital drawing `drawFlow` last drew, at the time it drew at), worked out again when the tasks or the agents' tasks change, not on each agent's call or spend. A click on
one selects it, highlighting it in the task list, and closes the card; selecting anything else,
in Flow or the task list, moving the task list's highlight, another filter or another tab closes
it too, and it stays closed when the highlight or the filter comes back.

### Orbital in 3D

Orbital's orrery (decisions 24, 25, 31, 60, 71 and 76–79, the mockup's `flow3d-1-orrery.html`
without its Prove and Hidden scenarios rings, provers, proven finding, phase arcs and replay bar):
`layoutOrbital3d(orbital, strips)` in `web/src/view/flow/orbital3d.ts`, pure, lays out
`buildOrbital`'s model, with each spoke's lens strip (`listOrbitalStrips`, from the Flow tasks'
review index, which `drawFlow` adds
to the drawing as `strips`), flat on the ground plane in scene units, every colour a CSS variable
named:

- **The core** at the origin, a small glowing ring lying flat, at most half the Code ring's size,
  labelled `Plan · 3 tasks` just above it, the 2D core's count of Work tasks the filter keeps.
- **Rings**: Code, Verify, Lenses and Merge pass as flat circles at the 2D radii, in their 2D
  colours, each labelled just outside it at the 2D drawing's ring label angle (`ringLabelAngle`,
  from `findClearAngle`), in the widest gap clear of every spoke and fix arc, clear of the core.
- **Spokes**: each a tube from the core to the ring its task reached, at its 2D angle and length,
  see-through as its 2D `fade` (one material per colour and fade), coloured
  by its task's state: `--running` running, `--ok` landed, `--error` failed a gate, `--warn` held
  by a blocking finding (an open task whose strip blocks), and `--fg-faint` waiting before Code.
  Its label, `#7 token bucket` cut with an ellipsis, the whole in its tooltip, sits just past its
  end, pushed outward along it, but at least just past the Lenses ring, so labels of short
  spokes don't pile round the core; it hangs from the side its angle faces, as in 2D
  (`anchorLabel` in `web/src/view/flow/orbital.ts`, the label's `align`): its left edge on its
  point right of the top and bottom, its right edge left of them, and its foot near them
  (`pinTaskLabel` sets the `CSS2DObject`'s `center`); red when failed and amber when held.
- **Agents**: a dot per running agent on its spoke at its stage's ring, which pulses.
- **Arcs**: each fix's arc, an amber tube from its reviewed task's spoke at Merge pass, lifting
  off the ground through the 2D arc's bend, down to the fix's spoke at Code.
- **Lens towers**: on each reviewed task's spoke end, a block per square of its strip, bottom to
  top in the strip's order, F B T L S P then M when there's a merge pass, each coloured by its
  look (`--ok` clean, `--warn` findings, `--error` blocking or failed, `--running` running,
  `--border-strong` waiting). A task with no review has no tower.
- **The landed spoke**: past 15 spokes, the landed tasks are one tube labelled `10 landed`; a
  double-click on it, or `enter` while it's selected, opens the Landed card as in 2D.

A legend at the bottom left lists the states (`running, pulsing`, `landed`, `failed a gate`,
`held by a finding`), and the selected task's card at the top right (a `complementary` region
named by its label) reads `#7 token bucket`, its state, `held`, and, once reviewed,
`Lens tower, bottom to top` over its lens strip. The item order is Orbital's `items`, and each
spoke's anchor is its end, so `j`/`k` step and fly the same spokes in 2D and 3D. The adapter
(`drawOrbitalScene` in `web/src/ui/flow/three/orbitalScene.ts`) only maps these into Three.js,
the spokes and towers picked by double-clicks and the dots handed to the stage as its `pulses`.
It makes two materials per token, a `makeMaterial` solid shared by the spokes and lens blocks drawn
in it and a `LineBasicMaterial` for its rings, and one each for the dots and the arcs, each on first use, so nothing is made that goes unused.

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

- **Stations**: Draft, Code, Checks, Land, Lenses, Merge pass and Done, a column each. Hidden
  scenarios and Prove, in the mockup, wait for the features they draw.
- **Lines**: one per Work task the filter keeps (fixes included, review tasks drawing none). In
  Session, in task order, as the task list orders them, so a fix comes after the task it fixes;
  at most the latest 30 (`MAX_METRO_LINES`), as Trace keeps its latest 30, so the 3D tunnel's
  lanes stay apart. In Live, the tasks that landed before the window (`listHistory`) leave their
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
  Metro keeps the latest 30.`, over the 2D map and at the bottom left of the 3D tunnel, and a fix
  of a task left out has no branch. 2D and 3D draw, and `j`/`k` step through, the same lines. Each carries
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
  | landed with a lens failed, none running or waiting, no findings and no merge pass | failed at Lenses, the failed lens task's `reason` under it, else `lens failed` |
  | landed with its merge pass failed | failed at Merge pass, the merge pass task's `reason` under it, else `merge pass failed` |
  | landed with findings and its merge pass not done, queued or not, even with a lens failed | at Merge pass, here now |
  | landed with no review, a clean review, or its merge pass done, even with a lens failed | at Done, passed |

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
  `column` stays at Draft for 3D), and its label and branch label, in the warning colour, end just left of its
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

### Metro in 3D

Metro's time tunnel (decision 79, and 37 of [the web UI
tweaks](../plans/00066-feature-web-ui-tweaks.md)): `layoutMetro3d(metro, timeZone?)` in
`web/src/view/flow/metro3d.ts`, pure, lays out `buildMetro`'s model in scene units, every colour
a CSS variable named, for the adapter to read. The model carries each line's task's `started`
and `ended` times, the `window` it was built in and its `axisEnd`, a time (ms) at the end of the
30-second step the build time falls in. Time runs left to right along the scene's `x` axis in
real time, in both windows: from `LIVE_WINDOW` before now in Live, or from the earliest start of
the lines drawn in Session (Live's window while none started), to now, or to the latest start or
end when the control plane's clock runs ahead, mapped to a fixed length (`TUNNEL_LENGTH`, 28
units). Now here is snapped up to the end of its 30-second step (`METRO_AXIS_STEP` and
`findAxisEnd` in `web/src/view/flow/window.ts`, kept as the map's `axisEnd` by `buildMetro`), so
the tunnel slides left a step, about half a unit, every 30 seconds in either window, every line
redrawing then, and between steps a task changing leaves every other line's layout as it was:

- **The trunk**, the accent's colour, runs along the whole axis, with a ring and a time, `10:40`,
  at each round time, as many as Trace's axis would have (`listAxisTicks` in `trace.ts`), and a
  translucent `now` plane, labelled `now`, standing across it at its end; `layoutMetro3d` pins
  that label (`Metro3dNow.label`) above a tick's time at now, and the scene draws it there.
- **Work**: each line leaves the trunk at its task's start, clamped to the axis's left end, and
  rides its own lane of the inner ring to its end, rejoining the trunk there once landed, or on
  to the `now` plane while it's open; a failed line stops out on its lane at its end. A line with
  no start, queued or a draft, is a short stub (`MIN_SPAN`) on its lane up to the `now` plane, and
  no line's lane runs shorter. The lanes sit round the half of the rings facing the camera, in row
  order from the top, each at the angle whose offset across the trunk, as the camera first sees
  it from `VIEW_ANGLES.metro`, is evenly spaced from the others' (`findAcrossPhase` in
  `framing.ts` gives the rings' phase on the view), so no two lanes read as one, even Metro's 30.
  Its colour is its hue, `--error` when it failed, `--warn` when held.
- **Stations**: each station a line reached, from Draft (a fix's from Code) to Land, is a small
  dot spaced evenly along its own span in station order, the last at its end, Land on the trunk
  once landed; the station it reached is marked by its head's marker. No dot reaches the `now`
  plane: the last stops short of it by `NOW_SLIVER`, or by half the room left when its span
  starts nearer now than twice that (`placeLastStop`), so every dot, and so every point a fix or
  review branches from, sits before now and leaves room after it.
- **Review**: a reviewed, landed line's review leaves the trunk where its work landed for the same
  lane of the outer ring, its stations from Lenses to the one it reached spaced along it, on to
  the `now` plane while it runs, else a short way past the landing, in `--role-4`. It starts at
  the Land dot and runs at least `MIN_SPAN` but never past now, so a line that landed less than
  `MIN_SPAN` before now has a shorter review, its dots squeezed between the landing and now in
  station order.
- **Fixes**: a fix starts at the station dot of the line it fixes where it was filed, that line's
  Merge pass on the outer ring for a fix filed from a finding, its Checks on the inner ring for a
  fix of failed checks (on the trunk at its own start when that line isn't drawn or hasn't
  reached it), and runs amber (`--warn`) from there. Since a finished review's dots are spaced
  along a fixed span past the landing rather than at real times, a fix's own span starts no
  earlier than that dot's `x` and at least `MIN_SPAN` long, up to the `now` plane: a fix
  branching less than `MIN_SPAN` before now runs shorter, its dots squeezed between the branch
  point and now, so its tube never runs back in time nor past now; a fix started after the dot
  keeps its real-time start. Since the branch dot sits short of now, even a fix branching from a
  line's station at now, such as the Checks a line runs now, has its dots in station order after
  it, each at its own `x`.
- **Markers**: each line's head is marked: a red octahedron where a line failed, an amber box where
  it's held, a glowing sphere at the head of work running now (at Code, Checks or Lenses), else
  a plain sphere in its colour.
- **Labels**: `#7 token bucket`, cut with an ellipsis, the whole in its tooltip, beside each head,
  pushed outward on its lane's side of the trunk, above it for a lane on the upper side and below
  for one on the lower, so the labels of near lanes don't overlap; red for a failed line and
  amber for a held one.
- **The summary**: in Live, the tasks that landed before the window are one `3 landed earlier`
  summary (`Metro3d.summary`, a `Summary3d` from `laySummary` in
  `web/src/view/flow/summary3d.ts`: the item `landed`, its `count`, its text, its marker and its
  label's points), as 2D's stub at the foot: a sphere in `--ok` below the trunk at the axis's
  start, past the review lanes and inside the ticks' rings, labelled under it. None while nothing
  folds.

The item order is Metro's `items`, so `j`/`k` step the same lines in 2D and 3D, at most Metro's
latest 30. The adapter (`drawMetroScene` in `web/src/ui/flow/three/metroScene.ts`) builds the
tubes, station dots, markers, glow sprites, the `now` plane and labels in parts the stage keeps by
key: the trunk, the ticks, the `now` plane, Live's summary, keyed `summary`, its marker picked and
its label selected as the item `landed`, and each line's tubes, station dots, marker and label,
keyed `line:7` and signed by its layout, so a task changing redraws only its own line, while a line
added or left respaces the lanes and so redraws the lines that moved, and the axis moving on a
step redraws every line and the ticks. It makes one material per
token for the tubes and station dots, one for the markers and one glow per token, and one geometry
per marker kind and one for the dots, each on first use in a show and shared by every object using
them, the glow's texture made once by the stage for every scene it shows; and a legend card over
the scene says `Time runs left to right`, that lines leave the trunk when their work starts and
rejoin it when it ends, the plane at the right being now, and each line kind in its colour: work,
lens review, fix, failed, and an agent working now.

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
  blocking, running, waiting or failed, or none when that lens didn't review it; and Merge, the
  merge pass's, passed once done. The mockup's Scen. and Prove columns wait for their features.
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
  findings`, each lens task under it labelled by its role and the merge pass as `merge pass`, each
  noted with its findings, `F1 blocking`; a review group always comes right after its task's. A fix, being a Work task, is a group of its own, noted
  `fix of #7`. Each span carries its task's total tokens, a review's the sum of its tasks', for
  the 3D renderer. Each group first shows as its task's age says (`showByAge`): open while in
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
  The prover and hidden-scenario spans and the ETA chips wait for their features.

`TraceDrawing` in `web/src/ui/flow/TraceDrawing.tsx` draws the Gates card, a grid of coloured
cells with its legend, each cell's tooltip naming its gate and look (`Security: blocking`), the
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

### Trace in 3D

Trace's skyline (decisions 33 and 79, the mockup's `flow3d-4-skyline.html` without its scenarios,
provers and replay bar): `layoutTrace3d(trace)` in `web/src/view/flow/trace3d.ts`, pure, lays out
`buildTrace`'s model in scene units, every colour a CSS variable named:

- **Blocks**: each row of the waterfall, every group open, is a block placed along the time axis,
  `x`, by its span's start, from the axis's start to now over a fixed length, as long as its
  wall time (a span of no time still shows a sliver) and as tall as its task's tokens by square
  root, the most tokens of any span the tallest, 1.4 units, low enough that from the camera's
  35° one block hides at most about the lane behind it (decision 27 of the web UI tweaks), a
  span of none at a floor height so it still shows. Each task takes a lane of fixed depth, 2
  units apart whatever rows it has: its head block at the lane's front, and its verify, review,
  lens and merge-pass rows packed behind it as slivers within the lane, so a task of ten rows
  takes no more depth than a task of one. Code is `--role-2`, checks `--role-3` and review `--role-4`, as in 2D.
- **The path**: the blocks of the spans marked as the path to the hold lifting are outlined, and
  a glowing wire in `--accent` runs across the roofs of the marked groups' heads, in time order.
- **Ticks and now**: a line across the lanes at each of the 2D axis's ticks, labelled as there,
  `10:40`, and a see-through `now` plane at the axis's end.
- **Labels**: `#7` over each task group's head block, its title in the tooltip, and again at its
  lane's left edge, before the axis's start (`rows`); while merges are held, one `merges held` in
  amber (`held`, none while nothing is on the path), over the path's head block that ends latest.
- **The summary**: in Live, the history row first, `3 landed earlier` (`Trace3d.summary`, the
  same `Summary3d` as the tunnel's), in a lane of its own in front of the tasks', the ticks and
  the `now` plane running across it: a low slab in `--ok` on the ground at the axis's start, and
  its label at the rows' left edge. Its anchor is its marker, and the outline holds both. None
  while nothing folds; a Live trace with only history draws just the summary.
- **Where the tokens went**: a card over the scene, `Height is tokens, length is wall time.`, then
  each kind's share of the tokens the group heads carry, `code 60%`, `lens reviews 40%`, in its
  colour, whole percents summing to 100 (largest remainders rounded up); a verify span carries
  its task's tokens, so it isn't counted again.

The note on tasks left out for want of times shows over the scene, as in 2D. A trace with no
timed tasks draws an empty scene. Each 3D layout gives the points outlining its content, its
`outline`, which the camera fits: the tunnel's the ticks' rings at its ends, the orrery's its
outer ring, towers, dots and arcs, the skyline's its blocks' corners and where its axis's labels,
the times and the rows' `#7`s, are pinned on the ground, so they show whole. The item order is Trace's `items`, so `j`/`k` step the same
tasks in 2D and 3D. The layout also says where selecting each task flies, its `anchors`, at the
task's first block, its head's, and gives each tick its line's two ends, overhanging the first
and last lanes. The adapter (`drawTraceScene` in `web/src/ui/flow/three/traceScene.ts`) only maps
these into Three.js: the blocks, wire, ticks, plane, labels, the summary, its slab picked and its
label selected as the item `landed`, and anchors. It makes one material
per token for the blocks, one for the wire, one for the outlines and one for the ticks, each on
first use and shared by every object using it, so a skyline of hundreds of spans makes a handful
of materials, and the stage frees each once.

## Keys

Flow is a window in the conversation's place for `h`/`j`/`k`/`l` (`web/src/view/windows.ts`): `l`
from Flow selects the task list, and `h` from the sidebar's windows comes back to Flow (see
[Moving between windows](keys.md#moving-between-windows)). A click on Flow selects it. While it's
selected, and not while typing (`FlowControl` in `web/src/control/flow-keys.ts`):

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
- `v` switches between 2D and 3D, while the browser has WebGL (see [2D and 3D](#2d-and-3d)).

While Flow shows, the conversation's, the detail pane's, the prompt's and the tabs' keys aren't
bound, since none of them shows.

## Selection

Flow, the task list and the conversation share the selection (decision 67):

- Flow's selection is the task list's highlight, while it's on a task: the highlight is the one
  owner of the selected task, and `findFlowSelection` in `web/src/state/app.ts` reads it. So
  showing Flow takes the list's highlight as its selection, and moving the highlight in the list,
  as `l`, `j`/`k` and `h` back to Flow do, moves Flow's selection and the task its `j`/`k` step
  from. A tab with rows of its own moves the highlight onto one, as for the list; Checks, which
  has no task list, leaves it, and Flow's selection, where it was.
- Selecting a task in Flow, with `j`/`k` or a click, highlights its row in the
  [task list](task-list.md), switching the right panel to the tab holding it, Work or Reviews,
  and widening the list to every lane if the lane it's narrowed to leaves the task out; the list
  shows that highlight while Flow shows, keeping its row in view, without being activated.
  `findMarkedTaskRow` decides the row the list marks: its highlight while it's active, else
  Flow's selection while Flow shows, else none.
- `enter` shows the right panel, if `ctrl+b` hid it, and holds the task list on the selected
  task's row.
- Going back to the conversation marks the selected task's header entry, its latest, in the tab
  shown, when the tab shows one, as a click on it would.

## State

The centre's view (`conversation` or `flow`), Flow's tab (`orbital`, `metro` or `trace`), its
filter (`all`, `work`, `review` or `attention`), its `dimension` (`2d` or `3d`), whether the
browser has `webgl` (`available` or `missing`), its `window` (`live` or `session`) and the shown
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

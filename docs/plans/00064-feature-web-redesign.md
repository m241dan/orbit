---
type: plan
title: Web redesign requirements
status: in-progress
date: 2026-12-08
---

# Web redesign requirements

The requirements agreed for redesigning the web client; the tasks below build them. They amend
[the web frontend's plan](00060-feature-web-frontend.md): its decision 15 (a layout copying the
TUI's, in a dark theme) is replaced, and its decision 22 is narrowed to behaviour. The brief they
come from, with its mockups and screenshots, is `design/web-redesign/BRIEF.md`.

## Goal

Replace the web client's TUI-style look with the layout in the brief: a Claude-app-style shell, a
task list that keeps coding work apart from reviews, and a Flow view whose tabs draw the session's
workflow in 2D and 3D. Every command, refusal and key the web client has today keeps working.

## Definition of done

1. The web client matches the screenshots under the brief's Mockups and The Flow view in both
   themes, at 1440×900. Tabs and stages marked deferred are left out.
2. Every concept in `docs/web/` is true of the new client and lists what it covers. A new concept
   describes the Flow view.
3. `keys-parity.test.ts` and every Playwright journey pass, along with every check in
   `.orbit/config.toml`.
4. The task list's Work tab shows no review tasks, and each landed task that has been reviewed
   shows its lens strip.
5. Flow shows the Orbital, Metro and Trace tabs in 2D and 3D, all drawn from one view model per
   tab, with tests on each view model.
6. This record sets `status: done`.

## Inputs

- `design/web-redesign/orbit.css`: the tokens and component classes, the source of truth for
  colours, type, spacing and class names; it replaces `web/src/app/theme.css`. `alt.css` adds the
  classes for the Work and Reviews tabs and the Flow pages.
- `design/web-redesign/*.html`: reference markup for each screen. Copy the structure and
  classes, not the sample data. `three-bundle.js` is for the mockups only; the client installs
  Three.js from npm.
- `design/web-redesign/screenshots/*.png`: the visual targets.
- `docs/web/`: what the client does today, kept unless a decision below changes it.

## Shell and look

1. A three-column grid: a 264px left sidebar (workspaces, sessions, batches), the conversation,
   and a 360px right panel. Below 1100px the right panel becomes a drawer, and below 760px the
   sidebar does too (over keeping the TUI's window layout: it carries a terminal's limits into the
   browser).
2. Light and dark themes come from one set of semantic CSS variables in `orbit.css`. The client
   follows `prefers-color-scheme`, a sidebar Theme button overrides it, and the choice is kept in
   `localStorage` (over dark only: decision 15's single theme).
3. Type uses the font stacks in `orbit.css` with no bundled font files: Inter and JetBrains Mono
   where installed, otherwise the system fonts (over shipping font files: a new asset to serve,
   for little gain).
4. Monospace only for code, paths, commands and ids. The conversation is a 760px column at 15px.
5. Status always shows as an icon shape, a colour and a word, never colour alone. The emoji and
   Braille glyphs become the `.status` icons in `orbit.css`.
6. Decision 22 of the web frontend's plan is narrowed to behaviour: same commands, same refusals,
   same keys, a different look (over keeping it whole: it forbids the redesign).

## Navigation and keys

7. Workspaces, sessions and batches live in the sidebar. The pickers (`ctrl+p`, `alt+w`) stay, as
   quick switchers over the same lists.
8. The sidebar lists the current workspace's sessions only (over a tree of every workspace: more
   to build, and today's picker is per workspace too).
9. Every key in `docs/web/keys.md` works as it does today. The footer of key hints is removed.
   Buttons and menu items show their key as a kbd badge and in their tooltip, and `?` opens a
   sheet listing every key by group (over keeping the footer as a setting: it's the clutter being
   removed, and `?` covers it).
10. New keys: `alt+v` switches the centre between Conversation and Flow. In Flow, `1`, `2` and `3`
    pick Orbital, Metro and Trace, `v` switches 2D and 3D, `j` and `k` step through items, and
    `enter` opens the selected item in the right panel. None of these keys is taken today.

## Conversation and decisions

11. Tool calls collapse into one group per message, one line per call. The full call opens in an
    inspector drawer that replaces the right panel, as the TUI's detail pane does.
12. Approvals are cards first. A held call shows as a decision card at the end of the
    conversation, with labelled buttons and their keys (`a`, `h`, `d`). If the card is out of view
    when it arrives, the modal opens as today, so a held call can't go unseen (over modal first: it
    interrupts more than it needs to).
13. Confirms (reset, release hold, delete batch) stay modal, with Cancel focused.

## Work and reviews

14. The right panel's task list has three tabs: Work (`queued_as` `task`), Reviews (`queued_as`
    `review`) and Checks (check sets and their runs).
15. Fix tasks indent under the task in their `fixes` field.
16. A reviewed task carries a lens strip: one square per lens (F B T L S P), coloured clean,
    finding or blocking, with a spinner while it runs and a dashed outline while it waits, then an
    arrow to M for the merge pass.
17. The Reviews tab groups reviews by the task they reviewed, and shows each finding with its
    outcome.

## Data the client needs (protocol)

18. Protocol changes are additive only: new optional fields and new events. Existing fields,
    events and commands don't change, and an older client ignores what it doesn't know. The TUI
    needn't show the new data (over a version bump with breaking changes: other clients would
    break).
19. A review task names the task it reviewed.
20. Findings reach frontends with their lens, whether they block, their outcome (the existing
    `FindingOutcome`) and the task filed for them, if any.
21. A task says when it started and ended, and so do its verification and its review. Usage per
    task already carries tokens.
22. Tasks from before the upgrade have no times. Trace leaves them out and says how many it left
    out.

## Flow view

23. Flow has three tabs in this goal: Orbital (`1`), Metro (`2`, the default) and Trace (`3`).
    Trust zones waits for habitats (over building Trust zones now: there are no habitat users to
    draw).
24. Each tab has one view model: pure functions in `web/src/view/` from client state to nodes,
    edges and spans. Both renderers draw from it, so keys, filters and selection behave the same in
    2D and 3D, and layout is tested without rendering.
25. 2D is SVG. 3D uses Three.js, pinned as a new dependency, and is lazy-loaded the first time a 3D
    tab opens. Colours come from the CSS variables, and labels are HTML pinned to points in the
    scene (over 3D in CSS transforms: it can't draw tubes, glow or depth well).
26. 2D is the default. `v` switches to 3D, and the choice is kept in `localStorage`.
27. Without WebGL, the 3D switch is disabled, with the tooltip `3D needs WebGL`. With
    `prefers-reduced-motion`, the scene doesn't auto-rotate and nothing pulses or moves.
28. In 3D the scene turns slowly until it's first touched. Dragging orbits, scrolling zooms, and
    double-clicking an item selects it and flies the camera to it.
29. Filters are chips in the tool row: All, Work, Review and Needs attention. Needs attention
    means failed, gave up, held, or waiting on the user.
30. Selection is shared between the Flow tabs, the task list and the conversation.
31. Orbital draws only the stages Orbit has today: Code, Verify, Lenses and Merge pass.
32. Metro's stations are Draft, Code, Checks, Land, Lenses, Merge pass and Done. Fix lines branch
    from the station that filed them.
33. Trace draws one row per landed task and one column per gate, a sentence saying why merges are
    held (when they are), and a span waterfall. In 3D a span's height is its task's tokens.

## Edge cases

| Given | Outcome |
| --- | --- |
| A session with no tasks | Flow shows `No tasks yet. Ask the planner for some.` in place of the drawing. |
| More than 15 tasks in Orbital | Landed tasks collapse into one spoke labelled with their count, and selecting it lists them in the right panel. |
| A task title longer than the label space | The label is cut with an ellipsis, and the full title is in its tooltip. |
| A review that found nothing | Its lens strip is all clean, with no merge pass square. |
| A finding whose outcome is still undecided | It shows as a finding (amber) on the strip, not blocking. |
| The connection drops | The banners show as today, and Flow keeps the last state, dimmed, until it reconnects. |
| A read-only orbit | Flow works fully, since it sends no commands. |
| The window is resized | Both renderers redraw to the new size, and the 3D camera keeps its target. |
| WebGL is lost mid-session | The tab falls back to 2D and shows a toast: `3D stopped: the browser lost WebGL.` |

## Decided for the user

34. The left sidebar is `<nav aria-label="Workspaces and sessions">`; the right panel stays
    `<aside aria-label="Sidebar">`, so `ctrl+b` still hides "the sidebar", now the right panel, and
    the journeys' `complementary "Sidebar"`, `region "Task list"` and `list "Working"` keep their
    names (over naming the right panel "Tasks and run" as the mockup does: the journeys query
    "Sidebar").
35. The theme choice is `system`, `light` or `dark`, kept under the `localStorage` key
    `orbit.theme` through a `Preferences` port; the Theme button cycles System, Light, Dark and
    shows the current choice. Storage that can't be read or written counts as `system` and the
    write is dropped (over failing: a private window may refuse storage). The theme is applied as
    `data-theme` on `<html>`, which `orbit.css` reads.
36. `orbit.css` and `alt.css` are copied verbatim into `web/src/app/`. `theme.css` keeps only the
    rules of components not yet restyled, on the new variables, and the last phase-1 task deletes
    it (over one big swap: each task lands with every check passing).
37. Below 1100px the right panel overlays the conversation as a drawer while shown; loading or
    resizing below 1100px hides it, and the top bar's panel toggle or `ctrl+b` shows it. Below
    760px a menu button in the top bar opens the left sidebar as a drawer, closed by picking an
    item, clicking outside it or the button again (over keeping the panel open on narrow screens:
    it would cover the conversation unasked).
38. The sidebar's rows do what the pickers' rows do: a session row picks that session (resume,
    view read-only or switch, with the same commands and refusals), a workspace row opens that
    workspace's session picker, a batch row opens its batch view, and `Add a path or URL…` opens
    the explorer. Rename and Delete sit in a session row's menu, and Remove in a workspace row's
    menu, with the same confirms.
39. The batch view and the reports fill the centre column as pages, the left sidebar staying
    beside them, while keeping their dialog roles, names and key layers (over moving them out of
    the picker's key layering: a riskier change for the same look).
40. The take-over offer and the offer to make a session active stay modals, restyled as dialogs;
    only approvals become cards, as decision 12 says (over cards for all: their keys shut every
    other layer, as a card can't).
41. A tool-call group is the run of tool calls and requests after one message. It starts
    collapsed once all its calls have finished, and expanded while any runs; a click on its head
    toggles it. The mark still steps through every call with `j`/`k`, expanding a collapsed group
    it enters, and `enter` on a call opens the inspector.
42. The decision card shows the first held request at the end of the timeline under every tab,
    with `+N more` while others wait. The modal opens as well when the card is less than half in
    view as the request arrives (the timeline scrolled up, a mark held, or the centre showing
    Flow), and closes once it's decided anywhere.
43. The `?` sheet is built from one list of groups, `listShortcutGroups` in
    `web/src/view/shortcuts.ts`, with a test that every key in `docs/web/keys.md`'s table appears
    in it. It opens anywhere a modal doesn't, not while typing; while it's open only its own keys
    work, `esc` closes it, and its filter box narrows the list by key or description.
44. Status icons come from one rule, `findStatusLook` in `web/src/view/status.ts`, drawn by
    `StatusIcon` (`web/src/ui/StatusIcon.tsx`) with its word as text or label. Avatars and role tags
    take `--role-1` to `--role-6` from `pickRoleHue` in `web/src/view/roles.ts`, a stable hash of
    the role name.
45. Keys on buttons and menu items show through one `Kbd` component (`web/src/ui/Kbd.tsx`), named as
    `docs/web/keys.md` names them.
46. The layout is pinned by a Playwright journey, `web/e2e/layout.spec.ts`, measuring the columns
    at 1440×900 and the drawers below 1100px and 760px, in both themes; no pixel-diff screenshots
    (over screenshot tests: fonts differ from machine to machine).
47. A screen capture, `npm --prefix web run screens`, renders the client at 1440×900 against the
    scripted control plane with the mockups' sample data, saving each screen to
    `design/web-redesign/screenshots/actual/` under its target's name, so the planner compares
    each pair by eye after each phase and plans fixes for the differences (over pixel diffs: fonts
    and invented data differ, so they'd fail on noise).
48. While the batch page or the reports page shows, the right panel is hidden and the page takes its width; the panel comes back as it was when the page closes (over keeping the panel: the batch mockup has none, and a batch isn't about the session's tasks).
49. A tool-call group's requests to orbit show as `.request` lines under the group's box, outside its collapse and its count, so a waiting request stays in view (over counting them as calls: the mockup counts calls only).
50. A sidebar session row's meta is its age from `last_active`: `now` under a minute, then `12m`, `3h`, `2d` under a week, then `Nov 28`, with the year once it isn't this year.
51. The running pill reads `Run in progress · N agents` (`· 1 agent`), and the visible window titles (`Conversation — …`, `Verification steps`) give way to the mockup's heads, staying the regions' accessible names.
52. The panel head's segmented switch becomes Work · Reviews · Checks, each but Checks with its count, replacing Tasks / Run: Work holds the pipeline row and the Work list, then Verification, Agents and Usage; Reviews holds the review groups; Checks holds Verification first, then the merge holds and the work waiting to merge. Run stays in the panel head (over the work mockup's Run in the top bar: the session mockup keeps it in the head).
53. The task list's keys (`j`/`k`, `enter`, `a`, `x`, `f`, `L`) act on the rows of the tab shown; tabs switch by click or the tablist's arrow keys, with no new app key, and the tab shown is kept across Snapshots. A fix whose fixed task isn't on the same tab shows at the top level.
54. The pipeline row counts Work's tasks: Draft (draft), Queued (pending), Coding (running), Verifying (verifying), Held (waiting to merge), Landed (completed); a stage holding tasks now is accented.
55. Until phase 3, Reviews groups review tasks by `origin`, each group headed by its origin's words, its count and how many run, newest group first.
56. The panel head fits 360px: the tabs read `Work 7`, `Reviews 3`, `Checks` on one line, counts as small badges; the spend drops `session:`; the top bar's icon-only buttons (`⋯`, the panel toggle) show their key in the tooltip only, and its pills never shrink, the session name cutting with an ellipsis first (over a badge on every button: they push the pills off the bar at 1440px).
57. TaskState gains, each optional with a default: `reviewed` (the ids of the tasks a review task reviews; empty for other tasks and for super and set reviews; a merge pass carries its review's), `findings` (a list of `FindingState`, on the lens review task that reported them), `commit` (the commit the task landed as), and `started_at`, `ended_at`, `verify_started_at`, `verify_ended_at` (aware datetimes). A review's times are its review tasks' own (over a separate findings event: findings would leave frontends once their review batch closes and its group is forgotten).
58. `FindingState` holds `id`, `title`, `lens` (the reporting role), `blocking` (a bool), `outcome` (an open `str` set whose known values, constants in `orbit.protocol`, are `FindingOutcome`'s: undecided, filed, merged, dismissed, unanswered, fixed, given_up), `task` (the task filed for it) and `reason` (a dismissal's). Every outcome change sends the reporting review task's `TaskChanged`.
59. The session record's format version goes up by one with its fixture, the new fields defaulted; the protocol version stays 4.
60. Lens strip: F B T L S P are the fit-, bugs-, tests-, logic-, security- and performance-reviewer review tasks whose `reviewed` holds the task; M is the merge pass (origin `merge-pass`) whose `reviewed` holds it. A square is `wait` while its review task is pending, `run` while it runs, then `block` if it reported a blocking finding whose outcome is neither undecided nor dismissed, `find` if it reported any finding not dismissed, else `ok`; a lens task that failed, gave up or was cancelled is `fail`, outlined in the error colour. M follows its merge pass's status. A lens with no review task (disabled, or a commit that changed no code) has no square.
61. Work's landed rows show `landed <short commit>` and their spend, the strip, the count of findings its review reported (dismissed ones included, as the mockup counts them), and `→ fixes #14, #15` for the tasks filed; a filed fix shows `from review of #7`, with `blocking` in red when its finding blocks.
62. Reviews groups review tasks by the tasks they reviewed (`Review of #7` with the short commit, `Review of #6, #7`), each with its strip, its state (`2 of 6 running`, `merge pass done`, `clean · no merge pass`) and its findings: id, title, a `blocking` tag, lens and outcome (`filed as #14`, `merged into #15`, `dismissed: <reason>`, `undecided`, `unanswered`, `fixed`, `given up`). Review tasks with no `reviewed` (super reviews, set reports, reviews from before the upgrade) group by origin as before.
63. The top bar's labelled buttons (Stop run, Triggers) show their keys in their tooltips only too, so the session name shows whole at 1440px (revising 56; over badges there: the name was cut to "a.").
64. A Reviews group shows its strip and findings, with its review task rows under a `N review tasks` disclosure, closed unless the group runs or a row in it is highlighted; `j`/`k` still reach every row, opening the disclosure they enter.
65. Flow keeps the shell: the left sidebar and the right panel stay as in Conversation (over the mockups' icon rail: a second navigation layout for one view). The top bar's view switch is a segmented `Conversation · Flow` (Board is out of scope), keyed `alt+v`; Flow replaces the tab strip, timeline, working strip and composer with its tool row and drawing.
66. Flow's state lives in the app's reducer: the view, the Flow tab (Metro by default), the filter (All by default) and the selected task id, kept across Snapshots. Flow is a window in the conversation's place for `h`/`j`/`k`/`l`; while it's selected, `1`/`2`/`3`, `j`/`k` and `enter` are its keys, not while typing (`v` comes with 3D).
67. Shared selection: selecting a task in Flow (a click or `j`/`k`) highlights it in the task list, switching the panel to the tab holding it; the task list's highlight is Flow's selection on entering; `enter` shows the panel, if hidden, on that row; going back to Conversation marks the task's header entry in the tab shown, when it has one.
68. Filters: Work is tasks not yet landed; Review is tasks whose review runs or reported findings; Needs attention is tasks that are error, gave up or unverified, waiting to merge while merges are held, drafts (waiting on the user to accept), or whose agent has a held approval.
69. Metro: one line per Work task (fixes included, review tasks not), in task order, through Draft, Code, Checks, Land, Lenses, Merge pass, Done; solid to the station its task reached and dotted beyond; a failed task ends in a red `!` at the station it failed (Code before verifying, Checks after) with its reason under it; a task with no review goes from Land to Done once landed. A fix filed by a merge pass branches dashed from its reviewed task's Merge pass, a fix of failed checks from its fixed task's Checks. Capacity chips: `checks busy` or `checks free`, and `N reviews running`.
70. Trace: Gates by landing, one row per landed task, newest first, columns Checks, F, B, T, L, S, P, Merge, from the verification and the lens strip; Why merges are held, a sentence from the merge holds and the work waiting (`Merges are held by stress: stress failed. Waiting to merge: #8, #14.`), absent with no hold; and the waterfall: per task with times, its span, its verify span, then its review's span with each lens and the merge pass under it, on one axis from the earliest start to now. Spans of tasks waiting to merge, and of open fixes of blocking findings, are outlined as the path to the hold lifting. Tasks without times are left out, with `N earlier tasks have no times and aren't shown.`
71. Orbital: the core reads `Plan` with the count of tasks; one spoke per Work task, evenly around; rings Code, Verify, Lenses, Merge pass outward; a spoke reaches the ring of the stage its task reached; agents running on a task are dots on its spoke at their stage's ring; a fix filed by a merge pass draws a dashed amber arc from its reviewed task's Merge pass ring to its own Code ring. Over 15 tasks, landed ones collapse into one spoke `N landed`; `enter` on it opens a Landed card at the top of the panel listing them, a click on one selecting it.
72. The view models live in `web/src/view/flow/` (`filterFlowTasks`, `buildMetro`, `buildTrace`, `buildOrbital`), returning layout in abstract units and the item order `j`/`k` step through; the SVG renderers in `web/src/ui/flow/` scale them to the drawing's size and redraw on resize.
73. The view switch shows `Conversation` and `Flow` beside its icons, and a draft's Metro node is hollow, as the mockups draw them.
74. Three.js is pinned exactly in `web/package.json`, with `OrbitControls` and `CSS2DRenderer` from the same package's addons, loaded by a dynamic `import()` the first time a 3D tab opens, so the first page load doesn't fetch it.
75. The 2D/3D switch is a segmented `2D · 3D` at the end of Flow's tool row, keyed `v` while Flow is selected; the choice is kept under `orbit.flow3d` (`2d` or `3d`) through the `Preferences` port. Without WebGL (a probe canvas giving no context) the 3D button is disabled with the tooltip `3D needs WebGL`, `v` does nothing, and a stored `3d` shows 2D.
76. Each 3D renderer draws the same view model as its 2D one: a pure `layout…3d` function in `web/src/view/flow/` gives positions, sizes and colour token names in scene units, tested without WebGL; the Three adapter in `web/src/ui/flow/three/` turns them into objects, takes its WebGL renderer from a factory tests replace, and pins HTML labels with `CSS2DRenderer`. Colours are read from the CSS variables when the scene builds and when the theme changes.
77. Motion: the scene turns slowly until the first pointer or wheel event on it; drag orbits, wheel zooms, a double-click on an item selects it and flies the camera to it over 600ms, and `j`/`k` select and fly too. With `prefers-reduced-motion` nothing turns, pulses or flies (the camera jumps).
78. Resizing redraws at the new size keeping the camera's target. On `webglcontextlost` the tab falls back to 2D, the stored choice staying `3d`, and a toast says `3D stopped: the browser lost WebGL.`
79. Metro in 3D is the time tunnel, Trace the skyline (blocks as long as their wall time and as tall as their task's tokens by square root, the marked path a glowing wire, a `Where the tokens went` card), and Orbital the orrery (spokes as tubes, a tower of lens blocks on each reviewed task, M on top).
80. To fit the labelled switch, both pills and the whole name in the 816px bar, Triggers becomes an icon button (the bolt and a chevron; its accessible name and title stay `Triggers`), the running pill reads `2 agents` (`1 agent`) with `Run in progress · 2 agents` as its title and accessible name, and the bar's padding and gaps tighten (revising 51 and 63; over cutting the name or dropping the labels: the later mockups draw exactly this bar).
81. The 3D scenes frame themselves: on building and on switching tabs the camera fits the scene's bounds with a margin, cards sit in corners clear of the content they describe, the skyline's tallest block is at most a sixth of its time extent with its row labels and time ticks shown, and the orrery's core stays inside the Code ring.
82. The panel head's Run shows its key in its tooltip only (`Run tasks (ctrl+r)`), so the spend shows whole after `Checks` at 360px (revising 9 and 56; over the badge there: it cut the spend to a stray `1`).

## How it will be built

### Phase 1: the shell and conversation (no protocol change)

1. Write this record.
2. Bring in the tokens, the themes and the three-column shell: `orbit.css`, `alt.css`, the
   `Preferences` port (`web/src/link/preferences.ts`, `browserPreferences`), `ThemeChoice` and
   `pickTheme` (`web/src/view/theme.ts`), the grid with `NavSidebar` (`web/src/ui/NavSidebar.tsx`),
   the centre and the right panel, the drawers, and the `docs/web/shell.md` concept.
3. List the current workspace's sessions, the workspaces and the batches in `NavSidebar`, with New
   session, the workspace switcher and the row menus.
4. Move the actions into `TopBar` (`web/src/ui/TopBar.tsx`) and `PanelHead`
   (`web/src/ui/PanelHead.tsx`), with `Kbd`, and remove the toolbar.
5. Draw state with `StatusIcon` and `pickRoleHue`, and restyle the panel's Tasks, Verification,
   Agents and Usage cards.
6. Restyle the conversation: the 760px column, user bubbles, agent entries with avatars, task
   cards, notices, turn rules, the tab pills, the marked entry's accent bar and the working strip.
7. Group tool calls per message (`groupToolCalls` in `web/src/view/toolGroups.ts`), one line per
   call with its result, and orbit requests as a chip line.
8. Open calls in `Inspector` (`web/src/ui/Inspector.tsx`), a drawer replacing the right panel, in
   place of the detail pane under the conversation.
9. Restyle the prompt as the composer, with its recipient and settings chips and the banners over
   it.
10. Show approvals as `DecisionCard` (`web/src/ui/DecisionCard.tsx`), with the modal as fallback.
11. Restyle the modals as dialogs, confirms with Cancel focused, the task editor with segmented
    pickers, and the toasts.
12. Restyle the pickers as quick switchers, and the batch view and reports as centre pages.
13. Add the `?` shortcut sheet, remove the footer, and delete `theme.css`.
14. Capture the redesigned screens beside the mockups for review (`npm --prefix web run screens`).
15. Match the session screen's centre column to its mockup.
16. Match the panel cards and the sidebar to the session mockup.
17. Match the batch page and the task editor to their mockups.
18. Complete the capture scenes and capture again.

### Phase 2: the Work, Reviews and Checks tabs (no protocol change)

1. Split the task list into Work, Reviews and Checks tabs (`listWorkRows`, `listReviewRows` in `web/src/view/taskTabs.ts`). 2. Add the pipeline row (`countPipeline`). 3. Group the Reviews tab by origin (`listReviewGroups` in `web/src/view/reviews.ts`). 4. Capture the Work and Reviews screens. 5. Fit the panel head and top bar at 1440px.

### Phase 3: review data and lens strips

1. Add the review and timing fields to the protocol (`FindingState`, the `TaskState` fields of decision 57). 2. Record when tasks and their verification start and end. 3. Name the tasks a review reviewed and the commit a task landed as. 4. Carry findings on the review tasks that reported them. 5. Draw lens strips on the Work tab (`buildLensStrip` in `web/src/view/lensStrip.ts`, `LensStrip` in `web/src/ui/LensStrip.tsx`). 6. Group the Reviews tab by the tasks reviewed, with findings (`listReviewGroups`). 7. Capture the Work and Reviews screens again. 8. Show the session name whole and fold review rows.

### Phase 4: Flow in 2D

1. Add the Flow view: the switch, the tool row, filters, keys, selection and the empty state (`FlowView` in `web/src/ui/flow/FlowView.tsx`, `docs/web/flow.md`). 2. Draw Metro (`buildMetro`, `MetroDrawing`). 3. Draw Trace (`buildTrace`, `TraceDrawing`). 4. Draw Orbital (`buildOrbital`, `OrbitalDrawing`). 5. Capture the Flow tabs.

### Phase 5: Flow in 3D

1. Add 3D, with Metro's time tunnel (`layoutMetro3d`, `FlowScene` in `web/src/ui/flow/three/`). 2. Draw Trace's skyline (`layoutTrace3d`). 3. Draw Orbital's orrery (`layoutOrbital3d`). 4. Capture the 3D tabs. 5. Fit the labelled view switch in the top bar and hollow Metro's drafts. 6. Frame the 3D scenes and capture again. Last, every screen and Flow tab is compared with its target, differences become fix tasks, and the record is set done.

## Out of scope

- The Trust zones tab: it needs habitats, which aren't built.
- The Prove and Hidden scenarios stages in any tab, and provers drawn as moons.
- The replay bar shown in the mockups: it needs the event log replayed into the client.
- A pipeline board view.
- A phone-specific layout beyond the drawers in decision 1.
- Any change to the TUI.
- The mockups' ETA chips, the finding detail card beside Orbital, and the icon rail in place of the sidebar.

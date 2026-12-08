# Orbit web frontend redesign

This is a goal brief for Orbit's planner at the `auto` depth. Every decision the planner would otherwise put to the user is settled below, including the definition of done, so it can plan straight away. Give the planner this file's path as its first message. The sections from Design direction down are the reference the decisions point to.

## Goal

Replace the web client's TUI-style look (plan 00060, decision 15) with the layout in this brief. That means a Claude-app-style shell, a task list that keeps coding work apart from reviews, and a Flow view whose tabs draw the session's workflow in 2D and 3D. Every command, refusal and key the web client has today keeps working.

## Definition of done

1. The web client matches the screenshots under Mockups and The Flow view in both themes, at 1440×900. Tabs and stages marked deferred are left out.
2. Every concept in `docs/web/` is true of the new client and lists what it covers. A new concept describes the Flow view.
3. `keys-parity.test.ts` and every Playwright journey pass, along with every check in `.orbit/config.toml`.
4. The task list's Work tab shows no review tasks, and each landed task that has been reviewed shows its lens strip.
5. Flow shows the Orbital, Metro and Trace tabs in 2D and 3D, all drawn from one view model per tab, with tests on each view model.
6. The plan's record sets `status: done`.

## Inputs in the repository

- `design/web-redesign/BRIEF.md`: this brief.
- `design/web-redesign/orbit.css`: the tokens and component classes. This file is the source of truth for colours, type, spacing and component class names, and it replaces `web/src/app/theme.css`. `alt.css` adds the classes for the Work and Reviews tabs and the Flow pages.
- `design/web-redesign/*.html`: reference markup for each screen, opened in a browser from that folder. Copy the structure and classes, not the inline sample data. The `flow3d-*.html` pages load `three-bundle.js`, a prebuilt Three.js for the mockups only. The client installs Three.js from npm.
- `design/web-redesign/screenshots/*.png`: the visual targets.
- `docs/web/`: what the client does today. That behaviour is kept unless a decision below changes it.
- `docs/plans/00060-feature-web-frontend.md`: the plan this one amends.

## Decisions

**Shell and look**

1. A three-column grid: a 264px left sidebar (workspaces, sessions, batches), the conversation, and a 360px right panel. Below 1100px the right panel becomes a drawer, and below 760px the sidebar does too. (Over keeping the TUI's window layout: it carries a terminal's limits into the browser.)
2. Light and dark themes come from one set of semantic CSS variables in `orbit.css`. The client follows `prefers-color-scheme`, a sidebar Theme button overrides it, and the choice is kept in `localStorage`. (Over dark only: decision 15's single theme.)
3. Type uses the font stacks in `orbit.css` with no bundled font files. Inter and JetBrains Mono are used where installed, otherwise the system fonts. (Over shipping font files: a new asset to serve, for little gain.)
4. Monospace only for code, paths, commands and ids. The conversation is a 760px column at 15px.
5. Status always shows as an icon shape, a colour and a word, never colour alone. The emoji and Braille glyphs become the `.status` icons in `orbit.css`.
6. Decision 22 is narrowed to behaviour: same commands, same refusals, same keys, a different look. (Over keeping it whole: it forbids the redesign.)

**Navigation and keys**

7. Workspaces, sessions and batches live in the sidebar. The pickers (`ctrl+p`, `alt+w`) stay, as quick switchers over the same lists.
8. The sidebar lists the current workspace's sessions only. (Over a tree of every workspace: more to build, and today's picker is per workspace too.)
9. Every key in `docs/web/keys.md` works as it does today. The footer of key hints is removed. Buttons and menu items show their key as a kbd badge and in their tooltip, and `?` opens a sheet listing every key by group. (Over keeping the footer as a setting: it's the clutter being removed, and `?` covers it.)
10. New keys: `alt+v` switches the centre between Conversation and Flow. In Flow, `1`, `2` and `3` pick Orbital, Metro and Trace, `v` switches 2D and 3D, `j` and `k` step through items, and `enter` opens the selected item in the right panel. None of these keys is taken today.

**Conversation and decisions**

11. Tool calls collapse into one group per message, one line per call. The full call opens in an inspector drawer that replaces the right panel, as the TUI's detail pane does.
12. Approvals are cards first. A held call shows as a decision card at the end of the conversation, with labelled buttons and their keys (`a`, `h`, `d`). If the card is out of view when it arrives, the modal opens as today, so a held call can't go unseen. (Over modal first: it interrupts more than it needs to.)
13. Confirms (reset, release hold, delete batch) stay modal, with Cancel focused.

**Work and reviews**

14. The right panel's task list has three tabs: Work (`queued_as` `task`), Reviews (`queued_as` `review`) and Checks (check sets and their runs).
15. Fix tasks indent under the task in their `fixes` field.
16. A reviewed task carries a lens strip: one square per lens (F B T L S P), coloured clean, finding or blocking, with a spinner while it runs and a dashed outline while it waits, then an arrow to M for the merge pass.
17. The Reviews tab groups reviews by the task they reviewed, and shows each finding with its outcome.

**Data the client needs (protocol)**

18. Protocol changes are additive only: new optional fields and new events. Existing fields, events and commands don't change, and an older client ignores what it doesn't know. The TUI needn't show the new data. (Over a version bump with breaking changes: other clients would break.)
19. A review task names the task it reviewed.
20. Findings reach frontends with their lens, whether they block, their outcome (the existing `FindingOutcome`) and the task filed for them, if any.
21. A task says when it started and ended, and so do its verification and its review. Usage per task already carries tokens.
22. Tasks from before the upgrade have no times. Trace leaves them out and says how many it left out.

**Flow view**

23. Flow has three tabs in this goal: Orbital (`1`), Metro (`2`, the default) and Trace (`3`). Trust zones waits for habitats (see Out of scope). (Over building Trust zones now: there are no habitat users to draw.)
24. Each tab has one view model: pure functions in `web/src/view/` from client state to nodes, edges and spans. Both renderers draw from it, so keys, filters and selection behave the same in 2D and 3D, and layout is tested without rendering.
25. 2D is SVG. 3D uses Three.js, pinned as a new dependency, and is lazy-loaded the first time a 3D tab opens. Colours come from the CSS variables, and labels are HTML pinned to points in the scene. (Over 3D in CSS transforms: it can't draw tubes, glow or depth well.)
26. 2D is the default. `v` switches to 3D, and the choice is kept in `localStorage`.
27. Without WebGL, the 3D switch is disabled, with the tooltip `3D needs WebGL`. With `prefers-reduced-motion`, the scene doesn't auto-rotate and nothing pulses or moves.
28. In 3D the scene turns slowly until it's first touched. Dragging orbits, scrolling zooms, and double-clicking an item selects it and flies the camera to it.
29. Filters are chips in the tool row: All, Work, Review and Needs attention. Needs attention means failed, gave up, held, or waiting on the user.
30. Selection is shared between the Flow tabs, the task list and the conversation.
31. Orbital draws only the stages Orbit has today: Code, Verify, Lenses and Merge pass. Prove and Hidden scenarios rings join when those features land.
32. Metro's stations are Draft, Code, Checks, Land, Lenses, Merge pass and Done. Fix lines branch from the station that filed them.
33. Trace draws one row per landed task and one column per gate, a sentence saying why merges are held (when they are), and a span waterfall. In 3D a span's height is its task's tokens.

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

## Keep

- `web/src/state/`, the link and the existing protocol types. The changes there are additive only (decision 18).
- The key layers in `web/src/control/`. They gain only the keys in decision 10.
- Every command the client sends, and the wording of every refusal.
- The landmark and label names the Playwright journeys query, such as complementary "Sidebar", region "Task list" and list "Working", unless a decision here renames them.
- `orbit web` and the relay.

## Suggested phases

The planner decides the tasks. This is the order that lets each phase land on its own:

1. The shell and conversation: tokens, the grid, the sidebar, conversation entries, tool groups, the inspector, decision cards, dialogs and the shortcut sheet. No protocol change.
2. The Work, Reviews and Checks tabs, with fix-task indenting. No protocol change. Reviews group by `origin` until phase 3.
3. The protocol data in decisions 19 to 21, then lens strips and grouping reviews by task.
4. Flow in 2D: the view switch, the view models, then Metro, Trace and Orbital.
5. Flow in 3D for the same three tabs.

## Out of scope

- The Trust zones tab: it needs habitats, which aren't built.
- The Prove and Hidden scenarios stages in any tab, and provers drawn as moons: they need proven findings and hidden scenarios.
- The replay bar shown in the mockups: it needs the event log replayed into the client, which is a goal of its own.
- A pipeline board view.
- A phone-specific layout beyond the drawers in decision 1.
- Any change to the TUI.

The mockups show these deferred pieces, because they draw the end state. The coder leaves them out.

## Design reference

The current client (plan 00060, decision 15) copied the TUI's layout, monospace type, box borders and footer of key hints. Decision 22 then held it to differing from the TUI only where the browser forces it. That rule got parity, but it also carried over a terminal's limits a browser doesn't have: everything is one font size and weight, state is shown as glyphs (`◜ ✅ ❌ ⏳`), pickers are modal lists instead of navigation, and the footer lists about 25 keys at once.

## Design direction

The target look is the Claude app: a project chat with a coordinator, a list of threads, inline cards and decision cards, warm neutral surfaces, and clean light and dark themes. Orbit maps onto that shape almost one to one. The planner is the coordinator, agents and tasks are the threads, and approvals are decision cards. The design borrows the shape and feel, not Claude's brand: Orbit keeps its own name, logo and an indigo accent.

Principles:

1. **Navigation is persistent, not modal.** Workspaces, sessions and batches live in a left sidebar. The TUI's pickers (`ctrl+p`, `alt+w`) still open, as a quick switcher that filters the same list.
2. **Reading first.** The conversation is a centred column about 760px wide, in a 15px proportional font. Monospace appears only for code, paths, commands and ids.
3. **State has shape and colour.** Every status gets an icon shape plus a colour plus a word, never colour alone. Emoji and Braille spinners (`✅ ❌ ⏳ ◜`) become drawn icons and a CSS spinner.
4. **Quiet by default, detail on demand.** Tool calls collapse into a group per message, with one line per call. The full call opens in an inspector drawer, as the TUI's detail pane does.
5. **Decisions are cards.** Anything that waits on the user (an approval, a confirm, a take-over, make-active) shows as a card in the conversation with labelled buttons and their keys, and as a modal only where the TUI blocks.
6. **Keys stay, the footer goes.** Every TUI key keeps working (with decision 14's `alt` swaps). Buttons show their key in a tooltip or a `kbd` badge; `?` opens the full sheet.
7. **One set of tokens.** Light and dark come from the same semantic variables, following `prefers-color-scheme` with a manual override.

## Layout

The page is a three-column grid: a 264px sidebar, the conversation, and a 360px panel. Each column replaces a group of TUI windows.

- **Left sidebar (navigation).** Brand and connection pill, the workspace switcher, New session, then Sessions, Workspaces and Batches lists. At the foot: Reports, Theme, Disconnect.
- **Centre (conversation).** A 56px top bar with the session name, run and merge-hold pills, Stop run, Triggers, a `⋯` menu (Stop turn, Reset, Release hold) and the panel toggle. Under it the tab pills, then the timeline, the working strip and the composer.
- **Right panel (tasks and run state).** A header with Tasks and Run views, the session's spend and the Run button. Tasks view: the Tasks card, then Verification, Agents and Usage cards. The Run view puts Verification first for long check runs. The inspector replaces this panel while a call is open.

`h`/`j`/`k`/`l` still move between the same windows in the same order: prompt, conversation, detail, task list, verification, agents. The selected window gets a 2px accent focus ring instead of a box border.

Below 1100px the right panel becomes an overlay drawer; below 760px the left sidebar does too, so the conversation always keeps its column.

### Views and the task panel

A switch in the top bar picks what fills the centre: **Conversation** (the default) or **Flow**. Selection is shared, so a task picked in either one opens in the right panel.

The problem they solve: every landed commit queues six lens reviews (fit, bugs, tests, logic, security, performance), and a merge pass when any lens reports findings. Two landed tasks put about fourteen review rows in a flat task list, and the coding work gets lost among them.

The common building block is the **lens strip**: one small square per lens (F B T L S P) coloured clean, finding or blocking, with a spinner or dashed outline while it runs or waits, then an arrow to M for the merge pass. A whole review reads in about 150px, so it can sit on the task it reviewed instead of taking seven rows.

The right panel splits into **Work**, **Reviews** and **Checks** tabs. Work shows only tasks the user or planner queued. A landed task carries its review's lens strip, its finding count and the fixes filed (`→ fixes #14, #15`); fix tasks indent under the task whose review filed them, with blocking marked in red. A pipeline row at the top counts Draft, Queued, Coding, Verifying, Held and Landed.

![Work tab with lens strips and fix tasks under the reviewed task, light](screenshots/07-alt-a-work-list-light.png)

Mockup: `alt-a-work.html`.

The Reviews tab groups review tasks by the commit they reviewed. Each group shows its lens strip and its findings with outcomes: filed as a task, merged into one, or dismissed with the merge pass's reason. Super reviews and set reports show as their own groups. Review slots in use show in the panel header.

![Reviews tab grouped by commit, with findings and outcomes, dark](screenshots/08-alt-a-reviews-tab-dark.png)

Mockup: `alt-a-reviews.html`.

## Mockups

The mockups are static HTML built on `orbit.css`, rendered at 1440×900 in Chromium. The data is invented but uses the protocol's real words. The HTML and CSS are in `design/web-redesign/`, and the screenshots are in `design/web-redesign/screenshots/`.

### Today

The current web client, rendered from its own Playwright control-plane script at the same size.

![The current TUI-style web client](screenshots/00-current-web-client.png)

### Session, light

The main view: sidebar navigation, a planner exchange, a running task card, an agent's collapsed tool calls, an orbit request, a held tool call as a decision card, the working strip and the composer with its settings chips. Mockup: `session.html`.

![Session view, light theme](screenshots/01-session-light.png)

### Session, dark

The same view from the same CSS with `data-theme="dark"`.

![Session view, dark theme](screenshots/02-session-dark.png)

### Inspector

The detail pane as a drawer: the selected Edit call's diff with line numbers, and Copy (`y`).

![Inspector drawer with an Edit diff, dark theme](screenshots/03-inspector-dark.png)

### Task editor

The seven fields as a dialog. Role, effort and tool access are segmented pickers, and the model shows its resolved id muted.

![Task editor dialog, light theme](screenshots/04-task-editor-light.png)

### Shortcut sheet

`?` lists every key by group, which replaces the always-on footer.

![Keyboard shortcut sheet, dark theme](screenshots/05-shortcuts-dark.png)

### Batch view

A batch as a page: counts, a stacked progress bar, the repository table with an Open session action, and the toast shown as another batch finishes. Mockup: `batch.html`.

![Batch view, light theme](screenshots/06-batch-light.png)

## The Flow view

*Where this section or its mockups differ from decisions 23 to 33, the decisions win. Trust zones, the replay bar and the Prove and Hidden scenarios stages are deferred, and the tabs in this goal are numbered `1` to `3`.*

Flow fills the centre with a picture of the session's agent workflow. The mockups have four tabs that show the same session in four ways: Orbital, Metro, Trust zones and Trace. Metro is the default. Each tab has a **2D** drawing for everyday work and a **3D** scene for overviews, demos and wall displays, and `v` switches between them.

What every tab shares:

- **Filters.** All, Work, Review and Needs attention, as chips in the tool row.
- **Selection.** The selected item follows you between tabs, and into the right panel and the conversation.
- **Replay (deferred).** A bar along the bottom scrubs the session from Orbit's event log. An amber tick marks when merges were held.
- **Proposed agents (deferred).** The mockups also draw agents proposed in other design docs: provers, the scenario writer and hidden component tests, and habitat users. Leave them out.

All the mockups show the same moment:

- Task #7 landed. Its security lens reported F1 as blocking, and a prover proved it.
- The merge pass filed #14, which carries the proof, and #15. Merges wait for #14.
- \#8 landed, but hidden scenario S3 failed, so #16 is fixing it from the scenario's behaviour sentence alone.

### Orbital: the session at a glance

The plan is the core, each task is a spoke, and the rings going outward are the stages. A task's line grows outward as it passes gates. Dashed amber arcs jump from a merge pass back to the Code ring, where the fixes start. In 3D it becomes an **orrery**: each reviewed task gets a tower of six lens blocks. It's at its best for a whole session at a glance, and weak at exact times or more than about 15 tasks. Mockups: `flow-1-orbital.html`, `flow3d-1-orrery.html`.

![Orbital, 2D (dark)](screenshots/11-flow-orbital-dark.png)

![Orbital in 3D, the orrery (dark)](screenshots/18-3d-1-orrery.png)

### Metro: each task's route (default)

Each task is a line through the same stations, from Draft to Done. A thick line has been travelled and a dotted one is still ahead. Fix lines branch from the station that filed them, and capacity chips show the shared limits: the check slot and review slots. In 3D it becomes a **time tunnel**: `main` is the trunk, each task leaves it and rejoins it when it lands, and work and reviews ride separate rings so reviews never crowd the work. It's the default because its rows behave like the task list and it scales to many tasks. Mockups: `flow-2-metro.html`, `flow3d-2-tunnel.html`.

![Metro, 2D (light)](screenshots/12-flow-metro-light.png)

![Metro in 3D, the time tunnel (dark)](screenshots/19-3d-2-tunnel.png)

### Trust zones (deferred)

Bands are the Unix users from the habitats design, and a side panel lists what the selected agent can and can't see. In 3D it becomes a habitat tower. Not built in this goal; shown for the end state only. Mockups: `flow-3-zones.html`, `flow3d-3-tower.html`.

![Trust zones, 2D (dark)](screenshots/13-flow-trust-zones-dark.png)

![Trust zones in 3D, the habitat tower (dark)](screenshots/20-3d-3-tower.png)

### Trace: why it's slow or held

A matrix shows one row per landing and one column per gate. Beside it, one sentence says why merges are held, and below it is a waterfall of the telemetry spans Orbit already emits, with the critical path outlined. In 3D it becomes a **skyline**: a span's length is its wall time and its height is the tokens it used, and the critical path is a glowing wire across the rooftops. It answers "why is this slow" and "what is expensive". Mockups: `flow-4-trace.html`, `flow3d-4-skyline.html`.

![Trace, 2D (light)](screenshots/14-flow-trace-light.png)

![Trace in 3D, the skyline (dark)](screenshots/21-3d-4-skyline.png)

The 3D pages default to dark; add `#light` to the URL for the light theme.

![The 3D tower in the light theme](screenshots/22-3d-tower-light.png)

### 2D and 3D

Both renderers draw from one view model per tab, built from state by pure functions in `web/src/view/`. Keys, selection and filters therefore work the same in both, and the layout can be tested without rendering. The 2D tabs are SVG. The 3D tabs use Three.js, with colours taken from the CSS tokens and labels as HTML pinned to points in the scene, so the text stays crisp.

- **Weight.** Three.js with orbit controls is about 690 KB minified, roughly 175 KB gzipped. It loads only the first time someone opens a 3D tab.
- **Fallback.** Without WebGL, or with reduced motion set, the tab stays in 2D, and auto-rotation and moving packets are off.
- **Keys.** `j` and `k` step through items in the same order in both. Dragging orbits the scene, scrolling zooms and a double-click flies to an item.

## Design tokens and components

`orbit.css` holds the tokens and every component in the mockups, and replaces `web/src/app/theme.css`. Components read only semantic variables (`--bg-surface`, `--fg-muted`, `--running`), never palette values, so dark mode is one block of overrides. Read the values from the file; this table is a map of it.

| Group | Tokens | Values |
| --- | --- | --- |
| Surfaces | `--bg-app`, `--bg-sidebar`, `--bg-surface`, `--bg-raised`, `--bg-user`, `--bg-code` | Warm neutrals: light `#f6f5f2` to `#ffffff`; dark `#161513` to `#2b2a27` |
| Text | `--fg`, `--fg-muted`, `--fg-faint` | `#1f1d1a` / `#6f6a61` / `#8b867c`; dark `#ecebe8` / `#a8a49c` / `#7d7970` |
| Accent | `--accent`, `--accent-soft`, `--focus-ring` | Indigo `#4f46e5`; dark `#8b8cf8` |
| Status | `--ok`, `--warn`, `--danger`, `--error`, `--running`, `--idle`, each with `-soft` | Green, amber, orange, red, accent, gray |
| Roles | `--role-1` … `--role-6` | Six hues, picked by a stable hash of the role name |
| Type | `--font-sans`, `--font-mono`, `--text-xs` … `--text-xl` | Inter and JetBrains Mono; 12 to 18px, 15px conversation body |
| Shape | `--space-1` … `--space-8`, `--radius-sm` … `--radius-xl`, `--shadow-sm/md/lg` | 4px grid; 6 to 20px radii |
| Layout | `--nav-w`, `--panel-w`, `--reading-w` | 264px, 360px, 760px |

### Status icon

One element, one class per task or step state. Each state differs in shape as well as colour, so it reads without colour vision.

| TUI glyph | State | Class |
| --- | --- | --- |
| `✅` | completed, passed | `.status.done` |
| `❌` | error, failed, gave up | `.status.failed` |
| `⏳` | pending, queued | `.status.pending` |
| `◜` | running, verifying | `.status.running` |
| `🛑` | stopped, cancelled | `.status.stopped` |
| `⏩` | skipped | `.status.skipped` |
| (none) | draft | `.status.draft` |

The other components (tool call group `.tools`/`.tool`, decision card `.decision`, composer `.composer` and `.chip`, the shell grid, sidebar items, pill tabs, task rows with the fix-task tree line, steps, meters, agent rows, the diff view, dialogs, form fields, segmented pickers, menus, toasts and tables) are all defined in `orbit.css`, with the lens strip and Flow classes in `alt.css`.

## Interaction, live updates and accessibility

**Keys.** The key layers in `web/src/control/` stay as they are, so `keys-parity.test.ts` keeps holding parity. What changes is how keys are shown: a `kbd` badge on buttons and menu items, the key in each tooltip, and the `?` sheet. The footer is removed (decision 9).

**Focus.** The selected window gets the focus ring; an activated list marks its row with `aria-current` and the accent tint. The conversation's marked entry gets a 3px accent bar where the TUI draws `▌`.

**Live state.** Running icons and the working strip animate in CSS only, so a tick redraws nothing, as today. A tab with new output gets an amber dot instead of `*`; a running role gets a pulsing accent dot instead of `●`. Toasts carry batch finishes and refusals that nothing else shows.

**Decisions.** An approval shows as a card at the end of the conversation and as a count on the tab, and `a`/`h`/`d` work wherever focus is, as today. If the card is scrolled out of view when it arrives, the modal opens, so a held call can't go unseen. Confirms (reset, release hold, delete batch) stay modal, with Cancel focused.

**Accessibility.** Text contrast is at least 4.5:1 in both themes. Status never relies on colour alone. `prefers-reduced-motion` stops the spinners. The landmarks and labels the Playwright journeys query (`complementary "Sidebar"`, `region "Task list"`, `list "Working"`) keep their names, so the journeys mostly keep passing.

## Appendix: capability inventory

The redesign keeps all 18 concepts in `docs/web/` and every key in `docs/tui/keys.md`. The table maps each one from where it is today to where it goes. The commands sent and the refusals shown don't change.

| Capability | Keys | Today (TUI-style web client) | Redesign |
| --- | --- | --- | --- |
| Connect, reconnect, lost / stopped / refused modals, Disconnect | — | Status line under the frame, modals | Status pill in the sidebar header; amber "Reconnecting…" banner over the composer; same modals, restyled as dialogs |
| Workspace picker: switch, add by path or URL (explorer), remove | `alt+w`, `x` | Modal list | Sidebar Workspaces list with a running dot; `alt+w` opens a quick switcher; Add opens the explorer dialog; Remove sits in the row's menu |
| Session picker: resume, view read-only, switch, new, rename, delete | `ctrl+p`, `r`, `x` | Modal list | Sidebar Sessions list (active one tagged); New session button; `ctrl+p` quick switcher; rename and delete in the row's menu |
| Conversation timeline: prompts, messages, task headers, notices, refusals, consultations, paging back | `enter`, `j`/`k`, `esc` | Monospace log with `▌` gutter mark | Chat column: user bubbles, named agent messages with avatars, task cards, notices; marked entry gets an accent bar |
| Tool calls and orbit requests | `enter` | One glyph line each | Collapsible group per message; one row per call with its result (`88 lines`, `+14 −2`, `exit 1`); orbit requests as a chip line |
| Working row and turn rules | — | Muted lines | Live strip above the composer; turn rule as a thin divider with duration and tokens |
| Thinking and final answers | `t` | Dim text | Italic muted messages; `t` hides them |
| Detail pane: full call, diff, copy | `J`/`K`, `tab`, `y` | Pane under the conversation | Inspector drawer replacing the right panel; diff with line numbers; Copy button |
| Tabs: All, roles, trigger tabs, temporary agent tabs, running and unread marks | `tab`, `shift+tab`, `alt+t` | Text strip with `●` and `*` | Pill tabs: live dot, unread dot, separators between roles, triggers and temporary tabs |
| Prompt: whom it talks to, busy, read-only, refusals | `i`, `enter`, `esc` | Box with title | Rounded composer with a recipient chip; busy and refusals shown under it |
| Settings line and pickers | `ctrl+o`, `ctrl+l`, `ctrl+y`, `ctrl+e` | Text line | Chips in the composer; each opens a menu at the chip |
| Task list: rows by id, fix tasks, details, follow and hold, accept, remove, edit, lanes, why it ended, spend | `a`, `x`, `enter`, `f`, `L`, `ctrl+b` | Sidebar list with emoji | Tasks card: status icon, title, role tag, meta line, red reason; fix tasks on a tree line; Accept button on drafts; row menu; spend in the panel header |
| Task editor (seven fields) | `enter` on a row or `+ new task` | Modal form | Dialog with segmented pickers, model ids muted, web access checkbox |
| Verification steps, set output | — | Panel | Verification card with durations; failing output in a code block |
| Usage limits and usage by role | `u` | Panel, modal | Usage card with meters (green, amber from 75%, red from 90%); "by role" opens the modal |
| Agents pane: list, cancel | `c` | Panel with `✕` | Agents card with avatar, task, state, cost, cancel button |
| Review status, merge holds | `ctrl+f` | Pane foot, list title | Agents card subtitle; amber "Merges held" pill in the top bar |
| Run, stop run, stop turn, reset, release hold | `ctrl+r`, `ctrl+s`, `ctrl+x`, `alt+n`, `ctrl+f` | Toolbar of boxed buttons | Run (accent) in the panel header; Stop run in the top bar; the rest in the `⋯` menu; confirms as dialogs |
| Triggers: super review, knowledge review, sweep, overview | `ctrl+g`, `ctrl+d`, `ctrl+u`, `ctrl+a` | Triggers menu | Triggers menu in the top bar, each item showing its key; hidden items follow the same rules |
| Approvals: consultations, held tool calls, queue | `a`, `h`, `d` | Modal | Decision card in the conversation plus a count badge; the modal stays as the fallback when the card is off screen |
| Reports: list, read, copy, delete | `ctrl+k`, `enter`, `y`, `x` | Modal list | Reports page from the sidebar: list on the left, rendered markdown on the right |
| Read-only views, make active, take over | `enter`, `y`/`n` | Prompt note, modal | Banner over the composer with a Make active button; take-over as a decision card |
| Storage halt | `enter`, `esc` | Modal and red line | Red banner over the composer with Try again; modal for the explanation |
| Batches: list, start from files, view, stop, stop now, resume, delete, open session, finish toast | `s`, `S`, `r`, `x` | Picker rows, view over picker | Sidebar Batches with a progress bar; batch page with counts, stacked progress bar and repository table; start dialog takes dropped files; toast |
| Hide the sidebar | `ctrl+b` | Hides the sidebar | Collapses the right panel. The left sidebar has no key of its own. |
| Key hints footer | — | Always-on footer, about 25 keys | `kbd` badges on buttons and menus; `?` opens the shortcut sheet |

Nothing in this table adds a command. Where the Redesign column and the decisions differ, the decisions win.

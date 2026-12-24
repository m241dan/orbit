---
type: concept
title: The web app's shell
description: The web app's page in three columns, the nav on the left with the brand, the connection pill, the workspace switcher, the sessions, workspaces and batches, and Reports, Theme and Disconnect at its foot, collapsing to a 56px rail of icons by `alt+b` or its toggle, kept in localStorage, the conversation in the centre under the top bar of the session's name, its running and merge-hold pills and its actions, and the sidebar on the right under its header of the Work, Reviews and Checks tabs, the spend and Run, or the open detail pane in its place, the panel hidden while the batch or reports page shows; the light and dark themes following the system or the Theme button, kept in localStorage; and the drawers below 1100px and 760px wide.
covers:
  - web/src/app/orbit.css
  - web/src/app/alt.css
  - web/src/app/shell.css
  - web/src/app/app.css
  - web/src/app/App.tsx
  - web/src/ui/Frame.tsx
  - web/src/ui/TopBar.tsx
  - web/src/ui/PanelHead.tsx
  - web/src/ui/Kbd.tsx
  - web/src/view/keys.ts
  - web/src/ui/Nav.tsx
  - web/src/ui/NavLists.tsx
  - web/src/ui/Dropdown.tsx
  - web/src/ui/NavRail.tsx
  - web/src/state/navRail.ts
  - web/src/control/nav-keys.ts
  - web/e2e/navRail.spec.ts
  - web/src/app/nav.ts
  - web/src/view/nav.ts
  - web/src/view/topBar.ts
  - web/src/view/theme.ts
  - web/src/app/theme.ts
  - web/src/link/preferences.ts
  - web/src/link/media.ts
  - web/src/state/link.ts
  - web/e2e/layout.spec.ts
  - web/e2e/sidebar.spec.ts
  - web/src/ui/Icon.tsx
  - web/src/view/clock.ts
  - web/src/view/wording.ts
---

# The web app's shell

The web app lays its page out in three columns, as the redesign's mockups do (see
[the web redesign](../plans/00064-feature-web-redesign.md), decisions 1 and 34): the nav, 264px
wide, on the left; the centre; and the right panel, 360px wide, on the right. The right panel holds
the sidebar, or, while the [detail pane](detail-pane.md) is open, its inspector in the sidebar's
place. `ctrl+b` hides the sidebar, the centre taking its width (see
[Hiding the sidebar](task-list.md#hiding-the-sidebar)), but the open detail pane shows even then.
While the batch page or the reports page shows, the right panel is hidden, sidebar or inspector,
the page taking its width (decision 48).
The [disconnected page](connection.md#disconnecting) shows alone, centred under the
brand, without the columns, as the page does before `/config.json` is read.

## The nav

The nav (`<nav aria-label="Workspaces and sessions">`, `Nav` in
`web/src/ui/Nav.tsx`) shows the brand, the logo and `Orbit`, with the connection pill
beside it, saying how the link stands in a word and a colour: `connected` (green),
`connecting…` before the link reports and `reconnecting…` while it's retried (amber), and
`disconnected` once it won't be retried (red), from `describeLinkPill` in
`web/src/state/link.ts`. While the link is retried, a banner over the composer says the control plane's URL (see
[Connecting the web app](connection.md)). Under the brand come the lists, as the redesign's
`session.html` lays them out (decisions 7 and 8), each row doing what the same row of a picker
does (see [the pickers](pickers.md#in-the-nav)):

- **The workspace switcher**, the open workspace's avatar initials, name and path, or `Choose a
  workspace` before one is open; a click opens the workspace picker, as `alt+w` does.
- **New session** and a search button, once a session is viewed, as `ctrl+p` works: `New session`
  opens the session picker on its name box, as `enter` on its `New session` row does, and search
  opens the session picker.
- **Sessions**, only once a workspace is open: that workspace's sessions in the session picker's
  order, each with its name, an `active` pill on the workspace's active session, how long ago each
  other was last active (see [the pickers](pickers.md#in-the-nav)), and `aria-current="page"` on
  the session viewed. A click picks it; one the picker can't open is
  disabled. Each row's `⋯` menu holds Rename and Delete, enabled as the picker enables them. A pick
  refused says why under the heading.
- **Workspaces**, the workspaces the workspace picker lists (those no batch holds), each with an
  avatar of its initials, its hue one of the six role colours, picked from its name, and a
  spinner, `Agents running`, while agents run there, its whole ring drawn, a track in the strong
  border colour under its turning accent arc, so it shows on the nav in both themes; a click opens its session picker, and its `⋯` menu's Remove
  asks the workspace picker's remove question. Last, `Add a path or URL…` opens the explorer.
- **Batches**, each batch with its name, how many of its repositories are done of all (`3/10`) and
  a bar of its repositories by state, done, running, stuck and failed, with queued and waiting
  ones left as the bar's track; a click opens its batch view (see [Batches](batches.md#in-the-nav)), and the batch it shows has
  `aria-current="page"`, as the session viewed does. `No batches yet.` while there
  are none.

The lists are inert while a picker or anything else covers the page, as a modal's background is.
`describeNavLists` in `web/src/view/nav.ts` derives them from a `NavSource`, the slices of the
app's state they read (the workspaces, batches, place, agents, pickers, the nav's note and whether
anything covers the page), which `readNavSource` takes from the state, with the initials, the hue
and a batch's count and bar; `useNavLists` in `web/src/app/nav.ts` keeps the lists it gave before
while the source's fields are the same, the type checker holding its dependencies to them; `useNavActions` in
`web/src/app/nav.ts` wires them to the pickers' controllers, the same actions across renders, each
closing the drawer first (`wrapClosingDrawer`, over every action) and then acting on the state the
controller reads at the click; and `NavListing` in
`web/src/ui/NavLists.tsx`, a `React.memo`, lays them out, so a transcript event or a streamed
delta renders no row. At its foot:

- **Reports**, with its key, `ctrl+k`, opens the workspace's reports as `ctrl+k` does, disabled
  while they can't open (see [Reports in the web app](reports.md)).
- **Theme**, saying the choice, `System`, `Light` or `Dark`, steps it on to the next, in that
  order round.
- **Disconnect** closes the link and shows the disconnected page, as a lost modal's `Disconnect`
  does.

## The nav rail

The nav collapses to a 56px rail of icons, as the redesign's Flow mockups draw it
(`design/web-redesign/flow-1-orbital.html`; decision 13 of
[the web UI tweaks](../plans/00066-feature-web-ui-tweaks.md)), the centre taking the width. The
button at the nav's top, `Collapse nav`, beside the connection pill, collapses it, and the
rail's, `Expand nav`, at its top, shows it in full again; so does `alt+b`, a key of the web app's
own (see [The web app's keys](keys.md)), anywhere no picker or
modal is open, not while typing. Top down, the rail holds the logo; the open workspace's 34px
badge of its initials, or `+` before one is open, opening the workspace picker as the switcher
does; Sessions, opening the session picker as `ctrl+p` does; Batches, opening the workspace
picker, which lists the batches; New session, opening the session picker on its name box, as
the full nav's does; then, at its foot, Reports, Theme and the connection pill as its dot alone.
Each icon has its plain name as its `aria-label` (`Sessions`, `Reports`, `Theme`, the
workspace's name on the badge), and its tooltip adds its key where it has one, or the theme
chosen (`Sessions (ctrl+p)`, `Reports (ctrl+k)`, `Theme: System`), where Batches and New session
have their name alone. Sessions and New session are disabled until a session is viewed, as the
full nav's are hidden. While a picker covers the page, the rail's top icons (the badge,
Sessions, Batches and New session) are inert, as the lists are; its foot's Reports, Theme and
pill stay usable, as the full nav's foot does.

The mode is app state, `navMode` in `web/src/state/app.ts`, `full` or `rail`
(`web/src/state/navRail.ts`), set by the `navModeChosen` event, which carries the mode its
controller chose and kept, and kept across a reconnect.
`NavRailControl` in `web/src/control/nav-keys.ts` binds `alt+b` last among the page's keys, so a
picker or a modal leaves it unbound, and writes the next mode to the browser's storage under
`orbit.navRail` (`NAV_RAIL_KEY`) through the `Preferences` port, as the theme is kept; `App`
reads it there as it starts. Below 760px, where the nav is a drawer, the toggle does nothing and
keeps nothing, as `NavRailControl` reads the width through the `Media` port, its button is hidden,
and the drawer shows the nav in full even with a rail kept. `Frame` marks the mode on `.app` as
`data-nav-mode`; `shell.css` narrows `--nav-w` to 56px under it only at 760px and wider, and
`NavRail` in `web/src/ui/NavRail.tsx` lays the rail out in place of the full nav.

## The centre and the sidebar

The centre (`<main>`) holds what the window shows: `Connecting…` until the control plane
welcomes the app, then the workspaces served until one is open, then the session's conversation
and the composer, with the banners over it; the composer's note says `Press ? for shortcuts`
(see [The shortcut sheet](keys.md#the-shortcut-sheet)). `alt+v`, or the top bar's switch, puts
[Flow](flow.md) in place of the conversation's tabs, timeline, working row and composer, the
banners still showing under it, and the nav and the right panel staying as they are (decision 65). Two pages fill the centre column over
what it shows while they're open, the nav kept beside them (decision 39): the
[batch view](batches.md#the-batch-view), the workspace picker hiding while it shows, and
[the reports](reports.md), their list with the report shown beside it. Each takes the right
panel's width too: while one shows, the right panel is hidden, the sidebar or the inspector, and
closing it puts the panel back as it was, the sidebar shown or hidden as `ctrl+b` left it, or the
inspector (decision 48). A page leaves the `sidebar` state `ctrl+b` toggles alone; it only hides
the column. The sidebar
(`<aside aria-label="Sidebar">`) holds its header, the [task list](task-list.md), the
[panels](panels.md) and the [agents pane](agents-pane.md), and shows only while a session's
workspace is open. The open [detail pane](detail-pane.md) takes the sidebar's column in its place
(`RightPanel` in `App.tsx`), even while `ctrl+b` hides the sidebar, and closing it shows again
what the column showed before. While neither shows, or while a page shows, the columns'
`data-panel` is `closed` (`isRightPanelShown`, with `isPageShown`).

## The top bar and the panel header

While a workspace is open, the centre starts with a 56px top bar (`header.topbar`,
`web/src/ui/TopBar.tsx`), above the conversation's tabs: on a narrow window the nav's menu button
at its left, then the session's name as the page's `h1`, the segmented switch between
`Conversation` and `Flow` (`fieldset.views`, labelled `View`), each its icon and label, the view
shown pressed, each tooltip naming `alt+v` (see [Flow](flow.md#the-switch)), a running pill while
the session viewed runs, `2 agents`, titled `Run in progress · 2 agents` (see
[Running, stopping and resetting](running.md#the-running-pill)), and an amber `Merges held: stress
failed` pill while merges are held (`wordHoldPill` in `web/src/view/tasks.ts`). At its right, in
a toolbar labelled `Actions`: Stop run, its icon and label, the Triggers button, a bolt, the label
`Triggers` and a chevron, opening its menu, a `⋯` menu of Stop turn, Reset and, while merges are held, Release hold,
and the sidebar toggle, `Toggle sidebar`, which hides the sidebar or shows it again as `ctrl+b`
does (see
[Running, stopping and resetting](running.md)). The pills never shrink: on a narrow centre the
session's name gives way first, cut with an ellipsis, so `Merges held: stress failed` shows in
full at 1440px (decision 56). The toolbar's buttons carry no key badges, their keys said in their
tooltips (decision 63); Stop run and Triggers show their labels beside their icons, and the bar's
padding and gaps are tighter than the mockup's, so on the 816px bar of a 1440px window everything
fits, the session's name giving way first beside the labelled switch and both pills (decision 12
of the web UI tweaks, revising the web redesign's decision 80).

The sidebar opens with its header (`.panel-head`, `web/src/ui/PanelHead.tsx`), fitting the
sidebar's 360px: the Work, Reviews and Checks tabs on one line, Work and Reviews with their counts
as small badges, `Work 7`, `Reviews 3` (see [The web app's panels](panels.md)), what the session
has spent, cut with an ellipsis where the tabs and Run leave it no room, its tooltip saying it
whole (see [The task list](task-list.md#what-the-session-has-spent)), and the accent Run button,
its key in its tooltip only, so the spend shows whole beside the tabs at 360px. While Run isn't
offered, as while the run works, it still looks enabled, marked `aria-disabled`, and a click does
nothing, as `ctrl+r` does then.
The top bar's Stop run and sidebar toggle end their tooltips with their keys, named as
[the keys](keys.md) name them, `Stop run (ctrl+s)`, `Toggle sidebar (ctrl+b)` (worded by
`wordKeyedTitle` in `web/src/view/keys.ts`, which confirmations' messages also end with their
keys through), showing them in the tooltip only; Triggers' tooltip is just `Triggers`, and `⋯`'s
`More: stop turn, reset, release hold`. The items inside those two menus end their tooltips with
their keys and show them as a `Kbd` badge too (`web/src/ui/Dropdown.tsx`, `web/src/ui/Kbd.tsx`).
Those menus, the nav rows' `⋯` menus and the task rows' are one `Menu` component, in
`web/src/ui/Dropdown.tsx`: a top bar menu holds its own open state as a `Dropdown`, closing once
it is disabled, while the nav lists and the task list each hold which one of their menus is open.

## Themes

The page has a light and a dark theme, drawn from one set of semantic variables in
`web/src/app/orbit.css`, which reads the theme from `data-theme` on `<html>` (decisions 2 and
35). The choice is `system`, `light` or `dark`: the app reads it at start from the browser's
storage under `orbit.theme` (`readThemeChoice` in `web/src/view/theme.ts`, anything but `light`
or `dark` reading as `system`), keeps each new choice there, and shows the theme `pickTheme`
picks, following the system's `prefers-color-scheme`, as it changes, while the choice is
`system`. The first frame already shows that theme: `web/src/main.tsx` sets `data-theme` from
`findStartingTheme` (`web/src/app/theme.ts`) before it renders the `Connecting…` page, and the app
reads the system's theme at once, through the `Media` port's `matches`, before it watches it, so a
dark system or a stored `dark` never flashes light. Storage the browser refuses, as a private window may, reads as empty and drops the
write, so the choice holds for the visit. The fonts are those `orbit.css` names, Inter and
JetBrains Mono where installed, else the system's; the app bundles no font files.

## The drawers

Below 1100px wide the sidebar becomes a drawer over the conversation while it shows: loading or
resizing the window below 1100px, or reconnecting while it's that narrow, hides it, as `ctrl+b`
does, and `ctrl+b` shows it, over the conversation's right side (decision 37). Widening the window
leaves it as it is. The open [detail pane](detail-pane.md) shows in that drawer too, in the
sidebar's place, whether the sidebar is hidden or not. The rule is the reducer's `windowNarrowed` event, which hides a shown sidebar
and leaves a hidden one alone, so hearing the width twice, as StrictMode's double effect does,
changes nothing; `useNarrowPanel` in `App.tsx` sends it whenever the window is narrow, and
watches the width afresh for each new link. Below 760px the nav becomes a drawer too, hidden
until the menu button at the left of the centre's top opens it; picking an item in it, a click
beside it, or the button again closes it.

## The code

`web/src/app/orbit.css` and `alt.css` are the redesign's stylesheets, copied from
`design/web-redesign/`, `alt.css` keeping only the rules the app's components use, and left out of
Biome's checks; `shell.css` adds what the columns need
beyond them (the drawers' media queries, the nav's buttons, the lone page, the inspector), and
`app.css` holds the rules of the app's components that those three lack, on `orbit.css`'s
variables, such as the markdown and code highlighting, the timeline's marked entry, the right
panel's cards and the shortcut sheet's columns, scoped where a class of theirs is also one of
`orbit.css`'s (such as `aside.panel`). The detail pane's inspector draws on `orbit.css`'s panel and
`shell.css`. `App` imports them in that order.

`Frame` (`web/src/ui/Frame.tsx`) lays out the columns (the `.app` grid, with `data-panel`,
`data-nav` and `data-nav-mode`), the menu button and the scrim beside the open drawer; `LonePage` the page alone.
`Frame`'s `page` prop is the page filling the centre column while there is one, laid out in
`<main>` after the window, which `shell.css`'s `.page` places over it; `Shell` in `App.tsx`
passes `Page`, the batch view (`Batch`, while `findShownBatch` finds one, `Workspaces` then
leaving the workspace picker out) or the reports (`Reports`, laying out `ReportsPage` from
`web/src/ui/ReportsPage.tsx`).
The theme is kept through the `Preferences` port (`web/src/link/preferences.ts`, with
`browserPreferences` over `localStorage`), and the system's theme and the window's width are
read and watched through the `Media` port (`web/src/link/media.ts`, with `browserMedia` over
`matchMedia`, which matches nothing where the page has none); `App` takes both as optional props,
as it does the clipboard, and tests pass the fakes in `web/src/testing/fakes.ts`.
The line icons are `Icon` (`web/src/ui/Icon.tsx`), one component drawing each icon by name. The
date and time formatters and the time words the views share are in `web/src/view/clock.ts`, and
the wording many views share, a count with its noun, a list joined in English and text cut
with an ellipsis (`cutText`, counting code points), in
`web/src/view/wording.ts`, ported from `orbit.wording`.
`web/e2e/layout.spec.ts` measures the columns at 1440×900 in both themes and the drawers at
1000px and 700px, and checks the theme following `prefers-color-scheme` and the Theme button.

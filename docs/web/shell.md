---
type: concept
title: The web app's shell
description: The web app's page in three columns, the nav on the left with the brand, the connection pill and Reports, Theme and Disconnect at its foot, the conversation in the centre and the sidebar on the right; the light and dark themes following the system or the Theme button, kept in localStorage; and the drawers below 1100px and 760px wide.
covers:
  - web/src/app/orbit.css
  - web/src/app/alt.css
  - web/src/app/shell.css
  - web/src/app/theme.css
  - web/src/app/App.tsx
  - web/src/ui/Frame.tsx
  - web/src/ui/NavSidebar.tsx
  - web/src/view/theme.ts
  - web/src/link/preferences.ts
  - web/src/link/media.ts
  - web/src/state/link.ts
  - web/e2e/layout.spec.ts
---

# The web app's shell

The web app lays its page out in three columns, as the redesign's mockups do (see
[the web redesign](../plans/00064-feature-web-redesign.md), decisions 1 and 34): the nav, 264px
wide, on the left; the centre; and the sidebar, 360px wide, on the right. `ctrl+b` hides the
sidebar, the centre taking its width (see [Hiding the sidebar](task-list.md#hiding-the-sidebar)).
The [disconnected page](connection.md#differences-from-the-tui) shows alone, centred under the
brand, without the columns, as the page does before `/config.json` is read.

## The nav

The nav (`<nav aria-label="Workspaces and sessions">`, `NavSidebar` in
`web/src/ui/NavSidebar.tsx`) shows the brand, the logo and `Orbit`, with the connection pill
beside it, saying how the link stands in a word and a colour: `connected` (green),
`connecting…` before the link reports and `reconnecting…` while it's retried (amber), and
`disconnected` once it won't be retried (red), from `describeLinkPill` in
`web/src/state/link.ts`. The status line by the prompt still says the control plane's URL (see
[Connecting the web app](connection.md)). The space under the brand is for the workspaces,
sessions and batches, which come later. At its foot:

- **Reports**, with its key, `ctrl+k`, opens the workspace's reports as `ctrl+k` does, disabled
  while they can't open (see [Reports in the web app](reports.md)).
- **Theme**, saying the choice, `System`, `Light` or `Dark`, steps it on to the next, in that
  order round.
- **Disconnect** closes the link and shows the disconnected page, as a lost modal's `Disconnect`
  does.

## The centre and the sidebar

The centre (`<main>`) holds what the window shows: `Connecting…` until the control plane
welcomes the app, then the workspaces served until one is open, then the session's conversation
and the prompt, with the status line and the footer of keys under them. The sidebar
(`<aside aria-label="Sidebar">`) holds the toolbar, the [task list](task-list.md), the
[panels](panels.md) and the [agents pane](agents-pane.md), and shows only while a session's
workspace is open; while it doesn't, the columns' `data-panel` is `closed`.

## Themes

The page has a light and a dark theme, drawn from one set of semantic variables in
`web/src/app/orbit.css`, which reads the theme from `data-theme` on `<html>` (decisions 2 and
35). The choice is `system`, `light` or `dark`: the app reads it at start from the browser's
storage under `orbit.theme` (`readThemeChoice` in `web/src/view/theme.ts`, anything but `light`
or `dark` reading as `system`), keeps each new choice there, and shows the theme `pickTheme`
picks, following the system's `prefers-color-scheme`, as it changes, while the choice is
`system`. Storage the browser refuses, as a private window may, reads as empty and drops the
write, so the choice holds for the visit. The fonts are those `orbit.css` names, Inter and
JetBrains Mono where installed, else the system's; the app bundles no font files.

## The drawers

Below 1100px wide the sidebar becomes a drawer over the conversation while it shows: loading or
resizing the window below 1100px hides it, doing what `ctrl+b` does, and `ctrl+b` shows it, over
the conversation's right side (decision 37). Below 760px the nav becomes a drawer too, hidden
until the menu button at the left of the centre's top opens it; picking an item in it, a click
beside it, or the button again closes it.

## The code

`web/src/app/orbit.css` and `alt.css` are the redesign's stylesheets, copied verbatim from
`design/web-redesign/` and left out of Biome's checks; `shell.css` adds what the columns need
beyond them (the drawers' media queries, the nav's buttons, the lone page), and `theme.css` keeps
the rules of the components not restyled yet, on `orbit.css`'s variables, scoped where a class of
theirs is also one of `orbit.css`'s (such as `section.panel`, `.entries .entry`, `.toasts .toast`)
or renamed (`status-text`, `tool-button`, `tab-strip`, `working-rows`). Each goes as its component
is restyled. `App` imports them in that order.

`Frame` (`web/src/ui/Frame.tsx`) lays out the columns (the `.app` grid, with `data-panel` and
`data-nav`), the menu button and the scrim beside the open drawer; `LonePage` the page alone.
The theme is kept through the `Preferences` port (`web/src/link/preferences.ts`, with
`browserPreferences` over `localStorage`), and the system's theme and the window's width are
watched through the `Media` port (`web/src/link/media.ts`, with `browserMedia` over
`matchMedia`, which matches nothing where the page has none); `App` takes both as optional props,
as it does the clipboard, and tests pass the fakes in `web/src/testing/fakes.ts`.
`web/e2e/layout.spec.ts` measures the columns at 1440×900 in both themes and the drawers at
1000px and 700px, and checks the theme following `prefers-color-scheme` and the Theme button.

---
type: concept
title: Reports in the web app
description: The web app's reports page, filling the centre column, listing the workspace's saved reports, opened by ctrl+k or the nav's Reports button, newest first; enter shows one as markdown beside the list, y or Copy copies it through the browser's clipboard, x or Delete deletes one after a confirm, and esc steps back.
covers:
  - web/src/view/reports.ts
  - web/src/state/reports.ts
  - web/src/control/report-keys.ts
  - web/src/ui/ReportsModal.tsx
---

# Reports in the web app

The web app browses the findings agents keep as reports as the TUI does (see
[Reports](../planning/reports.md)), with its wording (`web/src/view/reports.ts`, ported from
`orbit.tui.view.reports`).

**ctrl+k**, while a session is viewed with no picker or modal over it and you're not typing, or
the **Reports** button at the foot of the nav (see [The web app's shell](shell.md#the-nav)),
enabled only then (`canOpenReports` in
`web/src/state/app.ts`), opens the reports page and sends `ListReports` (see
[Reports](../protocol/reports.md)). The page takes `ctrl+k`, so the browser's own search doesn't
open. The page fills the centre column over the conversation, the nav beside it (decision 39 of
the plan [Web redesign](../plans/00064-feature-web-redesign.md)), and takes the right panel's
width too: while it shows, the panel is hidden, and closing it puts the panel back as it was, the
sidebar, the inspector or none, as `ctrl+b` left it (decision 48; `isRightPanelShown` in
`web/src/app/App.tsx`, which leaves the `sidebar` state alone): the list on the left, a dialog
named `Reports`, and the report shown on the right, rendered, or room for one while none is. The
list fills as `ReportsListed` comes, in the order it brings, newest first, each row the
report's title, author and date (`Timings · experimenter · 2026-10-25`), or `No reports yet.`;
the first report is highlighted. `j`/`k` or the arrows move the highlight, and a row clicked
shows its report. The highlight stays on its report as the list is listed again, and moves to the
report after it, or the one before the last, when its own is deleted (`keepReportHighlight`).

- **enter** sends `ShowReport` for the highlighted report, and `ReportShown` shows it beside the
  list, a dialog titled `Report 1 · experimenter · 2026-10-25`, its title as a heading and its body
  rendered as markdown, as messages are in [the conversation](conversation.md). `j`/`k` scroll it.
  A row clicked while a report shows sends `ShowReport` for its report, and when `ReportShown`
  comes it takes the shown report's place, its note cleared and its row highlighted, so the list's
  **Delete** asks of the report being read; one arriving while the delete's confirm asks is left
  (`showReport`). The report renders again
  only when it or its note changes (`ShownReport` in `web/src/app/App.tsx` works its title and
  markdown out once per report and copies through the latest state, and `ReportView` is a
  `React.memo`), so streamed output and other events don't parse and highlight it afresh.
- **y** on a report shown copies it, its title heading and body as shown, through the browser's
  clipboard, and the report says `Copied 3 lines`, or why the browser refused (`Couldn't copy:
  …`), as [the detail pane](detail-pane.md) does; its **Copy** button, with its `y` badge, does
  too.
- **x** on the list asks `Delete the report 'Timings'? This can't be undone.`, `y` sending
  `DeleteReport` and `n` or `esc` keeping it; the row leaves the list once the control plane
  accepts. The list's **Delete** button, with its `x` badge, asks of the highlighted report too,
  and is disabled while none is (`ReportsControl.askDelete`).
- **esc** steps back: from a report or the confirm to the list, then out of it. The report's
  **Back** button and the list's **Close** button do the same.

A refusal, such as `unknown` for a report another frontend deleted, shows in the conversation, as
the TUI shows it in its transcript. While the reports are open, only their keys are bound (see
[The web app's keys](keys.md)). The list, the report shown beside it and the confirm are the app's
state's `reports` (`web/src/state/reports.ts`), which `ReportsControl` in
`web/src/control/report-keys.ts` drives. `web/src/ui/ReportsModal.tsx` lays out the page
(`ReportsPage`), the list (`ReportsList`) and the report (`ReportView`), the page passed to the
shell's `Frame` to fill the centre column, while the delete's confirm stays a modal over it
(`Reports`, `ReportAsking` in `web/src/app/App.tsx`).

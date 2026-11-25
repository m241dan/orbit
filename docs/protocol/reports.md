---
type: concept
title: Reports
description: ListReports, ShowReport and DeleteReport, and the events that answer them, for the findings agents keep per workspace.
covers:
  - src/orbit/agent/application/reports.py
  - src/orbit/agent/external/sqlite_reports.py
---

# Reports

Reports are findings agents keep, per workspace, with the orbit tools `save_report`,
`list_reports` and `read_report`; a body over 200 KB is refused (see
[Reports](../planning/reports.md)). `ListReports()` asks for the workspace's reports: the backend
answers the asking connection alone with `ReportsListed(reports)`, newest first, each a
`ReportSummary(id, title, author, time)`, then `CommandAccepted`; `id` counts from 1 in each
workspace, `author` is the role that saved it and `time` when. `ShowReport(id)` is answered the
same way with `ReportShown(id, title, body, author, time)`, `body` in Markdown.
`DeleteReport(id)` deletes the report; only the user deletes reports, never a tool, and purging a
workspace deletes its reports. `ShowReport` and `DeleteReport` for a report there's none of are
refused with `unknown`. They work from a read-only view of a session too, as reports are the
workspace's.

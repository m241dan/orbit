---
type: concept
title: Reports
description: The findings agents keep for later as Markdown reports, the tools that save and read them, and who lists, reads and deletes them.
covers:
  - src/orbit/agent/domain/reports.py
  - src/orbit/agent/application/reports.py
  - src/orbit/agent/external/sqlite_reports.py
---

# Reports

A report is a finding an agent keeps for later, in Markdown, saved per workspace in orbit's store
(see [The SQLite store](../storage/sqlite-store.md)) with its title, the role that wrote it, the
session it was saved in and when. Three orbit tools work with them, granted through a role's
`tools` like any other (the planner and the experimenter have all three):

- `save_report(title, body)` saves one and answers `Saved report <id>.`, numbering reports from 1
  in each workspace; a report without a title is refused, and so is a body over 200 KB (`That
  report is over 200 KB; summarise it and keep only the essential output.`).
- `list_reports()` lists each report's id, title, author and date, newest first.
- `read_report(id)` gives one's title and body, refusing an id there's none of.

A workspace sees only its own reports.

## Browsing reports

A frontend lists the workspace's reports, newest first, each with its title, author and date,
shows one and deletes one, with `ListReports`, `ShowReport` and `DeleteReport` (see
[Reports](../protocol/reports.md)); in the web app **ctrl+k** opens them (see
[Reports in the web app](../web/reports.md)). Only you delete
reports, never an agent; purging the workspace deletes them too (see
[Forgetting a workspace](../storage/forgetting.md)).

The [consultants plan](../plans/00033-feature-consultants.md) records why reports live in the
store rather than the checkout.

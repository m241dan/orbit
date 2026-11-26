---
type: concept
title: Hiding the sidebar
description: Hiding the sidebar so the conversation takes the full width, and how hidden windows keep their rows right.
covers:
  - src/orbit/tui/app.py
  - src/orbit/tui/list_pane.py
---

# Hiding the sidebar

`ctrl+b` hides the sidebar so the conversation takes the full width (`h`/`j`/`k`/`l` skip its
windows meanwhile); again, it shows it as it was. It doesn't work while typing, where the prompt may
want the key itself. The sidebar never hides on its own, and the choice isn't kept across restarts.

The task list and the agents pane keep updating while the sidebar is hidden, as conversation logs
on hidden tabs do, and their running rows keep ticking. A list pane with no size measures none of
its rows: relabelling one stores the new label and forgets the pane's row measurements, so they're
measured afresh once it's shown again, as Textual does on a resize, and a task's reason line is cut
to the list's real width. A scrollbar coming or going, as when rows shown in a list with none
bring one, changes the rows' width without a resize, so it too has the pane measure its rows
afresh, and the task list's active task stays in view. The [list pane hidden-crash plan](../plans/00005-bugfix-list-pane-hidden-crash.md)
records the crash this fixed.

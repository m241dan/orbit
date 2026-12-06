---
type: concept
title: Why a task ended
description: The reason a failed, given-up or stopped task shows on its row, and the modal that shows it in full.
covers:
  - src/orbit/agent/domain/endings.py
  - src/orbit/tui/reason.py
  - src/orbit/tui/view/reason.py
---

# Why a task ended

A task that failed, gave up or stopped shows why on a line under its row (`↳ Unit tests failed`),
cut to the list's width.

With the list active, `f` on a task that failed, gave up or stopped opens a modal saying why in
full, titled by the task's id, `Why task 128 failed` (or `stopped`, for a cancelled task): the reason on the row's `↳`
line, then the details, such as the failing step's command and output, the agent's whole give-up
reason or the error. `j`/`k` (or the arrow keys) scroll it, `y` copies it all and `esc` closes it.
It shows the task as it was when opened, even as the list changes underneath.

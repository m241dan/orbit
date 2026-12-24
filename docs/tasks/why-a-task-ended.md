---
type: concept
title: Why a task ended
description: The reason a failed, given-up or stopped task carries for its row, and the details that say it in full.
covers:
  - src/orbit/agent/domain/endings.py
---

# Why a task ended

A task that failed, gave up or stopped carries why, as the backend's `endings` words it: a reason
in a line, and the details in full, such as the failing step's command and output, the agent's
whole give-up reason or the error. Work that timed out carries an error code and message
instead, saying whether its role's time ran out.

A frontend shows the reason on a line under the task's row (`↳ Unit tests failed`) and the
details on request. In the web app, `f` on such a task, with the list held on its row, opens a modal saying
why in full, titled by the task's id, `Why task 128 failed` (or `stopped`, for a cancelled task)
(see [The web app's task list](../web/task-list.md#on-the-held-list)).

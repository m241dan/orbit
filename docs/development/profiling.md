---
type: concept
title: Profiling
description: The profile and the blocked-loop logs orbit-tui chat --profile and orbit serve --profile write.
covers:
  - src/orbit/profiling.py
---

# Profiling

`orbit-tui chat --profile <dir>` records where time goes, for when orbit bogs down. It writes `ui.prof`, a
profile that `python -m pstats` or `snakeviz` opens, and `ui-blocked.log` and
`backend-blocked.log`, with an entry for every time the UI's or the backend's event loop was
blocked for over 50 ms showing what its thread was running while it was stuck, and how long it
lasted. Python allows only one profile at a time, and it sees every thread, so `ui.prof` covers
the backend too and there's no `backend.prof`.

`orbit serve --profile <dir>` writes `serve.prof` and `serve-blocked.log` instead (see
[Running orbit serve](../serving/orbit-serve.md)).

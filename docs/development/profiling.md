---
type: concept
title: Profiling
description: The profile and the blocked-loop log orbit serve --profile writes, and profiling a second loop.
covers:
  - src/orbit/profiling.py
---

# Profiling

`orbit serve --profile <dir>` records where time goes, for when orbit bogs down (see
[Running orbit serve](../serving/orbit-serve.md)). It writes `serve.prof`, a
profile that `python -m pstats` or `snakeviz` opens, and `serve-blocked.log`, with an entry for
every time its event loop was
blocked for over 50 ms showing what its thread was running while it was stuck, and how long it
lasted.

`orbit.profiling`'s `profiled(directory, name)` does both for the thread and loop it's entered
on, writing `<name>.prof` and `<name>-blocked.log`. Python allows only one profile at a time, and
it sees every thread, so a process profiling two loops, as `orbit-tui chat --profile` does for its
UI and an in-process backend, gets one profile covering both and a blocked log for each.

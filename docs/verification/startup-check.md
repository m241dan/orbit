---
type: concept
title: The startup check
description: The startup check is gone, replaced by the habitat's proof, which runs the setup and the task checks in its containers, so the built-in startup-check trigger runs nothing and startup-fix never fires.
covers:
  - src/orbit/agent/application/check_run.py
  - src/orbit/agent/external/triggers/startup-fix.md
---

# The startup check

There's no startup check any more. Orbit once ran the task checks in the background as a
workspace opened, so a broken setup showed up before the first task; habitats are always on now,
and the habitat's proof, which runs the setup and the task checks in its containers, does that
job (see
[Building and proving habitats](../habitats/building.md#in-place-of-the-startup-check)).

The built-in `startup-check` trigger (see [The built-in triggers](../triggers/built-in.md)) still
fires on `session_started`, but a trigger whose `checks` is `"task-checks"` runs nothing, so it
starts no run; `startup_check_failed` is never raised, so the built-in `startup-fix` trigger
never adds its draft. A trigger whose `checks` names a [named set](check-sets.md) runs that set
as before, through the background check run in `check_run.py` the startup check once shared.

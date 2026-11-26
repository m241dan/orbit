---
type: concept
title: Path filters
description: A task_landed trigger's paths, the globs a commit must change for it to fire, how they match, and what's refused.
covers:
  - src/orbit/agent/domain/path_globs.py
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/application/triggers.py
---

# Path filters

A trigger on `task_landed` may set `paths`, the globs of the paths a commit must change for the
trigger to fire; left out, every commit. Each is matched against the repository-relative paths the
commit changed, or any of a batch's commits did (a moved file changed both its old path and its
new one), with `fnmatch`, directory by directory, so `*` stays within one directory while a part
that's just `**` stands for any number of them, none included (`src/**/external/*.py`,
`**/conftest.py`), and a plain name matches that path alone (`pyproject.toml`). Each glob is
compiled once into a regular expression that matches just as that does, which a property test in
`tests/test_path_globs.py` holds against `fnmatchcase` part by part, and is tried only on the
changed paths that start with what comes before its first wildcard, the same helper deciding
which concepts a knowledge review counts as touched. On another event,
or as an empty list, it's refused, naming the trigger. So is a glob no git path can match, one
with a leading or trailing `/`, a `//`, or a `.` or `..` part, such as `src/external/` or
`./src/**`, naming the glob: a directory is written `dir/**`, as `src/external/**`.

Git is asked what changed only while a trigger with `paths` listens, and if it can't say, the
trigger fires all the same, the failure an `orbit.trigger.paths_failed` event on the span current
(see [Task spans](../telemetry/task-spans.md)), so no review is skipped unseen.

No shipped trigger sets `paths`: `security-review` reviews every commit that changes code, as its
`code-changed` guard decides (see [Guards](guards.md)), until a project narrows it further. A
trigger that sets its own `paths` is decided by `paths` alone and ignores `code-changed`, as this
one is, to commits changing an adapter or the dependencies:

```toml
[triggers.security-review]
paths = ["src/**/external/**", "pyproject.toml"]
```

Shipping no guesses at which paths matter keeps a review from being skipped silently; the
[lens reviews and schedules plan](../plans/00042-feature-lens-reviews-and-schedules.md) records the
decision.

---
type: concept
title: Reviewing only code changes
description: How the code-changed guard keeps the bugs, tests, logic, security and performance lenses off commits that change no code.
covers:
  - src/orbit/agent/domain/code_changes.py
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/external/triggers/triggers.toml
---

# Reviewing only code changes

Only the fit lens reviews every commit. The bugs, tests, logic, security and performance lenses
review only commits that change code, as the `code-changed` guard on their triggers decides (see
[Triggers](../../README.md#triggers)); code is a file under one of the `[[skills]]` entries'
`paths`, a file with a code extension, or a dependency or build manifest such as `pyproject.toml`
or `uv.lock`.

A commit that changes only a record in `docs/`, the README or `.orbit/` is reviewed by Fit alone,
and the conversation says so (`Skipped the bugs, tests, logic, security and performance reviews of
"<title>": it changed no code.`); a commit changing any code is reviewed by all six, its whole diff
included. A batch of several commits is decided on all their changed files together. The note
names only the lenses `code-changed` held back, and there's none when it held back none. A trigger
that sets its own `paths` is decided by `paths` alone. `code-changed` on a trigger on another event
than `task_landed` is refused as the configuration loads.

The super review's fix review, `super-fix-review`, carries no `code-changed` and reviews its fixes
whatever they change. To have a lens review every commit again, set its trigger's `guards` without
`code-changed`:

```toml
[triggers.bugs-review]
guards = ["review-rounds"]
```

The [review code changes only plan](../plans/00046-feature-review-code-changes-only.md) records
the requirements, with the manifests that count as code.

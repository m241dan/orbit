---
type: concept
title: The skill map
description: orbit config show --skills, a table of where each role's agents get each skill, from their role, their task, the reviewed task or the [[skills]] entries.
covers:
  - src/orbit/cli/config.py
  - src/orbit/cli/config_text.py
  - src/orbit/agent/domain/config_report.py
---

# The skill map

`orbit config show --skills` prints the workspace's skill map instead of the settings (see
[Seeing the configuration in effect](config-show.md)): a column for each role, in the
configuration's order, and a row for each skill in name order, each cell saying where that role's
agents get the skill, then a line saying what each value means. A role's cell is `role` when its
`skills` names the skill, and otherwise `mapped` when the `[[skills]]` entries use it, as every
agent gets the entries' skills after its role's and its task's. Otherwise the conversational
roles, which have no task, never get it, `—`; the review roles (`REVIEW_ROLES`: the `reviewer`,
the lens reviewers, the super-review lenses, the knowledge reviewers and the `prover`) get it from the reviewed
task's list, `reviewed task`, and every other role, your own task roles included,
from its task's list, `task`. With `use = ["python", "application"]`:

```
$ orbit config show --skills
skill                planner   experimenter   coder    reviewer        …
application          mapped    mapped         mapped   mapped          …
code-style           role      —              role     role            …
cpp                  —         —              task     reviewed task   …
...
review-style         —         —              task     role            …

role: in the role's skills.
task: when the task's list names it.
reviewed task: when the reviewed task's list names it.
mapped: in [[skills]]; always given, after the task's list.
—: never given.
```

With `--json` it's one JSON object, `{"skills": {"cpp": {"planner": "—", "coder": "task", …}, …}}`.
It shows the whole map, so `--skills` with a `KEY` or `--full` stops with status 2 and
`--skills shows the whole map; it takes no key or --full.` A skill name the project's
`.orbit/config.toml` names and Orbit doesn't know, like anything else it skips, gives its warning
on stderr, and the map on stdout leaves it out (see
[Seeing the configuration in effect](config-show.md#settings-orbit-doesnt-know)).

How role, task and path skills combine is in [Delivering skills](../skills/delivery.md); the
[skills add to the mapping plan](../plans/00045-feature-skills-add-to-mapping.md) records the
requirements.

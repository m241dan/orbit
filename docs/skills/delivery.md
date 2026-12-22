---
type: concept
title: Delivering skills
description: The skills an agent is given, its role's, its task's and the [[skills]] entries', and how its instructions deliver them on every runtime.
covers:
  - src/orbit/agent/domain/skills.py
  - src/orbit/protocol/skills.py
  - src/orbit/agent/application/skill_delivery.py
  - src/orbit/agent/application/desk.py
---

# Delivering skills

An agent is given its role's `skills`, then its task's, then every `[[skills]]` entry's, each once,
where first named, as they were read when the workspace opened, and its instructions deliver them,
on every runtime. Its task's skills add to the entries' rather than replace them, so a task naming
`python` still gets the project's own skills (see [A task's skills](task-skills.md)). The rule is
written once, as `given_skills` in `orbit.protocol`, which the backend and a frontend such as orbit-tui
both use.

After its role's instructions and a blank line comes a `## Skills` section, with a line saying how
to read a skill's files, then each skill's `SKILL.md` below its front matter, whole, under a
`### <name>` heading, and last, whenever the entries give it skills, a line for each `[[skills]]`
entry saying where its skills apply. Under the entries in
[Mapping paths to skills](mapping.md), the planner, whose role gives it `code-style`, is told:

```markdown
## Skills

A line such as "Read `code-style`'s `testing.md`." means: call read_skill with skill `code-style` and file `testing.md`.

### code-style

…

### application

…

### python

…

### cpp

…

`application`, `python` apply under `src`, `noxfile.py`.
`cpp` applies under `native`.

## Skills you can give tasks

application: Building an application, a program with users, workflows and outside systems — …
code-style: How code is built here — a functional style, five code types (Domain, Application, …
cpp: C++ conventions and tools — C++23, CMake presets with vcpkg, a directory and CMake target …
…
```

A skill is delivered whole, however large. An agent reads the rest of its skills' files with
`read_skill` (see [Reading a skill's files](read-skill.md)).

## The catalogue

An agent whose role holds `propose_task`, as the planner's does, is told last, under `## Skills you
can give tasks`, the catalogue it chooses the skills of the tasks it proposes from (see
[The planner's drafts](../planning/drafts.md)): a `name: description` line for each skill, orbit's
and the project's, in name order, each description on one line.

## No skills, and changes

An agent given no skills, with no `[[skills]]` entries, is told its role's instructions alone, with
no `## Skills` section, and then the catalogue if its role holds `propose_task`. A conversational
role's agent, such as the planner's, is told its skills afresh each turn, so the turn after a reset
that changes the planner's `skills`, or after the workspace reopens with changed `[[skills]]` or
skill files, carries the change. A skill edited while a session is open reaches agents once the
workspace opens again.

The process span records the skills delivered, as `orbit.agent.skills` (see
[Agent spans](../telemetry/agent-spans.md)). The [skill delivery plan](../plans/00037-feature-skill-delivery.md)
and the [skills add to the mapping plan](../plans/00045-feature-skills-add-to-mapping.md) record the
requirements.

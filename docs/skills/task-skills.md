---
type: concept
title: A task's skills
description: The skills a task names beyond its role's, and the skills the tasks orbit makes from others take from them.
covers:
  - src/orbit/agent/domain/skills.py
  - src/orbit/agent/domain/board.py
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/application/work_lane.py
---

# A task's skills

A task can name skills of its own, its `skills` (see
[the protocol](../protocol.md#tasks-settings-and-stopping-work)): its agent is given its role's
skills, then the task's, then the entries', each once, where first named, so a task naming
`python` under the entries in [Mapping paths to skills](mapping.md) still gets `application` and
`cpp`, with the lines saying where they apply. The task editor's **Skills** field sets them (see
[The task editor](../tasks/task-editor.md)), and the planner names them on the drafts it proposes
(see [The planner's drafts](../planning/drafts.md)). A skill a task names must be one: an unknown
name is refused, naming it and listing the skills (`Task skills names pyton, which isn't a skill;
the skills are application, code-style, …`). Each task's row shows the skills its agent gets (see
[What a task's row shows](../tasks/task-rows.md)).

## Skills taken from other tasks

The tasks orbit makes from others take their skills from them as they're made: a review of commits
names the skills of the tasks that landed them, in task order, each once, none coming from a task
taken off the board since, so its reviewer gets its role's lenses and those; a super review
reviews no particular task and names none, so its super reviewer gets every entry's; a reviewer's
suggestion names its review's skills; and a fix orbit adds for a failing check names the failing
task's. The startup check's fix task comes from no task and names none.

Every source is deterministic, so which skills an agent gets never depends on a guess; the
[skill delivery plan](../plans/00037-feature-skill-delivery.md) records the requirements.

---
type: concept
title: Commit-count triggers
description: How a commits trigger counts landings and comes due, which kind of review it makes, firing a trigger by hand, and when the super review, the knowledge triggers and the lessons can be fired.
covers:
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/application/review_lane.py
---

# Commit-count triggers

A `commits` trigger counts each landing its `when` takes, and once its count reaches its `every`
it's due: it fires unless one of its guards holds it back, judged as the landing is counted,
before that landing's own review is queued, and its count starts again; one held back stays due,
and fires on the first landing it counts once none holds it. A `commits` trigger's guards are
judged before its task's prompt is rendered, so `dedupe` holds none back (see [Guards](guards.md)).

The `super-review` trigger's count is the repository's super review count, which carries on across
sessions and restarts; a project's own `commits` trigger counts from when orbit opens the
workspace. Each `commits` trigger with `checks` that fires runs its named set at the landing,
and books no review. Each with a `role` that fires, or that you fire yourself (`ctrl+g` fires
`super-review`), reviews the codebase at the commit: it renders the super review's variables, each
task it queues is booked into one review, whose suggestions form a batch at round 1, and the super
review's record moves on to that commit and its sample (see
[Super reviews](../reviews/super-reviews.md)). One whose template names `{touched_concepts}`,
`{concept_sample}` or `{all_concepts}` is a knowledge review instead: a review of its own, booked as a super review,
whose record of its last commit and of the concepts it sampled moves on in place of the super
review's (see [Knowledge reviews](../reviews/knowledge-reviews.md)). One whose template names
`{last_commit}` or `{last_run}` and none of those is a review of its own too, booked as a super review: it keeps
its last commit by its name beside the knowledge reviews', in the same per-repository record, its
`{since_commits}` and `{changed_files}` are since its own last run, under `Commits since the last
<trigger> run:`, its `{sample}` and concept lists are empty, and it moves no rotation and leaves the
super review's commit, count and sample and every knowledge review's commit as they were (see
[Template variables](variables.md)); the shipped `lessons` trigger is one. One naming
`{last_commit}` or `{last_run}` and a concept variable is a knowledge review. Any suggestions take its name as their origin, as
its task does: those of a project's `[triggers.audit]` say `audit`, and, as a trigger never fires
on its own tasks, their landings don't count toward it.

## Firing a trigger by hand

Five built-in triggers can be fired by hand, each in the Catalog: `super-review` with `ctrl+g`,
the knowledge triggers, `knowledge-review` with `ctrl+d` and `knowledge-sweep` with `ctrl+u`, the
lessons writer's, `lessons`, labelled `Lessons`, and the overview, `overview`, labelled `Update
overview`, with `ctrl+a`. Each fires by hand the way its name says, whatever `on` a project gives
it, so its prompt may use only the variables both its `on` and the event it fires with by hand
give: `commits` for `super-review`, the knowledge triggers and `lessons`, `manual` for the
overview. A prompt using any other is refused as the
config loads (see [The built-in triggers](built-in.md)).

`super-review`, the knowledge triggers and `lessons` run as reviews, needing reviews turned on:
fired by hand, one fires at once at the base's latest commit, whatever its `when` and guards, and
its count starts again, giving its event's variables, as the super review gives those of
`commits`. Each is the kind of review its template makes, as when it comes due: the knowledge
triggers are each a knowledge review of its own and `lessons` a review of its own, each leaving the
super review's count, commit and sample alone (see
[Knowledge reviews](../reviews/knowledge-reviews.md) and [The lessons writer](../reviews/lessons.md)),
and `[triggers.super-review] on = "manual"` leaves `ctrl+g` a super review.

The overview isn't a review: fired by hand, it raises `manual` for it alone, whatever its `when`,
so `[triggers.overview] on = "commits"` leaves it fired by hand, reviews on or off, and never
booked as a knowledge review. Its guards still apply as its task is queued, so while an
`overview-writer` task is still to run or running, its `not-queued` guard holds it back and
firing it queues nothing (see [Guards](guards.md) and
[The project overview](../tasks/project-overview.md)).

Each can be fired only while its trigger, as configured, would fire: a disabled trigger is left
out of the Catalog, and firing it is refused as an unknown trigger. One whose `role` a project
sets is offered while that role is enabled, whatever the roles it replaced
(`[triggers.super-review] role = ["arch-reviewer"]` keeps `ctrl+g` while `arch-reviewer` is
enabled, with the three super-review lenses disabled, and hides it while `arch-reviewer` is
disabled, with them enabled). With all its roles disabled, a review's trigger is left out and
refused as unknown too, but the overview, though left out, is refused coded `not_configured`,
naming the roles: `The overview-writer role is disabled in this project's config.` A frontend
fires one with `FireTrigger` (see [Trigger tabs](../protocol/trigger-tabs.md)).

A project's own trigger with `manual = true`, on any `on` but needing a `label`, can be fired by
hand too: the Catalog lists it as `manual` under its label, after the built-in ones, and
`FireTrigger` with its name raises `manual` for it alone, as the overview does, queuing its tasks
or running its set. Fired by hand it gets the `manual` event's values, not its configured event's,
so, as the overview's, its prompt may use only the variables both its event and `manual` give: a
trigger on `commits` using `{commit}` is refused when the config loads. It's offered and refused as the overview is: left out and refused as unknown
while it's disabled, and refused coded `not_configured`, naming the roles, while all its roles are
disabled. A project's trigger without `manual = true` is never fired by hand: `FireTrigger` with
its name is refused as unknown.

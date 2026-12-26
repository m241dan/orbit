---
type: concept
title: Knowledge reviews
description: How every ten commits the knowledge reviewer checks the docs bundle against the code, which concepts its task lists, and how its count and concept sample are kept apart from the super review's.
covers:
  - src/orbit/agent/domain/knowledge.py
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/domain/repository_state.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/external/triggers/knowledge-review.md
  - src/orbit/agent/external/skills/review-knowledge/SKILL.md
---

# Knowledge reviews

Every 10 commits by default (the `knowledge-review` trigger's `every`), counting your own and the
planner's commits, not those of suggested tasks, the `knowledge-review` trigger queues a
`knowledge-reviewer` task (Opus by default; its origin `knowledge-review`) in a read-only snapshot
of the latest commit, under the **knowledge-review** tab. Its question, from its lens skill
`review-knowledge`, is whether the docs bundle says what the code does: a concept's claim the code
contradicts, a `covers` glob matching no file, behaviour users see that no concept covers, an area
`index.md` missing one of its concepts, front matter orbit couldn't read, or a plan left
`in-progress` whose every decision the code shows built. Where code and a concept disagree, the
concept is the suspect, unless the code contradicts a decision a plan records (`done` or
`in-progress`), when the code is. It reports findings with `report_finding`, which never block.

A project without a bundle has no knowledge reviews: the trigger's `bundle-present` guard holds it
back while the commit doesn't track `docs/index.md`, and, held back, it stays due, firing on the
first landing whose commit has one (see [Guards](../triggers/guards.md)). Like the super review it
waits while suggested tasks or reviews are pending or running, as its `suggestions-pending` guard
says.

## Booked as a super review

Its task forms a review of kind `super`, so once it has ended with findings, the
`super-merge-pass` trigger queues the merge pass under the **super-review** tab, which files up to
`super_review_suggestions` tasks from them at the end of the queue (`place = "end"`), as it does
the super review's (see [Super reviews](super-reviews.md) and [The merge pass](merge-pass.md)).
When the knowledge review and the super review fall due on the same landing, each is a review of
its own, with its own merge pass.

## What its task lists

A knowledge review's task, from `knowledge-review.md`, lists after the tasks still queued the
subjects of the commits since that trigger's last knowledge review under `Commits since the last
knowledge review:`, and the files they changed under `Files they changed:`, as a super review lists
its own; the first knowledge review in a repository lists neither.

It then lists, under `Concepts the changes touched (read these):`, each concept whose `covers` has
a glob matching one of those files, matched as a trigger's [path filters](../triggers/paths.md)
are, sorted by path, with every file of the bundle whose front
matter orbit couldn't read, worded with why (`docs/a.md (unreadable: its front matter has no
type)`), so the reviewer reports it. Under `Sampled concepts (read these too):` come up to
`knowledge_review_sample` other concepts (default 5; 0 for none), sorted: never a plan, nor a
concept the changes touched.

The concepts are read at the reviewed commit, through git: the Markdown files git tracks under
`docs/`, all read by one `git cat-file --batch` as the review is queued, each file's front
matter parsed as YAML with `yaml.safe_load`. A file with none, such as an `index.md` or `log.md`,
isn't a concept; one whose front matter isn't valid YAML, never closes, isn't a mapping with a text
`type`, or has `covers` that aren't a glob or a list of globs is unreadable. The parsing and the
matching run off the event loop, in a thread, so a long window's hundreds of changed files against
a large bundle's covers don't hold the session up. Git is fed one name
a line, as git before 2.38 can't take them NUL-ended, so a file whose name holds a newline or
carriage return can't be read, and the bundle with it. When git can't read the bundle the task
lists no concepts, and goes ahead, the failure an `orbit.trigger.bundle_unread` event on the span
current, naming the trigger and git's error (see [Task spans](../telemetry/task-spans.md)).

## The rotation and the count

The sample rotates as the super review's sample of code files does, by the same code: concepts
never sampled come first, then those sampled by the earliest knowledge review, picking at random
among concepts sampled by the same one; a concept no longer in the bundle is forgotten. Only a
review whose template names `{concept_sample}` samples, so only such a review moves the rotation
on.

The commit each knowledge review's trigger last had reviewed, by trigger, and the rotation belong
to the repository, kept beside the super review count in the store's `reviews` table, so they
carry on across sessions and restarts. None of it is the super review's: a knowledge review leaves
the commit the last super review reviewed, the super reviews counted and their sample of code
files as they were, so the next super review still lists every commit since the last one.

A `commits` trigger is a knowledge review if its template names `{touched_concepts}`,
`{concept_sample}` or `{all_concepts}` (see [Template variables](../triggers/variables.md)), whether
or not it names `{last_commit}` too, which then gives this trigger's last commit. One that names
`{last_commit}` or `{last_run}` and none of those is a review of its own, as the
[lessons writer](lessons.md)'s is, keeping its own commit beside these; any other `commits`
trigger that fires on the same landing joins the super review. The
[knowledge sweep](knowledge-sweeps.md) is one too, keeping its own commit and sampling nothing,
so it moves neither this trigger's commit nor the rotation.

## Fired by hand

`ctrl+d` (a frontend sends `FireTrigger` with `knowledge-review`) fires the trigger at once,
whatever its `when` and guards, as `ctrl+g` fires the super review: a knowledge review of the
base branch's latest commit, the codebase as you have it, its count starting again. It leaves the
super review's count, commit and sample as they are, and the knowledge sweep's count too. A
disabled trigger, or one whose `knowledge-reviewer` is disabled, isn't offered, and firing it is
refused as an unknown trigger; without reviews it's refused as not configured; and when git can't
read the base commit the review is skipped, saying why (`Knowledge review skipped: …`). Firing it
before the repository's habitat is proven is refused with
`habitat_not_ready`, as a review's trigger is never exempt (see
[Work refused before a proven habitat](../habitats/bootstrap.md#work-refused-before-a-proven-habitat)). The key
is labelled in the footer from the Catalog, and hidden while the trigger can't be fired (see
[Commit-count triggers](../triggers/commits.md)).

The [OKF bundle plan](../plans/00052-feature-okf-bundle.md) records why the bundle is kept in step
with the code this way.

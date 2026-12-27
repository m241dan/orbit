---
type: concept
title: Opening a session
description: What comes back when a saved session opens, interrupted work and settings included.
covers:
  - src/orbit/agent/domain/sessions.py
  - src/orbit/agent/application/switcher.py
  - src/orbit/agent/application/keeper.py
  - src/orbit/agent/application/review_lane.py
---

# Opening a session

Opening a session never starts work by itself: its pending tasks wait for `ctrl+r`. The one
exception is the repair task a saved appeal still waits on, pending or interrupted, which runs as
the session opens, as the run it holds can't start until the repair ends (see
[Appeals](../reviews/appeals.md#saved-with-the-session)).

## Interrupted work

A task that was running or being verified when the session was last saved (orbit crashed, say)
comes back cancelled, so the next run picks it up again, and orbit says how many were interrupted.
An interrupted review ends as a cancelled one does: if its batch is then due a review, one is
queued for the next run. So does a review saved still suggesting into its batch but already
finished, or gone from the board, such as one an older orbit cancelled at an upgrade: its batch
closes as the session opens, rather than staying open with its work never reviewed.

## Tasks ended at an upgrade

A session an orbit from before the lens reviewers saved (see
[Lens reviews](../reviews/lens-reviews.md)) had the reviews it had waiting cancelled as it was
upgraded (`Cancelled: queued for the reviewer before lens reviewers`), and tasks waiting for a
role orbit no longer ships, such as the `super-reviewer`, which the super review's three lens
reviewers replaced, were cancelled as `Cancelled: queued for a role orbit no longer ships`. An
orbit from before 2026-12-21 does those upgrades (see
[Format versions](what-a-session-holds.md#format-versions)); this one reads such tasks, and
finished super-reviewer tasks, with their endings as they were saved.

## Conversations and settings

The planner carries on its saved conversation, and the session's saved model, workspace level and
web access come back, each conversational role's, unless `--model`, `--tools` or `--web`/`--no-web`
was given, which hold for this run; a role with none saved starts with those given. A session saved
before workspace levels has its tool access mapped: `off` comes back as `none` without web,
`restricted` as `read` with web and `full` as `shell` with web.

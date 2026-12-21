---
type: concept
title: Opening a session
description: What comes back when a saved session opens, interrupted work and settings included.
covers:
  - src/orbit/agent/domain/sessions.py
  - src/orbit/agent/application/switcher.py
  - src/orbit/agent/application/keeper.py
---

# Opening a session

Opening a session never starts work by itself: its pending tasks wait for `ctrl+r`.

## Interrupted work

A task that was running or being verified when the session was last saved (orbit crashed, say)
comes back cancelled, so the next run picks it up again, and orbit says how many were interrupted.
An interrupted review ends as a cancelled one does: if its batch is then due a review, one is
queued for the next run.

## Reviews from before the lens reviewers

A session an orbit from before the lens reviewers saved (see
[Lens reviews](../reviews/lens-reviews.md)) had the reviews it had waiting cancelled as it was
upgraded, as their prompts are for the reviewer as it was (`Cancelled: queued for the reviewer
before lens reviewers`). An orbit from before 2026-12-21 does that upgrade (see
[Format versions](what-a-session-holds.md#format-versions)); as such a session opens, each of
those reviews whose batch is still open ends as if it suggested nothing, closing its batch, and
orbit names the commits they leave unreviewed (`Reviews queued before lens reviewers were
cancelled; unreviewed: 1a2b3c4, 5d6e7f8.`); a review that was running comes back interrupted, as
any task does, and one that had ended stays as it was. A task waiting for a role orbit no longer
ships, such as the `super-reviewer`, which the super review's three lens reviewers replaced, is
cancelled as its record is read, whichever orbit saved the session, as `Cancelled: queued for a
role orbit no longer ships`, with the same notice naming the commit its review left unreviewed.

## Conversations and settings

The planner carries on its saved conversation, and the session's saved model, workspace level and
web access come back, each conversational role's, unless `--model`, `--tools` or `--web`/`--no-web`
was given, which hold for this run; a role with none saved starts with those given. A session saved
before workspace levels has its tool access mapped: `off` comes back as `none` without web,
`restricted` as `read` with web and `full` as `shell` with web.

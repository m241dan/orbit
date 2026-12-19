---
type: plan
title: Knowledge review every 200 commits requirements
status: done
date: 2026-12-19
---

# Knowledge review every 200 commits requirements

The owner's request (2026-12-19) to run Orbit's own knowledge review less often, as knowledge reviewers take a large share of its usage.

## Goal

Orbit's repository fires the `knowledge-review` trigger every 200 matching commits instead of the shipped 10.

## Decisions

1. Set `every = 200` in a `[triggers.knowledge-review]` table of Orbit's own `.orbit/config.toml`, which changes only the fields it sets of the shipped trigger. Over changing the shipped default: other projects keep their own pace.
2. The `knowledge-sweep` trigger (every 50 commits) is left as it is. Over slowing it too: the owner asked about the knowledge review only.
3. A knowledge review can still be fired by hand ("Knowledge review"), as before.

## How it will be built

1. Write this record and set the trigger's `every` in `.orbit/config.toml`.

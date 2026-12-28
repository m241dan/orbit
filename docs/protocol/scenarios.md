---
type: concept
title: Scenarios on the wire
description: ScenarioChanged, the event that carries a hidden scenario's title, sentence, author, approval, status and needs to frontends, never its files or command, and the Snapshot's scenarios, added within version 7.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/protocol/names.py
  - src/orbit/agent/application/scenarios.py
---

# Scenarios on the wire

`ScenarioChanged` carries a [hidden scenario](../verification/scenarios.md) of the open session
to frontends, as it now stands:

- `scenario_id`, from 1, which orbit names `S<id>`;
- `title`, its one line, and `sentence`, its Given/When/Then line;
- `author`, `planner` or `scenario-writer` (`ScenarioAuthor`);
- `approval`, `draft` or `approved` (`ScenarioApprovalName`);
- `status`, `waiting`, `failing`, `passing`, `disputed` or `retired` (`ScenarioStatusName`);
- `needs`, the ids of the tasks it needs before it can pass.

The three are open sets, plain strings with their known values as constants in
`orbit.protocol` (`PLANNER_SCENARIO_AUTHOR`, `DRAFT_SCENARIO`, `WAITING_SCENARIO` and the
rest), so a newer peer may add a value without breaking an older one. A scenario's files and
command are never in the event, nor in any other protocol model: `describe_scenario`
(`orbit.agent.domain.scenarios`) builds the event field by field from the scenario.

A `Snapshot`'s `scenarios` are the session's scenarios, oldest first, each as `ScenarioChanged`
has it: the open session's as `Scenarios` holds them, and a saved session's read-only view's
read from the store, none when they can't be read. They're empty by default, for an older peer.

## When it goes out

`Scenarios` (`orbit.agent.application.scenarios`) owns the open session's scenarios, read from
the store as the session opens, at start and on every switch, and again when this orbit takes
ownership. Those read at start and on taking ownership are each published once read, since a
frontend may have attached before the read; a switch's snapshot already carries them. Each
scenario added, and each change a Domain transition makes to one, is saved first, then held,
then published once, to the connections of the workspace, and logged in the session; a change refused, or one that leaves
the scenario as it was, publishes nothing, and a failed save raises, leaving the scenarios held
and the frontends as they were. Changes are made one at a time, each to the scenario as the last
left it. When the scenarios can't be read, it holds none, with an
`ErrorOccurred` coded `internal`: `The scenarios couldn't be read, so none are shown: <why>`.

The web app and `orbit overview` accept the event and ignore it for now.

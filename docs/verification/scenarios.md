---
type: concept
title: Hidden scenarios
description: What orbit stores of each hidden scenario, its two-field state of approval and status, the transitions between states, how its states reach frontends, and how its files stay in the store.
covers:
  - src/orbit/agent/domain/scenarios.py
  - src/orbit/agent/application/scenarios.py
  - src/orbit/agent/external/sqlite_scenarios.py
---

# Hidden scenarios

A hidden scenario is a behaviour test a coder must pass without seeing it: the coder sees only
its one-line title and its Given/When/Then sentence. So far orbit stores scenarios, decides
their states and sends them to frontends; nothing writes or runs them yet. The
[hidden scenarios plan](../plans/00112-feature-hidden-scenarios.md) records the rest of the
design.

## What's stored

Each workspace keeps its scenarios in the `scenarios` table of the
[SQLite store](../storage/sqlite-store.md), numbered per workspace from the `scenario_counters`
high-water mark, so an id is never given twice, even after its session is deleted. A scenario
(`Scenario`, in `orbit.agent.domain.scenarios`) holds:

- the session it belongs to, its `title`, its `sentence` and the `interface` it drives;
- `needs`, the ids of the tasks it needs before it can pass;
- its `author`, the planner (`planner`) or the scenario writer (`scenario-writer`), and when it
  was written (`at`);
- its state, as `approval` and `status`;
- its `files`, each by path with its text, and the `command` that runs it;
- `fix_attempts` and `write_attempts`, how many fixes and writes it has taken.

Since states and attempts are in the store, they survive a restart. The store's
`add_scenario`, `update_scenario`, `load_scenario` and `list_scenarios` (oldest first) are the
only way in or out; deleting a session deletes its scenarios, and purging a workspace deletes its
rows from both tables. A row that can't be decoded fails to read, naming the scenario (`S<id>`,
from `name_scenario`) and the fields that failed, with none of the row's values.

## Approval and status

A scenario's state is two fields rather than one of seven: its approval, `draft` or `approved`,
and its status, `waiting`, `failing`, `passing`, `disputed` or `retired`. Nothing waits for
approval: an unapproved scenario still runs and shows its result, so a draft scenario can be
failing, which one field couldn't say. A new scenario is a waiting draft.

## Transitions

Each transition is a Domain function of a `StoredScenario`, returning the next one, or a
`ScenarioRefused` with its reason:

| Function | Does | Refused |
|---|---|---|
| `approve_scenario` | draft → approved | already approved (`Scenario S<id> is already approved.`), retired (`Scenario S<id> is retired.`) |
| `save_scenario_files` | sets the files and command, status → waiting, one more write attempt | retired; no files (`Give the scenario at least one file.`); no command or an empty program (`Give the command that runs the scenario.`) |
| `record_scenario_run` | a pass → passing, a failure → failing, from waiting, failing or passing, whatever the approval; a disputed or retired scenario stays as it was | never |
| `dispute_scenario` | status → disputed | retired |
| `retire_scenario` | status → retired, from any state | never |
| `edit_scenario` | new title and sentence, approval → draft, status → waiting | retired |
| `wait_scenario` | status → waiting; a retired scenario stays retired | never |
| `count_scenario_fix` | one more fix attempt | never |

## How they reach frontends

`Scenarios` (`orbit.agent.application.scenarios`), which each workspace's host builds with its
store, owns the open session's scenarios as one tuple, replaced whole. It reads them as the
session opens, at start and on every switch, so a restart shows them with their states, and
reads them again when this orbit takes ownership from another, so it shows the states and
scenarios the owner left rather than those it read while read-only. A switch's snapshot carries
what it read (`open`); at start and on taking ownership, frontends may hold a snapshot from
before the read, so each scenario read is also published (`reopen`). `add`
saves a scenario, then publishes it; `change` applies a transition to the scenario as held,
returns a refusal without saving, and otherwise saves it, holds it, then publishes it, one change
at a time. Each goes out as a `ScenarioChanged`, built by `describe_scenario`, and every snapshot
lists them (see [Scenarios on the wire](../protocol/scenarios.md)). An unknown id is refused with
`No scenario S<id>.`, and scenarios that can't be read open as none, with an error.

## Files stay in the store

A scenario's files and command never leave the store but to run it: no log, span or error
message carries a file's text, no protocol model has a field for them, and a `Scenario`'s `repr`
leaves its files out.

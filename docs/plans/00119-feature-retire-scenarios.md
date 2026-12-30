---
type: plan
title: Retire scenarios requirements
status: done
date: 2026-12-30
---

# Retire scenarios requirements

The decisions for letting the owner retire hidden scenarios, which plan 00112 (Hidden scenarios) designed and whose rule, `retire_scenario`, nothing called.

## Goal

The owner can retire a hidden scenario that can never get a result, so it no longer counts, runs or holds a goal open.

## Decisions

1. A new command, `RetireScenarios(scenario_ids)`, beside `ApproveScenarios`, with the same id rules: at least one, each from 1. It's an addition within `PROTOCOL_VERSION` 7, which an older backend doesn't know and an older frontend never sends (over a new protocol version: a command is an addition, and the previous version's apps are unaffected).
2. It's handled as `ApproveScenarios` is: refused as other board commands are, by a read-only view and while storage is halted; refused whole, changing nothing, when an id isn't one of the session's scenarios or is already retired (`check_retirement`, in Domain); otherwise each is changed with `retire_scenario`, saved and published as a `ScenarioChanged`. A save failing partway keeps those retired before it, and a retry names the rest.
3. Only the person's command retires a scenario: no agent tool, the planner's included (over an agent tool: retiring is the owner's alone). Nothing in Orbit retires a scenario by itself.
4. Retiring settles what waits on the scenario through the paths that already treat a retired scenario so: `retire_scenario` clears the question; a pending confirmation and any run's result are dropped, as `decide_run` ignores a scenario that can't run; a held verdict is forgotten (`is_failure_over`); a queued writer's save is refused; the goal at auto depth leaves it out (`find_goal_scenarios`), deciding afresh as the change is saved. The arbiters' and fixes' tasks still pending for it are cancelled, `Cancelled: S<id> was retired` (over leaving them to run: a fix task refused nothing when it ran, and an arbiter would run only to be refused); one already running carries on, an arbiter's verdict then refused and a fix landing leaving the scenario retired.
5. The driving-orbit skill's driver gains `drive retire WS SCENARIO`, sending `RetireScenarios` for that one id, with its line in the skill.

## How it will be built

1. One task: the command, its handling and the cancelling of queued work, the driver's `retire`, the schema and web types regenerated, this record and the concepts.

## Out of scope

- The web app's button to retire a scenario, which comes with a later design.

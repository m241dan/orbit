---
type: plan
title: Cut wasted checks and reviews requirements
status: in-progress
date: 2026-12-24
---

# Cut wasted checks and reviews requirements

The requirements and agreed outline for cutting the checks and reviews that waste agents' time, from `.orbit/uploads/2026-12-24-orbit-tweaks-cut-wasted-checks-and-reviews.md` (the owner's planner input of 2026-12-24, checked against main at `a4eaabf`). This record stands without it.

## Goal

Stop spending agents' time on two avoidable things: whole unit-test runs that fail on a function's name or parameter count, and knowledge reviews that read the same docs twice. Along the way, count what each Claude run used correctly, so the savings can be measured.

## Definition of done

- For every change, a function with a name off the verb list, or with six parameters, fails "Quick checks", the first step.
- Orbit has five task checks instead of six, and every test that runs today still runs.
- Coders on Python and web code are told where the verb list is before they write a name.
- A Claude task's recorded tokens include its subagents', and no spend is counted twice.
- Orbit's own knowledge sweep starts by itself every 300 landings, not 50, and can still be started by hand.

## Checks

1. The naming, parameter-limit and docs-links tests run inside "Quick checks", for every change, as one more command: `uv run pytest -n 0 -q tests/test_contracts.py tests/test_parameter_limit.py tests/test_docs_links.py` (over a separate step: one more run to wait on and one more from the check budget). Quick checks keeps no `paths`.
2. The "Web names and docs links" step is removed, since Quick checks then runs both its test files (over keeping it: a duplicate run).
3. The unit tests keep their command and `paths`, and still run these files, for coverage (over dropping them from the unit tests: coverage would fall).

## Names

4. A coder may add a verb to `verbs` in `tests/function_names.toml` when none on the list says what the function does (over a closed list: verbs are added this way today). The lists of old noun names (`nouns`, `web_nouns`) still only shrink.
5. Orbit's `orbit` skill tells coders that a function's first word comes from `verbs` in `tests/function_names.toml` or is a question word (`is`, `has`, `can`), and that whoever renames or deletes a listed noun function removes its entry and lowers `NOUN_BASELINE_SIZE` or `WEB_NOUN_BASELINE_SIZE` in `tests/test_contracts.py` (over leaving it to the test's failure message: 117 web naming failures in 30 days).
6. The `orbit` skill is given for `web` too, beside `application` (over web coders not seeing the list).

## Usage counts

7. A Claude run's running total is `total_cost_usd` plus the token counts summed over every model in the result's `modelUsage` (`inputTokens`, `outputTokens`, `cacheCreationInputTokens`, `cacheReadInputTokens`), so subagents are included (over the result's `usage`, which leaves them out).
8. Each `TurnFinished` carries the difference from the last total seen for that Claude session, never below zero (over summing every result: a run that reports twice, or a resumed conversation whose total includes its earlier turns, is counted twice).
9. The last total is kept beside the session id in `Conversations`, so a resumed turn starts from it; the difference is worked out in a pure function.
10. A resumed turn with no earlier total, such as the first after orbit restarts mid-conversation, records its own tokens (the result's `usage`) and no cost, and keeps its total for the next turn (over saving totals in the session record: a session format change for one turn's cost).
11. `turns` and `duration_ms` stay as they are; a result without `modelUsage` falls back to `usage` as today; Kiro is unchanged.

## Reviews

12. Orbit's own `[triggers.knowledge-sweep]` runs every 300 landings; the knowledge review stays at 30 (over also moving the reviewer to Sonnet, or changing nothing until reviews at 30 have a measured cost: about 30 landings already touch the code behind nearly every concept). Downside: plans left `in-progress` by mistake are found later.
13. The sweep stays startable by hand through its shipped `manual = true`; `on = "manual"` isn't used, since orbit refuses it for this trigger, whose prompt needs a commit.
14. The shipped default of 50 is unchanged, since other projects move at their own pace.
15. The knowledge reviewer stays on Opus for now (over `model = "sonnet"` under `[roles.knowledge-reviewer]`, which would move its subagents too and may miss more).
16. The performance and security lenses keep running as they do (over fewer runs: together about 3% of spending, and security raised 2 of the 14 blocking findings).
17. Small test-gap findings keep becoming tasks; reviewers stay as strict.

## Decided for you

18. The difference function and the reading of a result's total live in a new Domain module, `orbit.agent.domain.claude_usage`, which `claude_cli.py` calls (over keeping them in the adapter: no fast test reaches logic there).

## How it will be built

1. Record the plan (this file).
2. Run the naming, parameter and docs links tests in Quick checks: one command added to "Quick checks", "Web names and docs links" removed, `tests/test_config_file.py` and the verification docs updated.
3. Tell coders where the verb list is: the `orbit` skill's "Names in transition", and `orbit` added to the `web` skills in `.orbit/config.toml`.
4. Record each Claude run's usage once, subagents included: `orbit.agent.domain.claude_usage` with `read_claude_total` and `find_usage_since`; `Conversations` keeps the last total per Claude session; `docs/runtimes/claude.md` updated.
5. Run orbit's own knowledge sweep every 300 landings: `[triggers.knowledge-sweep] every = 300`, its test and the configuration docs; this task sets the record's status to done.

## Out of scope

- Raising `max_checks`, or changing how check reuse works.
- Changing the naming rules, or renaming the old functions the lists still allow.
- Loosening reviewers, their limits or the number of review rounds.
- Stopping the knowledge reviewer from using subagents.
- Changing the shipped cadence of any trigger.

## Deferred

- Whether the knowledge reviewer moves to a cheaper model: the owner decides after two or three knowledge reviews at the new cadence, comparing each one's cost with the old average of about $90.
- Live checks: Quick checks' time in the habitat (over 30 seconds there, run its tests with `-n 2`); naming failures in the next 40 coder tasks; orbit's cost against Claude Code's last `total_cost_usd` for one knowledge review and a three-turn planner chat.

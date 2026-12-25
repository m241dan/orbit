---
type: plan
title: Check reuse requirements
status: done
date: 2026-12-12
---

# Check reuse requirements

The requirements agreed for letting verification count a coder's own final `run_check` passes instead of running the same steps again. They come from `.orbit/uploads/2026-12-12-orbit-design-reuse-the-agent-s-check-passes.md`, checked against the code; this record stands without it. The tasks below build them, in three phases.

## Goal

A coder usually runs every task check through `run_check` just before it calls `complete_task`, and verification then runs the same commands again on the same files; on Orbit itself that repeats about 90 seconds of unit tests with coverage on every task. Verification will count the agent's final runs as its own first steps, so they don't run twice.

The hard rule: reuse never weakens verification. A reused pass counts only when Orbit can show it is the same run verification would make now: Orbit ran it itself, on the same files, in the same environment, in the same order, with nothing but Orbit's own check runs since. Anything short of that, and the step runs again. The agent's say-so never counts.

## Definition of done

- An agent that runs every picked task check through `run_check`, in the configured order, all passing, and then calls `complete_task` with no other tool call in between, gets a verification that runs no step again. Each such step is shown as reused, not as a fresh pass.
- Each of these runs every step it covers again, each proved by a test: any file git sees changed since the run (tracked, or untracked and not ignored); any tool call other than Orbit's own between the run and `complete_task`, including one still running when the run started; a process the agent started that is still alive at `complete_task`; a run of that step that failed in the same window; a step run before a step that comes earlier in the config; a different command or step name; a different environment; a tree that can't be fingerprinted; an agent run that ended (a fix task, a fresh agent, a server restart).
- A step that changes files while it runs is never reused.
- A task whose agent ran no checks is verified exactly as today.
- Telemetry records each reused step as `reused` on the verification's `orbit.verify_step` span events, with a duration of 0, so the time saved can be seen.

## The rule

1. What makes a reused pass as good as a fresh run: it is the start of verification, run early — same tree, same command, same environment, steps in config order, and only Orbit's own calls since. Over a cache keyed by tree, command and environment: the tree id leaves out git-ignored files (`.venv`, build output, `.hypothesis`), so an agent could change what a check sees without changing the key.
2. Runs are recorded in memory, on the agent's run (`AgentRun`), for that run only. Over persisting them: a restart, a fix task or a fresh agent starts with no record and verifies every step, as today, which is simpler and never wrong.
3. The window: the agent's run keeps the ordered record of its tool calls since its last foreign call. Only Orbit's own `run_check`, `get_task` and `report_progress` don't clear it; every other call, Orbit's (`suggest_task`, `give_up`, …) or the runtime's (Read, Grep, Bash, Edit, a subagent call), clears it. Over allowing read-only runtime tools: Orbit can't prove they changed nothing; widen later if hit rates are poor.
4. Runs of steps verification doesn't pick (their `paths` don't match) may sit in the window and don't block reuse of the steps around them. Over clearing on them: their side effects are in the worktree today when verification runs fresh, so this is no weaker.
5. Order: a step is reused only if every picked step before it was reused too, and its run started before this one's. Reuse stops at the first gap and verification runs from there. Over any order: steps can feed each other through ignored files (a build, then tests of its output).
6. A step that failed and passed in the same window is not reused. Over taking the pass: a fail then a pass on the same files is a flaky step, and verification takes its own sample.
7. The environment is the habitat image digest when the step ran in a habitat, otherwise `host`. Over leaving it out: once habitats or agent identities land, a run made another way must not count.
8. A reused step gets a new step status, `reused`, shown in the TUI's verification panel and the web app as a passed step marked reused, and counts as passed everywhere a pass counts (fixes, landing, triggers). Over showing it as passed with a notice: too easy to miss.
9. The agent's brief says, where it describes `run_check`, that running the checks in the listed order as the last thing before `complete_task`, changing nothing after, lets Orbit count them and skip running them again. Over a new tool that runs all checks: out of scope.
10. Verification waits until the runtime's stream reports the `complete_task` call's own `ToolCallStarted`, up to 5 seconds; without it nothing is reused. Over judging at once: that start comes after every earlier call in the stream, so it marks the point where the record is complete.
11. At `complete_task`, Orbit scans for live processes carrying the agent's `ORBIT_PROCESS_TAGS` tag, as `kill_tagged` does; any besides the runtime's own process and its MCP servers means nothing is reused. Over assuming none: a background watcher could rewrite ignored files after the agent's last pass.
12. Named sets, the startup check and the recheck after a rebase run as today and pass no window.

## Edge cases

| Case | What happens |
| --- | --- |
| Agent edits a file, tracked or ignored, after its last check | The edit is a foreign call and clears the window; every step runs. |
| Agent runs a Bash command in parallel with `run_check` | The Bash call is in flight when the run starts, so that run isn't reusable. |
| A step rewrites files (a formatter) | Its tree before and after differ, so it's never reusable. |
| A check creates new untracked files | The after-fingerprint is taken after Orbit ignores them, so a clean pass still matches. |
| Tests ran before the build step they depend on | Order rule: they run again. |
| Agent ran only the slow step | Reuse needs every earlier picked step, so nothing is reused. |
| Config changes mid-task | The command or name differs, or an earlier step has no run, so it runs. |
| A step killed for memory, then passed on retry inside one `run_check` | One passing run, as `retry_kills` returns it. A `run_check` that comes out killed is recorded as failed. |
| Fingerprinting fails (`None` tree) | Nothing is reused; the step runs. |
| Two coders share a worktree | Another agent's edit changes the tree, so the step runs. |
| A step passed a `run_check` naming it, given `ORBIT_CHANGED_SINCE` | The pass ran only what the changes affect, so it's never reused: reuse stops there with `narrowed`, and that step and every one after it run. A later full pass of the step, from a `run_check` with no step, is reused as any other. |
| A fix task | A new agent run with its own empty window; its own final checks can be reused for its own verification. |

## Decided for you

13. The rule is pure domain code in `orbit.agent.domain.check_reuse`, fed classified calls; the application decides what a call is. Over matching runtime tool names in the domain: names differ per runtime.
14. Each runtime names Orbit's tools as its stream reports them (Claude `mcp__orbit__<tool>`, Kiro `@orbit/<tool>`), as `OrbitToolNames`. A name that doesn't match counts as foreign, so a wrong name loses reuse, never safety.
15. A `run_check` result is matched to the earliest pending `run_check` start in the stream naming the same step; a run whose start the stream hasn't reported is not recorded. Over recording it unmatched: its place in the order would be a guess.
16. `complete_task`'s own start neither clears the window nor counts as a run. Any foreign call still in flight when verification decides means nothing is reused, even one started after `complete_task`.
17. Of several passing runs of a step, the earliest one that started after the previous reused step's run is taken.
18. The design's proof steps for fix tasks ("Proven findings") don't exist in the code; when they land, a verification that runs them first passes no window.
19. The process check compares the agent's tagged live processes, by pid and start time, against a baseline taken at its first `get_task`, when the runtime and its MCP servers are up; any new one, or a scan that fails, means nothing is reused. Over naming the runtime's processes: which processes a runtime keeps alive isn't known per runtime, and a baseline needs no list.
20. An agent that exits without calling `complete_task` reuses nothing. Over reusing on exit: there's no completion start in the stream to mark the record complete.

## How it will be built

Phase 1, the rule as pure domain code:

1. Write this record.
2. Add the check window: `orbit.agent.domain.check_reuse` with `OrbitToolNames`, the call kinds `ForeignCall`, `CheckCall`, `SafeCall` and `CompletionCall`, `classify_call`, `CheckRun`, `CheckWindow`, `EMPTY_WINDOW`, `HOST_ENVIRONMENT`, and `record_call_start`, `record_call_finish`, `record_check_run`.
3. Add `count_reusable_steps(window, picked, tree_now, environment) -> int`, the number of leading picked steps that may be reused.

Phase 2, recording the window in the agent's run:

4. Each launcher names Orbit's tools (`OrbitToolNames`), and `AgentRun` feeds its runner's `ToolCallStarted` and `ToolCallFinished` into its `CheckWindow`.
5. `AgentRun._checked` fingerprints the root before and after each run, after Orbit ignores files it created, and records a `CheckRun`.
6. The brief's sentence on running the checks in order last.

Phase 3, verification uses the window:

7. Waiting for `complete_task`'s stream start and scanning for the agent's live tagged processes, through a port.
8. `Verifier.check` takes the window and environment, marks the reusable leading steps reused and runs the rest; telemetry records `reused`.
9. `reused` in the protocol's `StepStatus`, the schema and web protocol types, the TUI panel and the web app, and the verification docs; this record's status set to done.

## Out of scope

- Persisting runs across restarts, or sharing them between agents or tasks.
- Reusing results for named sets, the startup check, the recheck after a rebase, or reviewers' runs.
- A new tool that runs all checks at once.
- Allowing read-only runtime tools (Read, Grep) in the window.
- Anything from habitats beyond recording an image digest as the environment.

## Deferred

To check in a live session: both runtimes report a call's `ToolCallStarted` before it runs, parallel calls included; Claude reports `complete_task`'s start within the 5-second wait; subagent calls appear in the stream; which processes stay alive under the runtime between tool calls, so the process scan names them as the runtime's own.

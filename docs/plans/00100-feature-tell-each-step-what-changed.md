---
type: plan
title: Tell each step what changed requirements
status: in-progress
date: 2026-12-25
---

# Tell each step what changed requirements

The requirements and plan for phase 2 of the design "Faster checks for unrelated changes" (`.orbit/uploads/2026-12-25-faster-checks-for-unrelated-changes.md`, checked against `4e9cf5e7`). Its phase 1, skipping in `run_check` what verification would skip, is built (`1bb063d9`). This phase gives a step the means to run only what a task's changes affect in a coder's own `run_check`, while verification keeps running every step in full and never counts a narrowed run as a full one.

## Goal

Every Orbit task pays for the whole Python suite whenever it changes anything a Python test reads. This phase lets a configured step learn, in a coder's own `run_check` of that step, the tree its changes start from, so a later phase can make the unit tests run only the affected tests there. Two rules stay intact: 100% coverage stays required in verification, and a stale or partial result never counts as a pass. `PROTOCOL_VERSION` stays 7 and the protocol doesn't change.

## Definition of done

- Every acceptance check and test this record names passes:
  - Neither `coder.md` nor `overview-writer.md` tells an agent to run every check one by one.
  - A step marked `narrows = true` gets `ORBIT_CHANGED_SINCE`, the tree id that `paths` diffs against, in a coder's `run_check` naming it when Orbit knows that tree and the files have changed since, and never in verification, the habitat's proof, a named set's run, the recheck or a `run_check` with no step.
  - A step that passed narrowed in `run_check`, with every earlier step reused, still runs in verification; the same step passed in full is reused; a narrowed pass followed at once by a `run_check` with no step is reused in full.

## Instructions

1. Step 5 of `coder.md` and of `overview-writer.md` match the brief `get_task` gives: run single checks with `run_check` while working, and make a `run_check` with no step the last call before `complete_task`; fix the first failure it reports, then run `run_check` with no step again; over leaving "run every check yourself, in order", which, followed alongside the brief, runs every check twice.
2. Step 6 of `coder.md`, after a failed verification, adds the `run_check` with no step as the last call before claiming done again, as the fix reply already says; over leaving it to the fix reply alone, which the instructions then contradict.

## The narrows field

3. `VerificationStep` gains an optional boolean `narrows`, default false, read from `.orbit/config.toml` with the other step fields, shown by `orbit config show` as `verification.steps.<n>.narrows`, in the reference config, and documented in `docs/verification/steps.md`; over a per-repository env flag, which isn't generic to the repositories Orbit runs.
4. Steps without it behave exactly as today.

## ORBIT_CHANGED_SINCE

5. A step with `narrows = true` gets `ORBIT_CHANGED_SINCE=<tree id>` in its container's variables only when it runs for an agent's `run_check` that names the step, the start tree is known, and the tree now differs from it; over passing it everywhere, which would narrow verification.
6. The start tree is the one `paths` diffs against: the task's start tree, or for a fix its chain start, as `_choose_trees` picks it; an unknown start (a fix with no known target, or no tree taken) passes nothing, so the step runs in full.
7. Left out when nothing has changed since that start, so a coder's first look at the checks runs them in full.
8. It's passed as a parameter down to the container's variables, not a global; a step the system killed and Orbit runs again keeps it.
9. Verification, the habitat's proof, a named set's run, the recheck before landing and a `run_check` with no step never pass it: `AgentRun._run_one` asks for it and `Verifier.run_pass` never does.
10. The tree must be readable inside the step's container, where the checkout is an overlay with the mirror's objects read-only beside it: `git diff <tree>` works there, checked by a test.

## A narrowed run is never reused

11. Each `CheckRun` records whether its run was given `ORBIT_CHANGED_SINCE`, and such a run is never reused; over reusing it, which would count a partial run as verification's full one.
12. A later full pass of the same step, as a `run_check` with no step makes, still can be reused, and runs that ran in full are reused as today.
13. When narrowed passes are all the step has, reuse stops there with a new `ReuseReason`, `narrowed`, worded `<step> ran only what the changes affect`; verification runs that step and every step after it, and steps before it are still reused (🔁).
14. A failed run still gives `run_failed`, narrowed or not.
15. The rule goes into plan 00068's edge cases and the reuse conditions and reason list in `docs/verification/steps.md`.

## Decided for you

16. The decision is a Domain function, `choose_changed_since(step, start, now)` in `orbit.agent.domain.verification`, returning the start tree id or nothing, with the variable's name as `CHANGED_SINCE_VARIABLE`; `Verifier.find_changed_since` applies it with the start `_choose_trees` picks; over deciding in the container adapter, where no fast test reaches it.
17. A run's scope is `RunScope = Literal["full", "narrowed"]` in `orbit.agent.domain.check_reuse`, on `CheckedStep.scope` and `CheckRun.scope`, defaulting to `"full"`; over a bool, which the code style forbids.
18. Among a step's runs, `narrowed` is judged after `no_run` and `run_failed`, and the other reasons on its latest full passed run; over judging the latest run whatever its scope, which would blame a narrowed run for a full run's tree change.
19. The reference config shows the field through a second `[[verification.steps]]` example, a task check with `paths` and `narrows = true`, since the reference leaves default values out.

## How it will be built

1. Write this record.
2. One instruction for the last checks: step 5 of `coder.md` and `overview-writer.md`, step 6 of `coder.md`.
3. Add the `narrows` field: `VerificationStep.narrows`, `config show`, the reference config, the docs.
4. Pass `ORBIT_CHANGED_SINCE` to narrowing steps in a coder's named `run_check`: `CHANGED_SINCE_VARIABLE` and `choose_changed_since` in `orbit.agent.domain.verification`, `Verifier.find_changed_since`, `Verifier.run_one`'s `changed_since`, threaded through `StepImages.make_runner` to `_run_from_digest`.
5. Never reuse a narrowed pass: `RunScope`, `CheckedStep.scope`, `CheckRun.scope`, the `narrowed` reason; this record's status set to done.

## Out of scope

- Narrowing the unit tests in verification, or replacing verification's full run.
- Raising `PROTOCOL_VERSION` or changing the protocol.

## Deferred

- The owner's stop: Orbit waits here for the owner to update the Orbit doing the building to one with this phase, read this phase's reuse notes, and settle phase 3 of "make check reuse happen".
- The design's phase 3 (`tools/affected_tests.py`, `READS` declarations and their contract tests, and setting `narrows = true` on this repository's unit test step) and phase 4 (caching mypy in CI), planned only after that stop.

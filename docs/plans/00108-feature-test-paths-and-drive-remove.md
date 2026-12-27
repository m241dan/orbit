---
type: plan
title: Test paths and drive remove requirements
status: in-progress
date: 2026-12-27
---

# Test paths and drive remove requirements

The decisions for two small changes the owner asked for once Orbit ran plan 00106 (Proven findings): naming Orbit's own Python test files for the fails-before check, and a `remove` command for the driving-orbit skill's driver.

## Goal

Orbit's own verification checks that a fix's new Python tests fail before the fix, and an assistant driving Orbit can take a task off the list.

## Definition of done

- `.orbit/config.toml` has one `[[verification.test_paths]]` entry, for the Python tests, and Orbit loads it.
- `drive remove WS TASK` sends `RemoveTask` and reports Orbit's answer, as `drive accept` does, with its line in the skill's SKILL.md and its tests.

## Test paths

1. One entry, `paths = ["tests/**/test_*.py"]`, `command = ["uv", "run", "pytest", "-q", "-n", "0"]`, with a one-line comment, placed after the last `[[verification.steps]]` block and before `[verification.sets.stack]`. `tests/**` matches `tests/test_x.py` too, as `**` matches no directories as well.
2. A new test marked `podman` needs no other command or globs (over leaving `tests/test_*_real.py` out of the globs: the run would then miss those fixes' tests for nothing). The fails-before run uses the task's own check image, which is shared, not sealed, so its container gets `test_access` from `[habitat] test_podman = true`: the runner binds in the test Podman and sets `ORBIT_PODMAN_TESTS=1`, `ORBIT_PODMAN_USERNS_TESTS=1`, `ORBIT_TEST_CONTAINER_HOST` and `ORBIT_TEST_SCRATCH` (`grant_test_access`, `build_test_env`). So the podman test runs for real and, on the code before the fix, fails on an assertion, which confirms it. Without a test Podman the runner refuses every check container, not only this one, so a podman test is never skipped silently into a pass.
3. The command needs no `--no-cov` (pytest's `addopts` carry no coverage; `tools/affected_tests.py` adds it) and sets `-n 0`, overriding `addopts`' `-n auto`, so the few new files run on one worker.
4. No entry for the web app's Vitest tests (over adding one): `npm --prefix web run test` runs with 100% coverage thresholds over `web/src`, so a run of one new file fails whatever its tests do, and whether Vitest 5.1.2, run inside `web/`, matches the root-relative paths it's given (`web/src/x.test.ts`) can't be shown from the code; it can be added once a run shows it.
5. No `[spec]` table: the default folder is right.
6. `docs/verification/steps.md` stops saying Orbit's own config doesn't set `test_paths`.

## Drive remove

7. `drive remove WS TASK` (help `take a task off the list`) builds `RemoveTask(task_id=TASK)` in the driver's `BUILDS`, beside `accept`, and goes through the same `act` workflow: it views the session, sends the command, and prints `remove: <disposition>, in <workspace label>.` (over a separate workflow: `act` already handles every board command's answer and refusal).
8. Orbit refuses it while the task runs; the driver fails with Orbit's reason, exit 1, as every refused action does.
9. SKILL.md's command table gets the line `| take a task off the list | drive remove WS TASK |` after `accept`'s.

## How it will be built

1. Record the plan: this file, its index line and a log line.
2. Set Orbit's own `[[verification.test_paths]]` for the Python tests, and update `docs/verification/steps.md`.
3. Add `drive remove`, its SKILL.md line and its tests, and set this record's status to done.

## Out of scope

- A Vitest entry in `test_paths` (decision 4).

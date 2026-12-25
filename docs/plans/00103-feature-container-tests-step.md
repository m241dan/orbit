---
type: plan
title: Container tests step requirements
status: in-progress
date: 2026-12-25
---

# Container tests step requirements

The requirements and plan for the design "Container tests in their own check step" (`.orbit/uploads/2026-12-25-container-tests-in-their-own-step.md`, written against `ef2d5849`), both of its phases, planned without a stop between them. This record stands without the upload. `PROTOCOL_VERSION` stays at 7: nothing here touches the protocol.

## Goal

Orbit's unit test step takes a median of 221 s in its check containers, about 65 to 75 s of it the tests marked `podman`, which start real containers through the test Podman. They matter only when the code that runs containers changes. They get a check step of their own that runs only for such changes, so most tasks' full runs get about 70 s shorter. Two small fixes ride along.

## Definition of done

- The "Unit tests with 100% coverage" step never runs a test marked `podman`, whether it runs in full or narrowed, and still requires 100% coverage.
- A new verification step runs every test marked `podman`, the user-namespace ones included, and only for changes to files its `paths` name.
- A test fails when a module the `podman` tests import directly isn't named by the new step's `paths`.
- The new step fails, rather than passing with everything skipped, when the test Podman isn't there.
- CI is unchanged: it still runs the unit tests and, in its own job, the real-Podman tests.
- The two small fixes of Phase 2 have landed.
- Every acceptance check of the design passes: in a live session, a task changing no container code shows the new step wasn't needed and its unit tests take about 150 s rather than 221; a task changing container code runs both steps, and check reuse counts both.

## Telling the tests apart

1. By the existing `podman` marker: `-m "podman"` and `-m "not podman"`; over a new marker: two markers would drift.
2. The unit test step, `tools/affected_tests.py`, adds `-m "not podman"` to both its full command and its picked command; over leaving narrowed runs alone: a coder's run_check would still pay for them.
3. A narrowed run whose every picked test is deselected (pytest's exit status 5, such as when only `tests/test_podman_real.py` changed) passes its test run and still checks the coverage of the changed sources; over failing it: nothing was wrong. In the full run, 5 stays a failure; over passing it: a full run that runs nothing is broken.

## The new step

4. Named "Container tests (real Podman)", placed straight after "Unit tests with 100% coverage"; over the end of the list: the cheaper, likelier failure is found first.
5. Its command is `sh tools/container-tests.sh` followed by every test module holding `podman` tests, by path. The script fails, naming what's missing, unless `ORBIT_PODMAN_TESTS=1`, `ORBIT_PODMAN_USERNS_TESTS=1` and non-empty `ORBIT_TEST_CONTAINER_HOST` and `ORBIT_TEST_SCRATCH` are set, the variables the runner gives check containers with `[habitat] test_podman`; then it runs `uv run pytest -m podman --no-cov -n 4 -q` over the modules it's given. Over a bare pytest command: with a variable missing every test skips and the step passes. Over discovering the modules in the script: the config names what the step runs, and a test holds the list complete.
6. No coverage (`--no-cov`); over measuring it: the unit tests reach 100% without these tests.
7. No narrowing; over `narrows = true`: its `paths` already do that.
8. Four workers (`-n 4`) on this 6-CPU, 11.4 GiB machine; over `-n auto`: verification steps set parallelism explicitly, with headroom for the containers.
9. Its `paths` are wide on purpose: name patterns under `src/` for the container, runner, Podman, habitat, egress, gateway, runtime, mount and checkout code (such as `src/**/*runner*`), `deploy/**`, `.orbit/**`, `pyproject.toml`, `uv.lock`, `tools/container-tests.sh`, the `podman` test modules themselves and the `tests/` helpers they import, plus single files where no pattern fits. When unsure whether a file belongs, it's included; over single files only: a new file is covered from the start.
10. `tests/test_egress_real.py`'s `allow-list` case still skips without `ORBIT_TEST_UPSTREAM_HOST`, as in today's checks; over requiring it: nothing reaches into check containers.

## The guard

11. A test in `tests/test_config_file.py` finds the `podman` test modules itself (every `tests/test_*.py` whose source carries `mark.podman`) and fails when an `orbit` module or `tests` helper module that one of them, or `tests/real_podman.py`, imports directly resolves to a file no glob of the new step's `paths` matches, naming the module, its importer and the step; over every module reached indirectly: that is 301 of 437 modules and would run the step for about half of all commits. Assumption: a break that comes only through an indirect import is caught by CI after the push.
12. A package's `__init__.py` named only as the base of a `from` import doesn't count; over counting them: Orbit's package files hold no code, and every package would join the paths.
13. The same test fails when a `podman` test module isn't among the step's command arguments, naming it; over trusting the list: a new module would silently never run.

## Small fixes

14. `tests/test_driving_skill.py::test_watch_goes_on_when_the_session_works_again_within_the_quiet_time` (0.1 s of quiet, events told after 0.02 s of real time) stops depending on real time being short while proving the same: a session that works again within the quiet time keeps the watch going. Tests only, unless a small change to how the time is passed in is clearly better; siblings with the same pattern get the same fix.
15. `deploy/load-images.sh`, after its loads and targeted removals, also prunes the runner's Podman: `podman image prune --force --filter label=io.orbit.stack=true --filter label!=orbit.runner --filter until=24h`, through `podman-compose exec -T runner`, carrying on with a message when it fails. Checked against the code: no image the runner builds carries `io.orbit.stack` from Orbit's own stages (`orbit-tools` and `bootstrap` carry no label, habitats are built from the project's Dockerfile and slices `FROM` the habitat), but a project's Dockerfile could build `FROM localhost/orbit:latest`, which the runner holds; every image the runner builds carries `orbit.runner=<id>` (`runner_rules.build_build_arguments`), so `label!=orbit.runner` keeps prune from ever taking one; over pruning by `io.orbit.stack` alone: it could take a habitat's image; over leaving it out: old images keep piling up. Prune never takes an image a container uses, and without `--all` only untagged ones.

## How it will be built

1. Write this record.
2. Add "Container tests (real Podman)": `tools/container-tests.sh`, the step in `.orbit/config.toml` with its `paths`, its tests, the guard, and the docs of the step.
3. Leave the `podman` tests out of the unit test step: `-m "not podman"` in `tools/affected_tests.py` with exit status 5 handled, and the docs of the unit test step.
4. Make the watch test independent of real time.
5. Prune the runner's old Orbit images in `deploy/load-images.sh`, and set this record's status to done.

## Out of scope

- Making the `podman` tests themselves faster.
- Moving Podman's storage to another disk.
- Changing `[habitat] test_podman`, or giving only some steps the test Podman.
- CI's workflow, which stays as it is.

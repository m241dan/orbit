---
type: plan
title: Check temp files in memory requirements
status: done
date: 2026-12-25
---

# Check temp files in memory requirements

The requirements and plan for the design "Keep check containers' temporary files in memory" (`.orbit/uploads/2026-12-25-check-temp-files-in-memory.md`, written against `19837212`), its one phase. This record stands without the upload.

## Goal

Let a project keep `/tmp` in memory while its checks run, so checks that write many small synced files don't wait on a slow disk. Orbit's unit tests took about 147 s until 2026-12-24 11:42 UTC and 220 to 250 s since that evening, when Podman's storage moved to a disk whose synced writes take 12 to 22 ms instead of about 1 ms. The disk is the likely cause, not a proven one: the tests also went from 4 to 5 workers in that gap. `PROTOCOL_VERSION` stays 7; the frontend protocol doesn't change.

## Definition of done

- A new optional habitat setting gives each check container a `/tmp` in memory, with a size limit. Without the setting, check containers start exactly as today.
- Only containers that run verification steps get it. Agents' own containers don't.
- A check that fills it fails with the program's own "no space left on device" error, and its container's memory limit is unchanged.
- Orbit's own tests delete a passing test's temporary folder as the test ends, so the space used at any moment stays small.
- A test against real Podman shows that `/tmp` in a check container is a tmpfs of the configured size.
- Every acceptance check named under each area below passes, and the full suite passes at 100% coverage.

## The setting

1. The setting is opt-in, one key in the project's `[habitat]` table of `.orbit/config.toml`, `check_tmp_mb`, a whole number of MB, unset by default; over turning it on for every project, as a size suited to Orbit could make another project's checks run out of space. (Assumption carried from the design.)
2. It lives in the project's `[habitat]`, beside `test_podman`, the other setting only check containers get; over the machine's `[habitats]` table beside `memory_mb`, since the size suits one project's checks, and the owner turns it on in Orbit's own `.orbit/config.toml`.
3. A value that isn't positive is refused as `.orbit/config.toml` is read, naming `habitat.check_tmp_mb`; over accepting 0 as "off", since leaving the key out already means off.
4. A value that isn't below the memory limit the checks run with, the machine's `[habitats] memory_mb`, is refused as the project's config is read, naming both keys and both sizes; with `memory_mb = 0`, no limit, any positive size is accepted. Over clamping it silently, which would hide the mistake.
5. The memory limit doesn't change: files in the tmpfs count towards the container's memory limit (4096 MB for Orbit's checks; the unit tests were measured at a 3.3 GB peak with five workers), and the docs say so; over raising the limit by the tmpfs size, which would let checks take more of the machine than the memory gate counts.
6. The habitat builder can't set or change it: a proposal may still change only `[habitat]`'s `dockerfile`, `target` and `inputs`.
7. Like `test_podman`, it's read as the workspace opens; a landed change takes effect the next time the workspace opens.
8. `orbit config show` lists it as `habitat.check_tmp_mb`, and the reference config carries it commented out.

## The check containers

9. Every container that runs verification steps gets it: a claim's verification, an agent's `run_check` (each of its steps runs in a container of its own), the recheck, a named set, tree setup, a paired task's integration pod and the habitat's proof. Agents' turn containers never do.
10. The runner starts such a container with `--tmpfs /tmp:rw,exec,nosuid,nodev,mode=1777,size=<N>m`: the mode `/tmp` normally has, `nosuid,nodev`, and explicitly `exec`, since Podman's tmpfs default is `noexec` and tests write and run scripts there; over a bind of a host tmpfs, which the runner would have to create and clean up.
11. A check that fills it fails with the program's own "No space left on device" error; Orbit adds no wording of its own.
12. The size travels on the runner's wire as the start request's optional `tmp_mb`, left out of the request when unset, so a check container without the setting starts exactly as today, even through a runner that predates the field.
13. The runner refuses, naming the reason, a spec asking for `tmp_mb` whose `kind` isn't `check`, a size that isn't positive, and a size that isn't below the spec's memory limit when it has one; as it refuses test access for a container that isn't a check's.

## Orbit's own tests

14. A passing test's temporary folder is deleted as the test ends: `pyproject.toml` sets `tmp_path_retention_policy = "failed"`, and `tests/conftest.py`'s own `tmp_path` fixture, which pytest's policy doesn't reach, follows it, deleting its folder after a passing test and keeping a failing one's; over keeping every folder, measured at about 500 MB for a full run, which with a 3.3 GB peak is too close to 4 GB.
15. Tests that relied on a passing test's folder staying are fixed.
16. The tests' temporary folders land under `/tmp` inside a check container (nothing sets `TMPDIR` there), and the largest space a full run uses there at once is measured and written below, as the size to configure is chosen from it.

## How it will be built

1. Write this record.
2. **Start check containers with an in-memory /tmp**: `ContainerSpec.tmp_size` (`Memory | None`), the wire's `WireSpec.tmp_mb`, the runner's refusals and `--tmpfs` arguments in `orbit.agent.domain.runner_rules`, and `StepRun.tmp_size` and `ContainerSite.tmp_size` carried through every step container, all unset by default; a real-Podman test.
3. **Add [habitat] check_tmp_mb**: `HabitatConfig.check_tmp_mb`, the refusals, `choose_tmp_size` beside `choose_test_access` in `orbit.agent.domain.habitat_proofs`, wired where the workspace host and the habitat builder build their check containers, the reference config, `orbit config show` and the docs.
4. **Delete passing tests' temporary folders**: the retention policy and the `tmp_path` fixture, the measured peak written into this record, and this record's status set to done.

## Out of scope

- Turning the setting on in Orbit's own `.orbit/config.toml`: the Orbit doing the building doesn't know the field until it's updated. The owner turns it on afterwards, with a size chosen from the measured peak, and compares the unit tests step's times over about 20 passing runs.
- Moving Podman's storage, or changing any memory limit or the number of test workers.
- A benchmark.

## Measured peak

A full unit test run, as the unit tests step runs it (`uv run pytest --cov --cov-fail-under=100`, `-n auto` giving 12 workers on the 6-CPU machine measured), peaked at 6.2 MB in pytest's base temp root, and 6.8 MB on a second run, with passing tests' folders deleted as they end. Without the deletion (the same run with `-o tmp_path_retention_policy=all`, every folder kept) it peaked at 513 MB, all of it still there when the run ended. Each figure is the largest `du -sk` of `/tmp/pytest-of-<user>`, emptied before the run and sampled every 0.5 s until pytest exited. Nothing a check container gets sets `TMPDIR` (the proof spec's env, `.orbit/Containerfile`, `.orbit/config.toml` and `tools/setup-worktree.sh`), so the tests' folders land under `/tmp` there.

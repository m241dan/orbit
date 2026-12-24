---
type: plan
title: Backend simplification requirements
status: in-progress
date: 2026-12-24
---

# Backend simplification requirements

The decisions and the build order agreed for simplifying `src/orbit/agent/application` and `src/orbit/agent/domain`, from a review of an earlier commit.

## Goal

Less code and fewer tests in the backend's application and domain layers, with the behaviour, the wire protocol (the frontends' and the runner's), stored data, the CLI's output and the configuration files as they are, except where a decision names a removal.

**Done** when each item below is done or the report of its task says why it stays, behaviour, stored data and the protocol are unchanged, and every check passes, with coverage at 100%.

## How every task works

1. Read the code first: names are right where line numbers may have moved. An item that turns out wrong, saves next to nothing, or needs a behaviour change not named here is left, and the task's report says so.
2. Prefer the smallest form: delete, then reuse what exists, then write something new. A shared helper earns its place by removing more than it adds. Tests that pinned a removed or merged thing go with it; behaviour that stays keeps its tests, moved if need be.
3. Each task updates the docs concepts covering the code it changes, and `docs/log.md`. `docs/plans`, older log entries and `design/` stay as history. Entries of `tests/function_names.toml` whose function goes are dropped. A name `orbit.agent.api` re-exports follows its rename or removal there.
4. Left as they are: the pair-landing retry methods, the matches in `work_commands.py`, the later-version settings block, the two front-matter parsers, the removed-setting messages and the refusal wording tables. `domain/check_reuse.py`'s `CheckRun` is a different class from `check_run.py`'s and stays.

## Application

5. **Memory gate.** `MemoryGate` and `MemorySeat` (`memory_gate.py`), `ControlPlane.gate_memory`, `PlaneParts.free_memory`, `CheckSeat.memory`, the work lane's `_wait_for_memory`, `_leave_board` and `_short_of_memory`, the host's and served set's gate, the `ReadAvailableMemory` port and `read_available_memory` go: nothing in production can arm the gate, as every plane has a container capacity. `ContainerMemory`, the `waiting_for_memory` activity it feeds, `read_memory_capacity` and their tests stay. `min_free_memory_gb` still loads without effect or a new warning, so existing config files start; the reference config no longer advertises it, and `docs/serving/server-settings.md` says it is accepted and ignored.
6. **Run addresses.** A hook where run containers start and stop (`cleanups.py`) records and forgets run addresses, in place of the `AddressingRuntime` decorator re-declaring every runtime method. The address is forgotten before the container is stopped, on the cancelled path too. Each workspace keeps its own address book, as today. Over one shared book: uniqueness across workspaces would need showing for no saving.
7. **Check runs.** `check_run.py`'s `CheckRun`, `CheckRunSite` and `CheckWording` fold into `SetRun`, their only user. On cancelling, the order stays: the step marked cancelled, the notice, the re-raise, the exit published as killed.
8. **Waiting and parked work.** The work lane holds `SavedWaiting` and `SavedParked` as its state, in place of its private `_Waiting` and `_Parked`. `SavedWaiting.count` is at least 1; no path may make one with 0.
9. **Retried saves.** One small kept-value type holds the lock, wanted value, save and retry after a halt that `FiredTimes` and `ReviewCount` both repeat. `record_moves`, `merge_holds` and `usage_recorder` share only the wrapper, and only if that saves lines.
10. **Workspace host commands.** A named union for the host's commands, `_admitted` inlined, `SessionSwitcher.handle` and `_NoAuto` (with `AutoHolder` if it goes unused) deleted, and the switcher's repeated `record is None` branches split once.
11. **Landings.** `MakeLandings`, `build_landings` and `LandingParts.make_landings` go; callers build `PairLandings` directly.
12. **Plane parts.** `PlaneParts` holds one `HabitatParts` value in place of three copied fields; the runtime is required; one helper records rather than raises for `remove_leftovers` and `set_registries`.
13. **Session parts.** The `SessionParts` TypedDict repeating `Snapshot`'s fields goes, if the replacement stays type-checked.
14. **Review bookings.** The review lane keeps one booking record per review task in place of dicts keyed by review. The saved `LaneSnapshot` keeps its format, and an old record with only a job or only a batch still loads.
15. **Publishing.** One `Publishing` argument replaces the `reviewed`/`reviewed_quietly` and `fan_in`/`fan_in_quietly` twins in `triggers.py`.

## Domain

16. **Podman removals.** One removal result replaces `ImageRemoval` and `NetworkRemoval`, with one removal in `podman_runner.py`. The runner's wire stays as it is.
17. **Habitat builds.** `check_build` takes the habitat record or `None`, and the rebuild step is a plain condition, in place of `NoBuilder`, `BuilderReady`, `StartRebuild` and `QueueRebuild`.
18. **Repository state.** `TypeAdapter`s over the domain dataclasses replace the pydantic mirrors `_Knowledge`, `_ReviewCount`, `_SavedHold` and `_SavedFindingHold` in `repository_state.py`. Rows stored today read back the same, shown by a test with today's JSON, and the `kind` key stays in what is written.
19. **Runner checks.** The checks in `runner_rules.py` and `runner_networks.py` become generators yielding refusals in the same order, wrapped in a tuple wherever their truth is tested, as a generator is always true. These refusals are a security boundary: each keeps its test.
20. **Argument builders.** One set of argument builders for containers and pods, by kind.
21. **Batch marks.** One `mark` function replaces the batch `mark_*` functions that differ only by state.
22. **Planner batches.** The review planner holds `BatchSnapshot` and replaces it, in place of the mutable `_Batch` with the same fields. `landed`, `ended` and `removed` store the change before asking what is due.
23. **Retired roles.** The steps that upgrade unfinished tasks of retired roles as a session opens go (`sessions.py`, `endings.py`, `switcher.py`): no stored session holds one. Sessions with completed super-reviewer tasks still open, shown by a test. `RETIRED_ROLES` stays for the config message, and any ending stored on finished tasks still reads.

## How it will be built

1. Write this record.
2. Fold the check run into `SetRun` (7).
3. Drop `SessionParts` (13).
4. Read repository state through `TypeAdapter`s (18).
5. One batch `mark` (21).
6. `check_build` on the habitat record (17).
7. Delete the memory gate (5).
8. `PlaneParts` holds `HabitatParts` (12).
9. Build `PairLandings` directly (11).
10. Record run addresses from a start/stop hook (6).
11. One podman removal result (16).
12. Runner checks as generators (19).
13. One set of argument builders (20).
14. One kept-value type for retried saves (9).
15. The work lane holds `SavedWaiting` and `SavedParked` (8).
16. A union for host commands and a simpler switcher (10).
17. Drop the retired-role upgrade steps (23).
18. One `Publishing` argument (15).
19. The planner holds `BatchSnapshot` (22).
20. One booking record per review task, and mark this record done (14).

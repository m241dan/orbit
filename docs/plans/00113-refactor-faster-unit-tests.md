---
type: plan
title: Faster unit tests requirements
status: in-progress
date: 2026-12-29
---

# Faster unit tests requirements

The decisions for bringing the full unit test step's time down without losing any protection. Planned from the owner's design `.orbit/uploads/2026-12-29-faster-unit-tests.md`; what it settles is restated here.

## Goal

The full unit test step ("Unit tests with 100% coverage", `tools/affected_tests.py` run without `ORBIT_CHANGED_SINCE`) has crept up from about 98 s to 128 s since December 26, and every task waits for it. Bring it down by replacing real waiting, repeated process starts and repeated source scans with cheaper ways to test the same thing, and by merging test cases that check the same behaviour twice.

## Definition of done

1. The full unit test step, as Orbit records it in this project's own checks, typically takes under 105 s with nothing else running.
2. 100% coverage and every check, set and gate are as they were. No test is skipped, loosened, or moved out of the unit step to make it faster.
3. Every behaviour a changed or merged test pinned is still pinned. The mutation set still passes.
4. The commits say which tests were merged and which test still covers each case.

## Rules every task keeps

1. Progress is measured from the times Orbit's normal checks record; no task runs benchmarks or timing experiments of its own; over measuring each change: the owner ruled out experiments that use the server's processor.
2. Workers, memory, timeouts, `addopts`, the coverage gate and which tests a check runs stay as they are; over tuning them: the same settings keep the times comparable.
3. A test is removed only when another named test fails for the same mistakes, and the commit names it; cases that only look alike stay; over trimming by similarity: that loses protection silently.
4. Real waits go through the clock, sleep port or gate the code already takes, or a test-side gate (a monkeypatched function that sets an event when the code reaches it); an injected clock is added only where the code already has one nearby; production behaviour doesn't change; over adding clocks everywhere: that changes production code for tests.
5. A shorter real timeout is used only where its length doesn't matter and the margin can't make the test pass without testing its case; a change that could make a test pass vacuously, or flake on a loaded machine, is left out and the task's summary says so; over shortening every timeout: a short timeout that races what it times protects nothing.
6. At least one real-process test stays for each real boundary: the launcher, git, the runner's shell scripts, sockets, interpreter start-up and locale; the rest of the cases move to the pure rule behind it; over keeping every real run: they repeat the same boundary.
7. A shared cache of parsed sources keeps only what the tests need of each file, never every file's syntax tree, since each of the up to 12 workers would hold its own copy in 11.4 GiB; over caching trees: memory would grow by hundreds of megabytes per worker.
8. Where a speed-up would lose protection, the test is left as it is and the task's summary names it.

## Left as they are, and why

- `tests/test_bounded_redaction.py`'s differential property over long strings: fewer or smaller examples would narrow what it compares.
- `tests/test_redaction.py`'s megabyte cases: they guard against catastrophic backtracking and pin the real `LARGEST_RECORD` boundary.
- The single interpreter starts of `tests/test_cli_help.py` (`-I -m orbit`), `tests/test_telemetry_startup.py` (the SDK never imported), `tests/test_config_file.py` (an ASCII locale) and `tests/test_domain_imports.py`: each is the only check of its boundary.
- `tests/test_podman_runner.py`'s relay delay and `tests/test_mcp_host.py`'s every-tool call: a shorter delay could pass without testing its case, and the every-tool test is the one real HTTP path for every tool.
- The six cases of `tests/test_checkout_tree.py`'s global hooks and fsmonitor test: each is a different git path.

## Declared interface

None: the plan changes tests only, with no component boundary, so it has no hidden scenarios.

## How it will be built

Phase 1, the slowest tests:

1. Write this record.
2. Make `tests/loop_quiet.py`'s `quiet_within` tell the test harness's own threads from the test's, so it stops waiting its whole window under xdist when the loop is idle.
3. Have `tests/test_contracts.py`'s scans of `src/orbit` and of the Python sources read and parse each file once per run, keeping only each contract's findings.
4. Run the runner's process-listing script once per shell with every hostile program and child at once, move the forged-output variants to `parse_process_stats`, and build accepted specs directly in the start-argument property.
5. Run the driving skill's launcher for real once, through the interpreter lookup, and test the lookup's other case with a stand-in interpreter.
6. Prepare one checkout for all of `tests/test_checkout_tree.py`'s untrusted-key refusals, share the planted submodule, and move the per-key decisions of `tests/test_git_checkouts.py` to `find_untrusted_config`.
7. Check every workspace flagged before in one pair of serves in `tests/test_serve.py`, with the identity skip also tested at the restore level.
8. Replace real timeouts with gates or construction-time values in the MCP connectors', processes', planner's, telemetry's and deploy smoke tests.
9. Replace windows and fixed waits with gates in the git tree's, identity homes', podman gateway's, runner client's, egress proxy's and Kiro runner's tests.
10. Cache the protocol schema's validator, and generate registry names directly.

Phase 2, overlapping cases: merge cases pinning the same branch at the same layer in the proof, appeal, spec and scenario test files, drop application-level copies of a domain table where one wired case is enough, and make per-test set-up cheaper where nothing changes it. Planned once phase 1 has landed.

Phase 3, keeping it from creeping back: one short rule in the project's `orbit` skill's Tests section (table cases at the Domain layer with one wired case above, no real sleeps, one real process per boundary); its last task sets this record's `status: done`.

## Out of scope

- The container tests against real Podman, the web and browser tests, and the mutation set.
- Changing the number of workers, the coverage gate, or which tests a check runs.

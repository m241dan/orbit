---
type: plan
title: Affected Python tests requirements
status: done
date: 2026-12-25
---

# Affected Python tests requirements

The requirements and plan for phases 3 and 4 of the design "Faster checks for unrelated changes" (`.orbit/uploads/2026-12-25-faster-checks-for-unrelated-changes-2.md`, checked against `97efe016`). Its phases 1 and 2 are built (phase 2 is [plan 00100](00100-feature-tell-each-step-what-changed.md)). This record stands without the upload.

## Goal

Every task pays for the whole Python suite (93 s with coverage) in each of its coder's `run_check`s of the unit tests, however small the change. A coder's `run_check` of that step now runs only the test modules the change can affect, and fails unless each changed source module is 100% covered by them; verification still runs the full suite at 100% for every change a Python test reads, so nothing lands below 100% and a narrowed run never counts as a full one. `PROTOCOL_VERSION` stays 7. Measured on the last 50 commits by the import graph alone: changes to tests only would run 0 to 12% of test time, source changes 4 to 96%, median 81%.

## Definition of done

- In a coder's `run_check`, the unit test step runs only the tests the change can affect, and fails unless every changed source module is 100% covered by them. Without a known base, or for a change it can't reason about, it runs the full suite.
- Every task's verification still runs the full Python suite with `--cov-fail-under=100` whenever the change touches anything a Python test reads. Nothing lands below 100%.
- Each affected run's output says which tests it picked and why, or why it ran everything.
- Built before this plan, and still true: a `run_check` of a step verification won't pick returns "not needed" at once; a `narrows = true` step gets `ORBIT_CHANGED_SINCE` only in a coder's named `run_check`, and such a pass is never reused; a change to only the web app, its docs or the log skips the unit tests in verification.
- Every acceptance check and test named below passes, and the full suite passes at 100% coverage.
- Verify in a live session: a coder's `run_check` of the unit tests prints `Affected tests only (N of M modules); verification runs the full suite.` and its time is compared against 93 s; a coder that ends with a `run_check` with no step gets 🔁 on every step, while one that runs every check by name gets 🔁 only on the steps before the unit tests, with the note saying they were narrowed; a coder told a web step is "not needed" neither loops on it nor gives up.

## Declared reads

1. A module under `tests/` that reads a repository file outside `src/` and `tests/` declares it in a module-level `READS`, a list of string literals, each a glob relative to the repository root, matched with `PurePosixPath(path).full_match(glob)`; over finding reads by scanning the code, which can't see paths built at run time. (Design, Decision 5.)
2. A contract test in `tests/test_contracts.py` fails any module under `tests/` that builds a path above `tests/` through `Path(__file__)` (`.parent.parent` or `.parents[1]` and beyond, with or without `.resolve()`) without a `READS`; over trusting authors to remember it.
3. Each `READS` glob's first path segment is literal (no `*`, `?` or `[`), and each glob matches at least one file `git ls-files` lists; over allowing `**`, which would name every path and so switch off the full-run trigger for unknown paths (decision 7), and over letting a stale or mistyped glob stand. (Decided for you.)
4. A contract test fails any module under `src/` that calls `importlib.import_module` or `__import__`, so the import graph misses no edge; over relying on it staying true by chance. (Design, Decision 7.)

## Picking tests

5. The selector is `tools/affected_tests.py`, a dev script outside the `orbit` package, run as `uv run python tools/affected_tests.py`. It is held to what `orbit` is: ruff, strict mypy, Lizard, the no-comments contract and 100% branch coverage, with `tools/__init__.py` so tests import it as `tools.affected_tests`; over leaving a script that decides what verification-adjacent runs skip untyped and untested. (Decided for you.)
6. It picks by module: a test module (`tests/test_*.py`) is picked when it changed or was added, or when a changed module (under `src/` or `tests/`, deleted ones included) is among the modules it imports directly or not, by the import graph grimp builds for `orbit` and `tests`; over picking by package, which saves almost nothing as 584 of 595 test modules reach `orbit`. (Design, Decision 2.)
7. Changed paths are `git diff --name-only $ORBIT_CHANGED_SINCE` plus `git ls-files --others --exclude-standard`. A deleted module counts as changed: any module whose source still imports it counts as importing it, so its importers are picked.
8. A test module is also picked when a glob in its `READS`, or in the `READS` of a `tests/` helper it imports directly or not, matches a changed path.
9. `tests/test_driving_skill.py` is picked when a module that `skills/driving-orbit/scripts/drive.py` imports, directly or not, changed: `tests/driving_script.py` loads the script with `runpy`, so the script's `orbit` imports are read with `ast` and followed through the graph.
10. A test module whose own source uses `sys.executable` is a spawner, and is picked whenever any `.py` under `src/` changed; over following the child's imports, which the static graph can't see. A helper that uses it doesn't make its importers spawners: `tests/agent_fakes.py` alone is imported by about 259 test modules, mostly for small scripts that don't import `orbit`, so counting them would run most of the suite for any change under `src/`. (Design, Decision 6.)
11. That rule also fires when a `.py` under `tests/` that isn't a `tests/test_*.py` module changed, such as `tests/fake_claude.py`, `tests/fake_acp.py` or `tests/fake_podman.py`, which tests run as scripts by path rather than import, so a spawner picks up any script its child may run, with the same reason, `starts a Python subprocess`; over picking nothing for such a change, which under-runs (decision 12). For such a change alone, a helper under `tests/` whose source uses `sys.executable` and names the changed script's file name as a string literal (such as `tests/podman_calls.py`, whose `fake_podman_command` starts `"fake_podman.py"`) is a starter of it, and the test modules that import a starter, directly or not, are picked too, with `starts tests/fake_podman.py through tests/podman_calls.py`. A change under `src/` never goes through starters. A change to a `tests/test_*.py` module alone, or to a file that isn't Python, picks no spawner.
12. Everything runs, with the reason printed, when: `ORBIT_CHANGED_SINCE` is unset or empty; `tests/conftest.py` changed, or a module under `tests/` it imports or names in `pytest_plugins`, directly or not (such as `tests/tmp_paths.py`); `pyproject.toml` or `uv.lock` changed; a file under `src/` that isn't `.py` changed; a file under `tests/` that isn't `.py` changed (decided for you: tests read their own data files without declaring them); any path outside `src/`, `tests/`, `docs/` and `web/` changed that no `READS` names (such as `tools/affected_tests.py` itself); git can't list the changes; or the graph can't be built (such as a syntax error); over failing the step in those cases, since over-running is safe and under-running isn't. (Design, Decision 8.)
13. A changed path under `docs/` or `web/` that no `READS` names picks nothing: the docs-links, contract and parameter-limit tests that read those run in Quick checks for every change.

## Running and output

14. With tests picked, it runs `python -m pytest <picked files> --cov --cov-report= --cov-fail-under=0`, then, when any `.py` under `src/` changed and still exists, `python -m coverage report --include=<those files> --fail-under=100`, so coverage is judged on the changed source files alone; over `--cov=<module>` for each, as `--cov=orbit.agent` for a changed `__init__.py` would measure its whole package. It exits with pytest's code when pytest fails, else coverage's. (Decided for you.)
15. A full run is exactly today's `python -m pytest --cov --cov-fail-under=100`, so verification, which never passes `ORBIT_CHANGED_SINCE`, is unchanged.
16. A narrowed run's output starts with `Affected tests only (N of M modules); verification runs the full suite.`, N the picked test modules and M every `tests/test_*.py`; then `Changed modules: ` and the changed modules; then a line per picked test module, its path and why it was picked (`changed`, `imports orbit.x.y`, `reads docs/x.md`, `starts a Python subprocess`, `runs drive.py, which imports orbit.x.y`).
17. A full run's output starts with `Full suite: <reason>.`, such as `Full suite: ORBIT_CHANGED_SINCE isn't set.` or `Full suite: tests/tmp_paths.py changed, which tests/conftest.py uses.`
18. With nothing picked it prints `No tests affected: none of the changed files is one a Python test reads.` and exits 0.

## The step and the instructions

19. In `.orbit/config.toml`, the step keeps its name, "Unit tests with 100% coverage", and its `paths`; its command becomes `["uv", "run", "python", "tools/affected_tests.py"]` and it sets `narrows = true`; the comment offering `narrows` goes. (Design, Phase 3.)
20. The coder's instructions, step 5 of `coder.md`, say without naming Orbit's own check that a check you name may run only what your changes affect, and its output says so, while `run_check` with no step and verification run every check in full. `overview-writer.md`'s matching step 5 says the same (decided for you: it shares the text and its agents get narrowed runs too).

## CI

21. `.github/workflows/ci.yml` keeps running the full suite, and caches `.mypy_cache` between runs with `actions/cache`, keyed on the runner's OS and the hash of `.python-version` and `uv.lock`, with a restore key on the OS alone; over no cache, which pays 33 s of cold mypy on every push. (Design, Phase 4.)

## How it will be built

1. Write this record.
2. **Declare test reads and forbid dynamic imports**: `READS` in each module under `tests/` that reads above it, and the two contract tests in `tests/test_contracts.py`.
3. **Add the affected-test picking rules**: `tools/__init__.py` and `tools/affected_tests.py` with the pure `Changes`, `TestTree`, `pick_tests`, the selections `RunAll`, `RunNone` and `RunPicked` (of `PickedTest`), and `word_selection`; `tools` joins mypy's files, Lizard's paths, coverage's source and the no-comments contract.
4. **Run the affected tests from tools/affected_tests.py**: `main`, listing the changes with git, building `TestTree` from grimp and `ast`, and running pytest and coverage; grimp becomes a dev dependency; `docs/development/setup.md` describes it.
5. **Narrow the unit test step**: the step's command and `narrows = true`, `tests/test_config_file.py`, `docs/verification/steps.md`, `coder.md` and `overview-writer.md`.
6. **Cache mypy in CI**: the cache in `.github/workflows/ci.yml`, `docs/development/setup.md`, and this record's status set to done.

## Out of scope

- Narrowing the unit tests in verification, or a periodic full run in its place.
- Running whole steps in parallel, beyond the quick checks.
- Speeding up individual slow tests.
- Affected-only selection for the web suite.
- Changing the 100% coverage rule.
- Declaring what a test's Python subprocess imports, to narrow decision 10.

# Suggested checks

Suggestions for the project's verification: the planner proposes these, and the project's
.orbit/config.toml decides what runs.

| Check | Catches | Tool | Command | Where it fits |
|---|---|---|---|---|
| Warnings | Code the compiler warns about | `-Wall -Wextra -Wpedantic -Werror` on every build | `cmake --workflow --preset asan`, the build itself | task checks |
| clang-tidy | Bug patterns, misused APIs, the naming `.clang-tidy` sets | clang-tidy, the checked-in `.clang-tidy`, warnings as errors | `run-clang-tidy -p build/asan -quiet` | task checks |
| Formatting | Code out of the checked-in `.clang-format` | clang-format | `clang-format --dry-run --Werror` over the sources | task checks |
| Function limits | Functions past complexity 6, 100 lines or 5 parameters | lizard | `lizard src apps tests -w -C 6 -L 100 -a 5` | task checks |
| Layers | Includes a directory's code type may not use, header-only libraries such as ASIO included | One CMake target per code type, and the include checker, which a task the planner plans copies from `cpp`'s `scripts/check_includes.py` (read with `read_skill`) to `tools/check_includes.py`, with `include-rules.toml` beside it (see `build.md`) | `python3 tools/check_includes.py` | task checks |
| AddressSanitizer and UBSan | Memory errors and undefined behaviour in the tests | the `asan` preset | `cmake --workflow --preset asan` | task checks |
| ThreadSanitizer | Data races in the concurrency tests | the `tsan` preset, its own build | `cmake --workflow --preset tsan` | set `tsan`, every 10 commits, holds merges |
| Coverage | Lines and branches no test runs | gcovr over the `coverage` build | `gcovr --exclude-throw-branches --fail-under-line 100 --fail-under-branch 100`, after `cmake --workflow --preset coverage` | task checks |
| Mutation testing | Behaviour no test checks, over Domain and Application code | Mull, over each test binary | a round script the project keeps, such as `python3 tools/mutation_round.py`, as below | background set `mutation`, off until switched on, reports to `tests-reviewer` |
| Fuzzing | Crashes and sanitizer reports in code that parses untrusted input | libFuzzer targets in the `fuzz` preset | a round script the project keeps, such as `python3 tools/fuzz_round.py`, as below | background set `fuzz`, off until switched on, reports to `bugs-reviewer` |
| Sanitizers | Data races and other ThreadSanitizer reports that show only on some runs | the tests, repeated in the `tsan` build | a round script the project keeps, such as `python3 tools/sanitizers_round.py`, as below | background set `sanitizers`, off until switched on, reports to `bugs-reviewer` |
| Property-based tests | Rules that fail for inputs no example covers | RapidCheck, inside Catch2 | run by ctest, with the tests | task checks, inside the tests |
| Benchmarks | Slowdowns past 10% against the machine's saved baseline | Google Benchmark in the `release` build, compared by its `compare.py` | `compare.py` against `bench-baseline.json`, wrapped as below so a slowdown fails it | set `bench`, every 10 commits, reports to `scaling-reviewer` |

- Run clang-format before the first check run.
- Every build and parallel run sets its parallelism to fit the machine the task describes,
  leaving headroom for the sanitizer builds, which take several times the memory of a plain
  one: `cmake --build` and `run-clang-tidy` take `-j N`, and `cmake --workflow`, which takes no
  `-j`, runs as `env CMAKE_BUILD_PARALLEL_LEVEL=N cmake --workflow --preset asan`.
- Coverage leaves out the branches a `throw` adds. Any other line that can't be covered carries
  `GCOVR_EXCL_LINE`, where a reviewer sees it.
- A sanitizer report fails the check, like a failing assertion.
- A crash a fuzzer finds becomes a regression test with that input, and the seed corpus lives in
  the repository.

## Background sets

Mutation testing, fuzzing and sanitizer runs never finish: they run as background sets, round
after round while the project is in use. The `tsan` set that holds merges stays as it is, and
AddressSanitizer and UBSan stay a task check. Each background set gets its own
`[verification.sets.<name>]` table with `background = false`, so it is configured but off until
the person switches it on:

```toml
[verification.sets.sanitizers]
background = false
```

A background command follows Orbit's contract:

- It runs in a checkout, with its set's kept folder at `/work/.orbit-kept`, which outlasts the
  round, and saves its progress there.
- `ORBIT_BACKGROUND_SECONDS` is its round's length, in seconds; it stops by itself within it.
- It writes each problem it finds to `/work/.orbit-kept/findings/<key>.md`, under a temporary
  name starting with `.` first and then renamed. The file's first line is its title. The key is
  lowercase letters, digits and dashes, at most 64, and the same for the same problem in every
  round. It deletes a problem's file once the problem is gone.
- It exits 0 when it has finished for this commit, 75 when there's more to do, and anything else
  when it is broken.

Mull, libFuzzer and ctest know nothing of this contract, so the project keeps a round script for
each set, in `tools/`, that the set's command runs. Each sets its parallelism explicitly for the
machine, as the other steps do, building with `CMAKE_BUILD_PARALLEL_LEVEL=N` in its environment
and running the tests with `ctest -j N`, and runs its tools as argument lists, with no shell.

The mutation round, `tools/mutation_round.py`:

- runs `mull-runner` over each test binary, the most recently changed code first, and stops
  starting runs when the round's time is nearly up;
- keeps Mull's results in the kept folder, so a round goes on where the last one stopped;
- writes one finding per surviving mutant, keyed by the function and the mutation, never by
  Mull's number or line for the mutant, which shift as the code changes;
- deletes the finding of a mutant that no longer survives or no longer exists;
- exits 0 when every mutant of this commit has been run, and 75 otherwise.

The fuzz round, `tools/fuzz_round.py`:

- first runs each libFuzzer target over its saved crash files, and deletes the finding of a
  crash that no longer reproduces;
- then runs each target with its corpus and crash files in the kept folder, and
  `-max_total_time` from `ORBIT_BACKGROUND_SECONDS`, shared among the targets;
- keeps each target's corpus minimised, because libFuzzer adds every input that reaches new
  coverage and replays the whole corpus at each start, inside the target's share: when the
  corpus passes a size the round script states, or every 10th round, counted in the kept folder,
  it merges it with `-merge=1` into a fresh directory inside the kept folder, then swaps that in
  and deletes the old one, so only inputs that add coverage stay and the corpus stays bounded;
- leaves the old corpus in place when a merge fails or is cut short, and takes the merge's time
  out of the target's share;
- writes one finding per distinct crash, keyed by the target and the crashing frames, with the
  sanitizer's report and the crashing input;
- always exits 75, as fuzzing is never done.

The sanitizers round, `tools/sanitizers_round.py`:

- builds the `tsan` preset, then repeats the tests in it until the round's time is up, because a
  data race shows only on some runs;
- writes one finding per distinct report, keyed by the kind of error and the functions involved,
  with the report;
- keeps in the kept folder, for each finding, the last commit it was seen on, and deletes a
  finding's file only after a full round on a newer commit without that report, because a race
  doesn't show every time;
- always exits 75, as another run may show another race.

## Reporting sets

Each background set reaches its lens through a report, a `set_finished` trigger that queues the
lens's task with the new findings. A set that isn't background reports the same way when it
fails, carrying the failing step's output, so its command exits non-zero when it finds something,
and prints what it found.

- Google Benchmark's `compare.py` prints the comparison but exits 0 whatever it finds. The
  benchmark command runs it on the `release` build's benchmark binary against the saved
  `bench-baseline.json`, dumps the comparison as JSON, and exits 1, naming each benchmark, when
  one's time rose by more than 10%:

  ```sh
  sh -c 'python3 tools/compare.py -d build/release/bench-diff.json benchmarks bench-baseline.json build/release/benchmarks && python3 - build/release/bench-diff.json <<"EOF"
  import json, sys
  diff = json.load(open(sys.argv[1]))
  slow = [b["name"] for b in diff if any(m["time"] > 0.10 for m in b["measurements"])]
  for name in slow:
      print(f"{name}: more than 10% slower than the baseline")
  sys.exit(1 if slow else 0)
  EOF'
  ```

A report's prompt is inline, using `{set}`, `{status}`, `{commit}` and `{output}`; for a
background set, `{output}` holds its new findings. For mutation testing, to `tests-reviewer`:

```text
The {set} set found new surviving mutants at {commit}.

{output}

Report each surviving mutant as a finding: its file and line, the mutation, and the test that
should have caught it, or the test to write. Leave out a mutant that can't change behaviour.
```

For fuzzing and sanitizers, to `bugs-reviewer`:

```text
The {set} set found new crashes or sanitizer reports at {commit}.

{output}

Report each crash or report as a finding of normal severity: what failed and where, from its
frames, and the fix to the code. For a crash a fuzzer found, also name the input to add to the
target's corpus, or the regression test to write with it.
```

For benchmarks, to `scaling-reviewer`:

```text
The {set} set failed at {commit}: these benchmarks slowed past the threshold.

{output}

Report each slowdown as a finding: the benchmark, how much slower it got, and the change that
slowed it among the commits since the baseline was saved.
```

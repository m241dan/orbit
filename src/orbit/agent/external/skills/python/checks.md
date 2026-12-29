# Suggested checks

Suggestions for the project's verification: the planner proposes these, and the project's
.orbit/config.toml decides what runs.

| Check | Catches | Tool | Command | Where it fits |
|---|---|---|---|---|
| Lint | Likely bugs, unused imports and names, imports out of order | ruff | `uv run ruff check` | task checks |
| Format | Code out of the project's format, long lines | ruff | `uv run ruff format --check` | task checks |
| Types | Type errors, optionals used unnarrowed, untyped code, in `src` and `tests` | mypy, strict | `uv run mypy` | task checks |
| Import contracts | Imports between code types that the contracts forbid | import-linter | `uv run lint-imports` | task checks |
| Function limits | Functions past complexity 6 or 100 lines, and past 5 parameters | lizard, and a test that counts parameters | `uv run lizard src tests -w -C 6 -L 100` | task checks, with the test that counts parameters |
| Tests with 100% branch coverage | Broken behaviour, and lines and branches no test runs | pytest with pytest-cov | `uv run pytest --cov --cov-branch --cov-fail-under=100` | task checks |
| Mutation testing | Behaviour no test checks: a small change to the code that no test fails | mutmut 3.10 or later, whose results are kept between runs | a round script the project keeps, such as `uv run python tools/mutation_round.py`, as below | background set `mutation`, off until switched on, reports to `tests-reviewer` |
| Property-based tests | Rules that fail for inputs no example covers | Hypothesis | run by pytest, with the tests | task checks, inside the tests |
| Fuzzing | Inputs no test thought of that break the code | Hypothesis's `hypothesis fuzz` (Hypothesis 6.171 or later, with its `fuzz` extra), over the property-based tests the project already has | a round script the project keeps, such as `uv run python tools/fuzz_round.py`, as below | background set `fuzz`, off until switched on, reports to `bugs-reviewer` |
| Benchmarks | Hot paths slower than the machine's saved baseline by more than 10% | pytest-benchmark, over `benchmarks/` | `uv run pytest benchmarks --benchmark-compare --benchmark-compare-fail=mean:10%` | set `bench`, every 10 commits, reports to `scaling-reviewer` |

## Background sets

Mutation testing and fuzzing never finish: they run as background sets, round after round while
the project is in use. Python has no sanitizers to run. Each set gets its own
`[verification.sets.<name>]` table with `background = false`, so it is configured but off until
the person switches it on:

```toml
[verification.sets.mutation]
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

mutmut and `hypothesis fuzz` know nothing of this contract, so the project keeps a round script
for each, in `tools/`, that the set's command runs.

The mutation round, `tools/mutation_round.py`:

- sets mutmut's `mutants_dir` inside the kept folder, so the mutants and their results outlast
  the round, with one worker and no string mutations;
- mutates the most recently changed Domain code first, and stops starting mutants when the
  round's time is nearly up;
- reports a surviving mutant only after it has survived three runs, and at most one per line;
- keys each finding by the function's full name and the change, never by mutmut's number for the
  mutant, which shifts as the code changes, and writes the mutant's diff in it;
- deletes the finding of a mutant that no longer survives or no longer exists;
- exits 0 when every mutant of this commit has been run, and 75 otherwise.

The fuzz round, `tools/fuzz_round.py`:

- keeps Hypothesis's saved inputs inside the kept folder, so what it found outlasts the round;
- keeps them bounded, because Hypothesis keeps the smallest input for each behaviour but saves
  its progress for every commit and never drops what it saved for tests that are gone: when they
  pass a size the round script states, after the last normal run, it copies every saved key of
  each current test, its failing inputs and its fuzz corpus alike, into a fresh database inside
  the kept folder, then swaps that in and deletes the old one, dropping only the keys of tests
  that are gone and the progress saved for older versions of the tests, so later rounds carry
  on fuzzing from the corpus the current tests already reach;
- first runs the property-based tests normally, which retries the saved failing inputs, and
  writes or deletes findings from that;
- then runs `hypothesis fuzz` over them, with one process and no dashboard, until the round's
  time is up, and stops it itself;
- then runs the tests normally again, writing or deleting findings from that run;
- writes each finding with the test, the error and the failing input as an `@example(...)` line
  for the test;
- always exits 75, as fuzzing is never done.

Each background set reaches its lens through a report, a `set_finished` trigger that queues the
lens's task with the new findings. A set that isn't background reports the same way when it fails,
carrying the failing step's output, so its command exits non-zero when it finds something, and
prints what it found: `--benchmark-compare-fail=mean:10%` exits 1, naming each benchmark, when
one's mean is more than 10% slower than the saved baseline. Save the baseline with
`--benchmark-autosave` on the machine that runs the set.

A report's prompt is inline, using `{set}`, `{status}`, `{commit}` and `{output}`; for a
background set, `{output}` holds its new findings. For mutation testing, to `tests-reviewer`:

```text
The {set} set found new surviving mutants at {commit}.

{output}

Report each surviving mutant as a finding: its file and line, the mutation, and the test that
should have caught it, or the test to write. Leave out a mutant that can't change behaviour.
```

For fuzzing, to `bugs-reviewer`:

```text
The {set} set found new failing inputs at {commit}.

{output}

Report each failing input as a finding of normal severity: the test it breaks, the fix to the
code, and the `@example(...)` line to add to the test so it keeps that input.
```

For benchmarks, to `scaling-reviewer`:

```text
The {set} set failed at {commit}: these benchmarks slowed past the threshold.

{output}

Report each slowdown as a finding: the benchmark, how much slower it got, and the change that
slowed it among the commits since the baseline was saved.
```

---
type: concept
title: Orbit's mutation and fuzz rounds
description: Orbit's round scripts, background commands ready for a mutation and a fuzz set — tools/mutation_round.py mutation-tests the Domain code with mutmut and writes each surviving mutant as a finding; tools/fuzz_round.py fuzzes the property-based tests with hypothesis fuzz and writes each failing input as a finding with its @example line.
covers:
  - tools/background_round.py
  - tools/mutation_round.py
  - tools/fuzz_round.py
  - tools/fuzz_profile.py
  - tests/mutation_fakes.py
  - tests/fuzz_fakes.py
  - tests/test_mutation_round*.py
  - tests/test_fuzz_round*.py
  - tests/conftest.py
---

# Orbit's mutation and fuzz rounds

Orbit keeps two round scripts, background commands following
[the tool contract](../verification/background-sets.md#the-tool-contract):
`uv run python tools/mutation_round.py [kept folder]`, ready for a `mutation` background set, and
`uv run python tools/fuzz_round.py [kept folder]`, ready for a `fuzz` set. Orbit's own
`.orbit/config.toml` has neither set yet, for the owner to add. Each one's kept folder defaults to
the container's `/work/.orbit-kept` (`KEPT_TARGET`). What both share lives in `tools/background_round.py`:
the entry steps (`run_entry`: reading the round's length, printing `BAD_BUDGET` and exiting 1 when
it isn't whole seconds, finding the kept folder, then printing the round's outcome and exiting with
its code, so each script's `main` names only its own outcome's wording and exit code), finding a
tool installed beside the running Python (`find_sibling_command`), running a command in a process
group of its own and stopping it, the findings folder in the kept folder (`find_findings`), and
keying a finding and writing it under a `.` temporary name before renaming it. It also holds
the plumbing the round scripts share with `tools/affected_tests.py` and `tools/spec_checks.py`:
`run_in`, which runs a command in a root and gives its exit code, and `read_git`, which gives what
a git command prints or raises `GitFailed`, `git <command> failed: <first line>`, carrying git's
first line of refusal as `first_line`.

## The mutation round

### What it mutates

It mutates Orbit's Domain code, the `Domain` row of the layers skill: `orbit.agent.domain`,
`orbit.protocol`, the headless rules modules, `orbit.tracing.redaction`, `orbit.web.rules` and
`orbit.web.closes` (`list_domain_modules`: the `source_modules` of the "Domain modules" import
contract, the one list of Domain modules, which `run_round` reads from the `pyproject.toml` of
the checkout it mutates, so a new Domain module is added to that contract alone; `is_domain_path` and
`list_domain_paths` take the modules as a parameter, and importing the tool reads no file). It takes one file at a time, the most recently changed first, by git's last
commit touching it, and skips a file with no function or no test reaching it. For each file it runs
only the test modules that import it, directly or through others, from
`tools/affected_tests.py`'s import graph (`read_tree`, `build_dependencies`, `turn_edges`,
`walk_edges`), and copies in the top folders those tests' `READS` name and the top folders of the
checkout that they, their helpers and `tests/conftest.py` import from, such as `tools/`. Those
come from the same tree: as `read_tree` parses each file it keeps the top names of all its imports
(`TestTree.import_roots`), beside the `orbit` and `tests` imports the graph follows, and
`list_imported_roots` keeps those that name a folder of the checkout, the round's only look at the
disk for them.

### When a file is redone

Each file is done at a fingerprint of what its result depends on (`fingerprint_file`, and
`fingerprint_files` for all of a round's files at once): the git blob ids, from one
`git ls-tree` of the whole commit the round started at (`read_blobs`, keyed by path), of the
paths `list_fingerprinted_paths` names, a pure rule of the import graph and the blob map:

- the file itself, its picked tests, and every module they reach in the import graph, test
  helpers and the sources they import alike;
- `tests/conftest.py` and the test helper modules it imports, directly or through other test
  helpers, but not the `src` modules reached only through them, which reach about every Domain
  module and would redo nearly every file on any Domain change;
- every file a `READS` glob of those modules matches, under `web/`, `tests/` or anywhere else;
- `pyproject.toml` and `uv.lock`, which hold pytest's settings and mutmut's and the plugins'
  versions.

`mutation/progress.json` records each done file with its fingerprint, and a round skips a file
whose fingerprint is unchanged (`start_progress`), so a commit that changes none of those paths,
such as a docs change no test reads, runs no mutmut for the files already done, and the round
carries on from the file it stopped on. A commit that changes the file, one of its tests or a
module they import, a file they read, conftest or a helper it imports, or a project file, or adds
or removes a test reaching it, gives the file a new fingerprint, and the file is mutated again. A
`src` module conftest imports changes a file's fingerprint only when the file's own tests reach
it too.

### How it runs mutmut

mutmut (3.10 or later, a dev dependency) reads its settings from the folder it runs in, so the
round makes that folder in the kept folder, `mutation/`: links to the checkout's `src`, `tests`,
`pyproject.toml`, `uv.lock` and the folders the tests read or import, and a `setup.cfg` naming the
file (`only_mutate`), its tests, those same folders (`also_copy`, so mutmut copies them beside
`src` and `tests` in `mutants/`, where pytest runs), `mutants_dir = mutants`, `-n 0` for pytest,
string mutations left out and git's change detection off. mutmut's mutants, results and progress
live in `mutation/mutants`, so nothing is copied in or out of the checkout, which the round leaves
untouched. Before each mutmut call the round deletes mutmut's copies of the sources there, keeping
its `.meta` results, so every call copies the checkout afresh. Every call runs with one worker
(`mutmut run --max-children 1`).

A first `mutmut run` tests the mutants mutmut hasn't yet. mutmut saves each result as it goes, so a
round killed partway loses at most the mutant it was on, and the next round carries on from there.

### Surviving mutants and findings

A mutant that survives (or that no test reaches) is shown with `mutmut show` and keyed by its
function's full name and its change (the diff's removed and added lines) as a short hash: lowercase
letters, digits and dashes, at most 64 (`make_key`, from the findings folder's own `MAX_FINDING_KEY_CHARACTERS`), the same however far the code moves, never
mutmut's mutant number. Each survivor's key and diff are kept in `mutation/progress.json` under
its file's fingerprint (`record_shown`), so a file whose round was cut short is carried on without
a second `mutmut show`; they're dropped once the file is done or its fingerprint changes. The
round counts each survivor's runs there too: its first `mutmut run` is one, and it runs the
survivors again by name until each has survived three runs, the last at its file's current
fingerprint, or is killed (`record_first_runs`, `record_reruns`). Each run records the fingerprint
it ran at, so the runs count across commits, and a survivor already reported runs once more only
when its file's fingerprint changes.

A mutant is reported once it has survived three runs, at most one per source line (the lowest
mutant number) and one per key (`pick_findings`). Each finding is
`/work/.orbit-kept/findings/<key>.md`, written as `.<key>.md.tmp` and then renamed. Its first line
is its title, such as `Untested: orbit.agent.domain.memory.find_passing <= became <`; then come
the file and line, the diff, the tests that ran and the function, cut to the 8 KB a finding may
hold. A finding whose mutant is killed, whose function or file is gone, or whose file no longer has
tests, has its file deleted.

### Time and exit codes

The round reads its length from `ORBIT_BACKGROUND_SECONDS`, in whole seconds, and starts a mutmut
call only with at least 20 seconds (`MIN_STEP`) left before a 10-second reserve (`RESERVE`); each
call's timeout ends at that reserve, and a call past it is interrupted, its whole process group,
and killed 10 seconds later if it hasn't stopped. It exits:

- 0 when every Domain file is done at its current fingerprint;
- 75 when there's more to do, its time having run out;
- 1 with a message when `ORBIT_BACKGROUND_SECONDS` isn't a whole number, git can't read the
  checkout, or mutmut fails, as when a file's tests fail unmutated, naming the file and the end of
  mutmut's output. mutmut stopping because no selected test reaches a mutant isn't a failure: the
  file is done with no findings.

### Its tests

`tests/test_mutation_round.py` holds the rules as tables, `tests/test_mutation_round_runs.py`
the rounds against `FakeMutmut` (`tests/mutation_fakes.py`) with a fake clock, and the process
handling, and `tests/test_mutation_round_sample.py` one real sequence of rounds on a tiny sample
project whose test imports a top-level package: the first round is killed at the start of its
third `mutmut run` (`StopAtRun`), the next carries on from the saved results and reports the
planted gap, and the last deletes the finding once a test closes it.

## The fuzz round

### What it fuzzes

It fuzzes the property-based tests: every `tests/test_*.py` file that imports `hypothesis`, and
in them only the tests Hypothesis marks (`-m hypothesis`). In Orbit those are the tests over the
untrusted text it reads: protocol messages, `.orbit/config.toml` and the findings folder, among
others. Each step runs pytest with one worker, without its cache, and with the plugin
`tools/fuzz_profile.py`, which loads a Hypothesis profile saving examples in the kept folder's
`fuzz/examples` and keys each test's saved inputs by its pytest node, as `hypothesis fuzz` does,
so a normal run replays what fuzzing found. `HYPOTHESIS_STORAGE_DIRECTORY` points Hypothesis's
other files at `fuzz/` too, so the round leaves the checkout untouched. The ordinary checks save
no examples: `tests/conftest.py` loads a profile with no example database and few examples, and
the plugin loads its own over it, with `FUZZ_EXAMPLES` (100) examples a test, so the round's
normal runs aren't held to the ordinary run's count.

### A round

1. It runs the property-based tests normally, which retries the saved failing inputs, and writes
   or deletes findings from that run.
2. It runs `hypothesis fuzz` (Hypothesis 6.171 or later, with its `fuzz` extra, a dev
   dependency) with one process and no dashboard. Fuzzing never ends by itself, unless every
   test has a failing input, so the round stops it when its time is nearly up: it terminates the
   whole process group and kills it 3 seconds later if it hasn't stopped (`TERMINATE`), leaving
   the saved inputs.
3. It runs the tests normally once more, writing or deleting findings from that run.

The last run keeps a fifth of the round's length, at most 5 minutes (`find_last_run_reserve`);
fuzzing stops in time for it to start, and the first run may use fuzzing's time if it needs it.
A round killed partway loses nothing fuzzing saved: the next round's first run fails on it at
once.

### Keeping the saved inputs bounded

Hypothesis keeps the smallest input for each behaviour, but saves its progress under a new key
whenever a test's source changes and never drops what it saved for tests that are gone, so
`fuzz/examples` would grow round after round. Every normal run, the plugin records the database
key of each property test it collects in `fuzz/current-keys.txt`: the test's digest, as
Hypothesis derives it from the test's source, signature and the node id the plugin adds, one hex
line each. Every case of a `@pytest.mark.parametrize`d property test has its own node id and so its
own key, though the cases share one function: the plugin takes each case's digest as soon as it
adds that case's node id (`set_database_keys`), before the next case replaces it. Items with no
Hypothesis handle, the plain tests beside the property tests, get no key. Every key Hypothesis or `hypothesis fuzz` saves a test's inputs under starts with that
digest: its failing inputs, their unshrunk `.secondary` copies, the `.pareto` front, and fuzzing's
`.hypofuzz.corpus`, failures and reports. The round deletes the file before each run, so it never
reads one an earlier run left.

After the last normal run, unless it broke, the round measures `fuzz/examples`. Past
`MAX_EXAMPLES_BYTES` (64 MiB; `main` takes another size), it reads every key the database lists
in its `.hypothesis-keys` index, keeps those starting with a recorded digest
(`choose_kept_keys`), copies their values into a fresh database, `fuzz/.examples.fresh`, then
renames `examples` to `.examples.stale`, the fresh one to `examples`, and deletes the stale one.
Only what was saved for tests that are gone and for older versions of the tests is dropped, so
later rounds carry on fuzzing from the corpus the current tests already reach. At or below the
size the database is left as it is. Each round first settles a swap a killed round left partway:
with no `examples` it renames `.examples.stale` back, and it deletes any `.examples.stale` or
`.examples.fresh` left over, so the database is always whole, old or new.

### Findings

Each run reads pytest's junit results, `fuzz/results.xml`. A failing test is a finding, keyed by
the test's full pytest name and its exception's type as a short hash (`make_key`), the same in
every round whatever the input. Its first line is its title, such as `Failing input:
tests/test_config_file.py::test_any_text_reads_as_the_projects_config_or_raises_a_config_error`;
then come the error, the failing input Hypothesis printed and an `@example(...)` line to paste
onto the test, so after the fix the ordinary checks try that input every time, and the end of the
traceback, cut to the 8 KB a finding may hold. After each run, every finding whose test no longer
fails, or is gone, has its file deleted.

### Exit codes

It always exits 75, as fuzzing is never done, and 1 with a message when its tools fail:
`ORBIT_BACKGROUND_SECONDS` isn't a whole number, no test file imports `hypothesis`, pytest exits
with anything but 0 or 1 or doesn't finish in the round's time, its results can't be read, or
`hypothesis fuzz` exits by itself without every test failing.

### Its tests

`tests/test_fuzz_round.py` holds the rules as tables: reading the results, keys, the database keys kept, the `@example`
line, the findings fixed and the exit code. `tests/test_fuzz_round_runs.py` runs rounds against
`FakeTools` (`tests/fuzz_fakes.py`), whose fuzzing never ends, with a fake clock, and holds the
process handling, the bounding of the saved inputs at a size each test passes in, and the
plugin. `tests/test_fuzz_round_bounds.py` bounds them at the default size, and runs the plugin
in-process to show every key Hypothesis saves a test's inputs under starts with a digest it
recorded, each case of a parametrized test with its own, and that a plain test beside a property
test gets no key. `tests/test_fuzz_round_sample.py` runs one real sequence of 15-second rounds on
a tiny sample project with a planted bug only some inputs hit: the first is killed before its last
run, after fuzzing found the bug; the next, killed when it starts fuzzing, has already written the
finding from the saved inputs; and once the bug is fixed, the last deletes the finding in its first
run.

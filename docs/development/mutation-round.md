---
type: concept
title: Orbit's mutation round
description: tools/mutation_round.py, the background command that mutation-tests Orbit's Domain code with mutmut, one file at a time, most recently changed first, and writes each surviving mutant as a finding.
covers:
  - tools/mutation_round.py
  - tests/mutation_fakes.py
  - tests/test_mutation_round*.py
---

# Orbit's mutation round

`uv run python tools/mutation_round.py [kept folder]` is a background command following
[the tool contract](../verification/background-sets.md#the-tool-contract), ready for a `mutation`
background set; Orbit's own `.orbit/config.toml` doesn't have that set yet, for the owner to add.
Its kept folder defaults to the container's `/work/.orbit-kept` (`KEPT_TARGET`).

## What it mutates

It mutates Orbit's Domain code, the `Domain` row of the layers skill: `orbit.agent.domain`,
`orbit.protocol`, the headless rules modules, `orbit.tracing.redaction`, `orbit.web.rules` and
`orbit.web.closes` (`DOMAIN_MODULES`; a test holds it to every module of the "Headless rules do no
I/O" import contract). It takes one file at a time, the most recently changed first, by git's last
commit touching it, and skips a file with no function or no test reaching it. For each file it runs
only the test modules that import it, directly or through others, from
`tools/affected_tests.py`'s import graph (`read_tree`, `build_dependencies`, `turn_edges`,
`walk_edges`), and copies in the top folders those tests' `READS` name.

## How it runs mutmut

mutmut (3.10 or later, a dev dependency) reads its settings from the folder it runs in, so the
round makes that folder in the kept folder, `mutation/`: links to the checkout's `src`, `tests`,
`pyproject.toml`, `uv.lock` and the folders the tests read, and a `setup.cfg` naming the file
(`only_mutate`), its tests, `mutants_dir = mutants`, `-n 0` for pytest, string mutations left out
and git's change detection off. mutmut's mutants, results and progress live in `mutation/mutants`,
so nothing is copied in or out of the checkout, which the round leaves untouched. Before each
mutmut call the round deletes mutmut's copies of the sources there, keeping its `.meta` results,
so every call copies the checkout afresh. Every call runs with one worker
(`mutmut run --max-children 1`).

A first `mutmut run` tests the mutants mutmut hasn't yet. mutmut saves each result as it goes, so a
round killed partway loses at most the mutant it was on, and the next round carries on from there.

## Surviving mutants and findings

A mutant that survives (or that no test reaches) is shown with `mutmut show` and keyed by its
function's full name and its change (the diff's removed and added lines) as a short hash: lowercase
letters, digits and dashes, at most 64 (`make_key`), the same however far the code moves, never
mutmut's mutant number. The round counts each survivor's runs in `mutation/progress.json`: its
first `mutmut run` is one, and it runs the survivors again by name until each has survived three
runs at this commit or is killed (`record_first_runs`, `record_reruns`). A survivor already
reported runs once more on each new commit.

A mutant is reported once it has survived three runs, at most one per source line (the lowest
mutant number) and one per key (`pick_findings`). Each finding is
`/work/.orbit-kept/findings/<key>.md`, written as `.<key>.md.tmp` and then renamed. Its first line
is its title, such as `Untested: orbit.agent.domain.memory.find_passing <= became <`; then come
the file and line, the diff, the tests that ran and the function, cut to the 8 KB a finding may
hold. A finding whose mutant is killed, whose function or file is gone, or whose file no longer has
tests, has its file deleted.

## Time and exit codes

The round reads its length from `ORBIT_BACKGROUND_SECONDS`, in whole seconds, and starts a mutmut
call only with at least 20 seconds (`MIN_STEP`) left before a 10-second reserve (`RESERVE`); each
call's timeout ends at that reserve, and a call past it is interrupted, its whole process group,
and killed 10 seconds later if it hasn't stopped. It exits:

- 0 when every Domain file is done for this commit;
- 75 when there's more to do, its time having run out;
- 1 with a message when `ORBIT_BACKGROUND_SECONDS` isn't a whole number, git can't read the
  checkout, or mutmut fails, as when a file's tests fail unmutated, naming the file and the end of
  mutmut's output. mutmut stopping because no selected test reaches a mutant isn't a failure: the
  file is done with no findings.

## Tests

`tests/test_mutation_round.py` holds the rules as tables, `tests/test_mutation_round_runs.py`
the rounds against `FakeMutmut` (`tests/mutation_fakes.py`) with a fake clock, and the process
handling, and `tests/test_mutation_round_sample.py` two real rounds on a tiny sample project: one
finds its planted gap and deletes the finding once a test closes it; the other is killed at the
start of its third `mutmut run` (`StopAtRun`) and carries on from the saved results.

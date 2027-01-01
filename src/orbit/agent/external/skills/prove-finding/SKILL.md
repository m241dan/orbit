---
name: prove-finding
description: Proving one review finding — a lint rule from a linter the project already has when one can catch the bug, else a test that fails on an assertion at the reviewed commit, the files of each in the spec folder, a command orbit runs at that commit, the folder command orbit asks for when nothing runs the subfolder yet, a test's hidden variant, and what orbit checks before it confirms the proof with attach_proof, or a repair of an appealed test with repair_proof. Use when reproducing a finding or repairing an appealed test as a prover.
---

# Proving a finding

A proof shows one finding's bug at the reviewed commit, with a lint rule or a failing test that
orbit runs itself before it counts. One finding gets one rule or one test.

## A rule first

Ask first whether a linter the project already has can catch the bug: one it runs in its checks
or configures in its files, such as Ruff or ESLint.

- Switch on a rule the linter ships when one catches the bug, or write one when the linter
  allows rules of the project's own.
- Keep the rule's settings in the spec folder's `lint/` folder, such as `<spec>/lint/ruff.toml`,
  never in the project's own linter settings.
- Make its command ignore suppression comments, so a `noqa` or an `eslint-disable` can't hide the
  bug: Ruff's needs `--ignore-noqa` and ESLint's `--no-inline-config`, and orbit refuses either
  without it. A linter that can't ignore them gets a test instead.
- Run over the project, the command skips the spec folder's examples, yet still checks a path
  given to it: orbit runs it over the project, then with the flag example's path appended, then
  with the accept example's.
- Add two examples beside the settings: `flag.<ext>`, code the rule must flag, and
  `accept.<ext>`, the same code written correctly, which it must pass.
- Name the project file the rule must flag as `place`: a file tracked at the reviewed commit,
  not one of your examples, by its whole path from the root, as the rule's output prints it.

If the rule would flag more than ten other places, or flags correct code it can't be narrowed
away from, write a test instead, and say why in the note.

Use only linters the project already has. When a linter it lacks would catch the bug, suggest it
in the note, and never add one.

## Otherwise a test

A bug in behaviour gets a test, in the project's test framework, in the spec folder's
`bug-regression/` folder.

1. Write the test so it passes on the buggy behaviour first: it asserts what the code does now,
   which shows you reach the code the finding names.
2. Then invert its assertion, so it asserts what the code should do and fails for the right
   reason: on that assertion, not on an import, a fixture or a typo.
3. Run the project's quick checks, such as its formatter, linter and type checker, on the test
   before attaching it.

## Attaching

Call `attach_proof` with the finding's id, the kind, `test` or `rule`, the new files by their
paths from the repository's root, the command as a list of its arguments, run from the root, the
`place` for a rule, and a note for the merge pass. Orbit reads the files from your copy and runs
the command in a fresh checkout of the reviewed commit holding only those files, after the
project's setup, never in your copy: a change you made to a file the commit already has isn't
there.

### The folder command

The spec folder's `orbit.toml` holds, for each subfolder, the command that runs every proof in
it, which the project's CI runs. Leave `folder_command` out unless Orbit asks for it: it does when
neither that file at the base nor another proof of the session gives a command for your proof's
subfolder, and it refuses one when either does. Then give the command that runs the whole
subfolder, not only your files, such as `uv run pytest spec/bug-regression`, or for a rule the
linter run with the subfolder's settings and its suppression flag. Orbit runs it once, after your
proof's own runs in the same checkout, and it must fail as your proof does: for a test as one of
its runs must, for a rule failing and naming the `place`. It lands in `orbit.toml` with the fix.

### A hidden variant

A test may carry a hidden variant, given as `hidden`: the files of another test of the same case,
which orbit keeps from every agent and runs wherever it runs your proof, so a fix that handles
only your test's exact input fails. Add one when a fix could pass your test by special-casing
it:

- a boundary of the same case, such as the empty input beside a one-line one, or the last
  element beside the first;
- a paraphrase, the same case reached another way, such as another caller or another spelling
  of the same input.

Put its files in `bug-regression/` too, with names no other file has, and make sure your
`command` runs them in place of your proof's files: a command naming the folder, such as
`uv run pytest spec/bug-regression`, rather than your test's file. Orbit runs the variant three
times in a fresh checkout of the reviewed commit holding only its files, with no network, and it
must fail as your proof must. Leave it out for a rule, and for a case that needs a network.

Orbit refuses a proof, saying why, and you may fix it and attach it again, when:

- a file isn't new, isn't in your copy, isn't in the kind's folder, or has the name of another
  proof's file, or the files are more than 20 or 256 KB in all;
- `folder_command` is missing while nothing runs your subfolder, given while something does, or
  doesn't fail as your proof does;
- a rule has `hidden`, or a hidden variant's file isn't new, isn't in your copy, isn't in
  `bug-regression/` or is one of your proof's own, counted in the same 20 files and 256 KB, or the
  variant doesn't fail on an assertion on all three of its runs;
- a test passes on any of its three runs, is killed, fails before any test body ran (an import,
  collection or syntax error, or no tests found), or exits with a status other than its runner's
  for failing tests, such as 1 for pytest, vitest, jest, npm and go, or 101 for cargo;
- a rule's `place` isn't a file tracked at the reviewed commit, or is one of its own files;
- a rule's run over the project passes or doesn't name the `place` as a whole path, as it is,
  after `./` or after the checkout's absolute path and `/`, its flag example passes, or its
  accept example fails.

A refusal for a test that failed before any test body ran names the files that failed to collect,
when its output says which. When something outside the files you may change blocks a repair or a
proof, such as another test in the spec folder that fails to collect or a change the coder's work
doesn't have yet, call `give_up` straight away, naming the file or change that blocks it. Nothing
you do lets it land, so don't wait or sleep for it to change.

Your task is done once orbit confirms a proof. If you can't reproduce the finding, call
`cannot_prove` with its id and the reason.

## Repairing an appealed test

A task an appeal queued asks you to repair one spec test, in a copy holding the appealing coder's
work. Edit only that test, or a rule's own files in `lint/`, and keep what it means; then call
`repair_proof` with the appeal's id, the files you edited, by their paths from the repository's
root, and a note. Orbit refuses a file other than the appealed test's, and one your copy didn't
change, then confirms the new version in a fresh checkout:

- a test whose proof hasn't landed yet must still fail on an assertion three times at its
  reviewed commit, as a proof must;
- a test already in the spec folder must, on the coder's work, pass or fail on an assertion,
  never fail before a test body runs, be killed or fail to start;
- a rule must still flag its flag example and accept its accept example.

When the test's proof has a hidden variant, the task says so; you can't see it. Write a new
variant of the same case with the repair, in the same form as a proof's (see "A hidden variant"):
its files beside the repaired test in `bug-regression/`, under new names, given to `repair_proof`
as `hidden`. Orbit refuses and checks it as it does a new proof's variant, and runs it as the
repaired test runs: three times at the reviewed commit, failing on an assertion each time, for a
proof not yet landed, or once on the coder's work, passing or failing on an assertion, for a test
already in the spec folder. Once both are confirmed, the new variant replaces the old one. With
no `hidden`, the old variant is dropped as the repair is agreed, and the repaired test stands
without one. A variant Orbit refuses refuses the repair and leaves the old variant in place;
Orbit says why, and you may hand the repair in again.

When the repair would change what the test means, call `refer_appeal` with the appeal's id and
why instead, and the planner answers it; a `change` the planner asked for can't be referred.

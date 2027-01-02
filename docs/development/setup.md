---
type: concept
title: Developing orbit
description: Setting up a clone to work on orbit, the checks every change passes, and where the conventions live.
covers:
  - pyproject.toml
  - .pre-commit-config.yaml
  - .orbit/config.toml
  - okf-base.yaml
  - tests/test_parameter_limit.py
  - tests/parameter_counts.py
  - tests/real_podman.py
  - tests/snapshots.py
  - tests/tmp_paths.py
  - tests/worker_cap.py
  - tests/fixtures/snapshots/*
  - tools/affected_tests.py
  - tools/spec_checks.py
  - deploy/compose.habitat-dev.yaml
  - .github/workflows/ci.yml
  - benchmarks/**
---

# Developing orbit

To develop orbit itself, work in a clone and run it with `uv run`:

```sh
uv sync
uv run pre-commit install
```

Write tests first. Coverage is held at 100% (`fail_under` in `pyproject.toml`); only
untestable boilerplate is excluded (`__main__.py`, `assert_never` arms, `TYPE_CHECKING`).

```sh
uv run pytest --cov     # tests; fails below 100% coverage
uv run ruff check .     # lint
uv run ruff format .    # format
uv run okflint validate # the docs bundle: front matter and links
uv run mypy             # type-check
uv run lint-imports     # enforce frontend/backend separation
uv run lizard src tests tools web/src web/e2e web/e2e-stack -x '*/generated.ts' -w -C 6 -L 100   # complexity and length
```

The limit of five parameters per function is held by a test, which `pytest` runs, rather than by
Lizard: its rule is `tests/parameter_counts.py`'s, pinned by `tests/test_parameter_limit.py`, and
`tests/test_contracts.py` checks every function in `src` and `tests` against it in the one cached
pass that also gathers the source and no-op contracts' findings, so each file is parsed once.

`uv run python tools/affected_tests.py` runs the Python tests a change can affect; the unit test
step runs it, narrowed only in a coder's `run_check`, which passes `ORBIT_CHANGED_SINCE`. Without
`ORBIT_CHANGED_SINCE`, or with it empty, it prints `Full suite: ORBIT_CHANGED_SINCE isn't set.`
and runs exactly `pytest -m "not podman" --durations=25 --durations-min=0.5 --cov
--cov-fail-under=100`, the full run verification makes. Full or narrowed, it leaves out the tests
marked `podman`, which the "Container tests (real Podman)" step runs (see [Real-Podman
tests](#real-podman-tests)), and ends pytest's output with the 25 slowest tests taking half a
second or more, so a run shows where unit test time goes. Given a
tree id, it takes the changes since that tree (`git diff --name-only` plus the untracked files
git doesn't ignore), so this runs what your uncommitted changes affect:

```sh
ORBIT_CHANGED_SINCE=$(git rev-parse HEAD^{tree}) uv run python tools/affected_tests.py
```

It picks a `tests/test_*.py` that changed; that imports a changed module under `src/` or `tests/`,
directly or not, by grimp's import graph of `orbit` and `tests` (a deleted module still counts
for the modules whose source imports it); whose `READS`, or a helper's it imports, matches a
changed path; `tests/test_driving_skill.py` when a module `drive.py` imports changed; and any
test whose own source holds `sys.executable` when a `.py` under `src/`, or one under `tests/`
that isn't a `tests/test_*.py` (such as `tests/fake_claude.py`, which tests run as a script),
changed; and, for such a changed script, any test that imports, directly or not, a helper under
`tests/` that holds `sys.executable` and names the script's file name in quotes (such as
`tests/podman_calls.py`, which starts `fake_podman.py`), even when the change deletes or renames
the script. It prints which tests it
picked and why, or that none is affected. It runs the full suite instead, saying why, when
`tests/conftest.py` or a module it uses or names in `pytest_plugins` changed, `pyproject.toml`
or `uv.lock` changed, a file under `src/` or `tests/` that isn't Python changed, a path outside
`src/`, `tests/`, `docs/` and `web/` that no `READS` names changed (`tools/` included), git
can't list the changes, or the imports can't be read (such as a syntax error). It leaves out the
changes under `spec/`, which only Orbit writes and its "Spec lint" and "Spec tests" checks run:
a change only there picks nothing, and one mixing `spec/` with other paths picks as those alone
would.

A narrowed run measures coverage only on the changed source files that still exist, with
`coverage report --include=<them> --fail-under=100` after the picked tests pass, so a changed
file no picked test runs fails at 0%. When every picked test is a `podman` one, as when only
`tests/test_podman_real.py` changed, pytest collects none and exits 5, which a narrowed run counts
as a pass and goes on to the report; the full run still fails on it. A changed file `pyproject.toml`'s
`[tool.coverage.run] omit` matches (such as `src/orbit/__main__.py`) is left out, matched by
coverage's own glob rules against the file's absolute path under the repository root, and when no
changed source is left the report is skipped; an `omit` that can't be read runs the full suite.
Its coverage says nothing of the rest of the code, so the full run stays the one that counts.

Each test's `tmp_path` is a short-named folder directly under pytest's base temp (sockets need
short paths), made by `tests/conftest.py`'s own fixture. `pyproject.toml` sets
`tmp_path_retention_policy = "failed"`, and the fixture follows it
(`tests/tmp_paths.py`): a test whose setup and call passed has its folder deleted as it ends,
and a failing or erroring test's folder is kept, as is any folder whose test recorded no
phase outcome, so a broken hook keeps folders rather than deleting them. A `pytester` test in
`tests/test_tmp_paths.py` runs a passing, a failing and a setup-erroring test through the real
hook and fixture. When the whole run passes, pytest deletes its
base temp; otherwise it stays, under `<temp dir>/pytest-of-<user>/`, where pytest keeps the last
three runs. A full run so holds about 6 MB there at its peak, rather than the 500 MB it held
when every folder was kept.

Where `PYTEST_XDIST_AUTO_NUM_WORKERS` is set to a positive whole number, as Orbit's own habitat
sets it, an explicit `-n N` above it runs that many workers instead (`tests/worker_cap.py`,
wired as `tests/conftest.py`'s `pytest_cmdline_main`, ahead of xdist's), and pytest prints one
line such as `-n 16 capped at 5 workers (PYTEST_XDIST_AUTO_NUM_WORKERS).`, so an agent's own run
can't start more workers than its container's memory holds. `-n 0`, `-n auto`, `-n logical`, an
`-n N` at or below the number, and a variable that isn't a positive whole number are left as
they are. A `pytester` test in `tests/test_worker_cap.py` runs one capped run end to end.

Ruff's `PLC2701` (import-private-name), a preview rule turned on alone through
`explicit-preview-rules`, refuses `from module import _name`: a name another module imports is
public, as `orbit.cli`'s shared helpers (`exit_on`, `read_configured`, `open_backend`,
`Backend` and the rest) are. The only exceptions are the per-file ignores in `pyproject.toml`,
each with its reason: OpenTelemetry's logs, which exist only under
underscored modules, and tests that deliberately reach into one module's private helpers.
Ruff doesn't flag a private name imported within the importer's own package, so a contract in
`tests/test_contracts.py` fails on `from orbit.… import _name` anywhere under `src/orbit`
(dunders such as `__version__` aside), allowing only the uses it lists with their reason:
`_Message`, the base of the protocol's wire models, which the protocol's own modules share.

Ruff's `TID251` (banned-api) refuses an import of `orbit.agent.api`, the CLI's door into the
backend, anywhere under `tests/`: a test imports each name from the module that defines it.

Ruff's `W605` (invalid-escape-sequence) refuses a backslash Python doesn't know as an escape,
such as ``` ``publish``\es ``` in a docstring, which compiles with a `SyntaxWarning` today and
will be an error in a later Python. Docstrings say it in plain words instead ("what publishes").

A CLI command refuses through `orbit.cli.errors`: `fail(message)` prints the message to stderr
and exits with status 1, `refuse(message)` does so with status 2, and `exit_on` refuses with an
error's message. Both hide the exception being handled, so no traceback shows. A contract in
`tests/test_contracts.py` fails on `raise typer.Exit(1)` or `raise typer.Exit(2)` in any other
module of `orbit.cli`. An exit that refuses nothing on stderr names its status where it's decided,
such as 130 when Ctrl+C detaches, or `orbit batch check`'s status 1 after its problems are
reported on stdout.

A test module, or a test helper, that reads a repository file outside `src/` and `tests/`
declares it in a module-level `READS`: a list of string literals, each a glob relative to the
repository root, matched with `PurePosixPath(path).full_match(glob)`, such as
`READS = ["docs/protocol/*.md"]` in `tests/protocol_docs.py`. A coder's narrowed run of the unit
tests picks the test modules a change affects by their imports and by these globs, so a read left
out would let a change to that file skip the tests that read it. A contract in
`tests/test_contracts.py` holds every `.py` under `tests/` to it: a module whose source builds a
path above `tests/` from `Path(__file__)` (`.parent.parent`, or `.parents[1]` and beyond, with or
without `.resolve()`) must assign `READS` a non-empty list of string literals, which the picking
reads without running the module. The contract and the picker read it with one function,
`tools/affected_tests.py`'s `read_reads` (or `find_reads` on a parsed module): the last
module-level assignment, plain or annotated, wins, and anything but a non-empty list of string
literals is refused, which makes a narrowed run fall back to the full suite. `tests/conftest.py`'s `pytest_plugins` is read by the same rule, `find_strings`, but may be empty. Each glob's first segment must be literal, with no `*`, `?` or
`[`, so no glob names every path; and each glob must match a file `git ls-files` lists, so a stale
or mistyped one fails, naming the module and the glob. `READS` names only files a module reads
for their contents: `tests/test_config_file.py` lists every tracked file's name with `git
ls-files`, yet names only `.orbit/config.toml`, `.orbit/skills/**`, `docs/*`, `docs/w*/**`,
and the real-Podman test files the container check's list is held to,
`tests/test_*_real.py`, `tests/test_container_ownership.py` and `tests/real_podman.py`,
because a new or renamed path outside `src/`, `tests/`, `docs/` and `web/` that no `READS` names
already runs the full suite, and its checks match `web/` wholesale and every `docs/` path but a
top-level file other than `docs/index.md` and `docs/overview.html` and an area starting with
`w` other than `docs/workspaces/`, which those two `docs/` globs cover.

Nothing under `src/` imports dynamically, through `importlib.import_module` or `__import__`, so
the import graph that picks a change's tests misses no edge; a contract in
`tests/test_contracts.py` fails on such a call, naming the module.

The program's output agents and users read is pinned byte for byte by snapshot files in
`tests/fixtures/snapshots/`: `cli-help.txt` holds every command's `--help`, hidden commands
included, rendered at 200 columns (`tests/test_cli_help.py`), and `mcp-tools.json` each MCP tool's
name, description and input schema (`tests/test_mcp_host.py`), so a change to a docstring the CLI
or the MCP server shows fails a test. When the change is deliberate, regenerate them with
`ORBIT_REGENERATE_SNAPSHOTS=1 uv run pytest tests/test_cli_help.py tests/test_mcp_host.py`
(`tests/snapshots.py`) and commit the files it writes.

Typer renders the CLI's help as rich markup, which takes a bracketed lowercase word for a style
tag and drops it, so help text and command docstrings escape a config table's opening bracket:
`"\\[server] host"` shows `[server] host`, and `[\\[skills]]` shows `[[skills]]`. Command docstrings
are also read by the code reference (`docs/overview-assets/build-reference.py`), which undoes the
escape. Messages printed outside `--help` don't go through rich and keep plain brackets.
`tests/test_cli_help.py` walks every command and fails on any command's or parameter's help that
leaves a `[` unescaped before a lowercase letter or another `[`, naming the command and parameter,
so a snapshot regenerated with a dropped bracket can't pass.

Property-based tests use Hypothesis, with no example database and few examples: `tests/conftest.py`
loads a profile without a database and with `TESTS_EXAMPLES` (25) examples per test, so a run never
replays examples an earlier one saved and each property stays a quick check among the unit tests.
The tests set neither: no `@settings(max_examples=...)` and no database of their own, so the
profile governs the ordinary run and the fuzz round's plugin can load its own, with a database and
`FUZZ_EXAMPLES` (100) examples, for the round's normal runs; the fuzz round is what runs them long.
A contract in `tests/test_contracts.py` holds that rule: it fails, naming file and line, on any
call to Hypothesis' `settings(...)` in `tests/*.py` but `tests/conftest.py` that passes
`max_examples=` or `database=`, as a decorator or as `find`'s `settings=`; source held in a string,
such as a pytester project's, isn't code and isn't read.
`tests/test_fuzz_round_runs.py` checks that an ordinary run has no database and the ordinary count,
and that the plugin's profile wins over a conftest's on both. The tests over the untrusted text
orbit reads keep each example cheap, with bounded sizes and depth and the trusted package data
read once: `tests/test_wire.py` decodes any text or JSON as a command or an event, which gives a
model, `None` for an unknown event type, or a `ProtocolError`, and decodes an encoded command or
event to the same one; `tests/test_config.py` loads generated TOML tables, and
`tests/test_config_file.py` reads any text as the project's `.orbit/config.toml`, rewriting one
file per example, each giving a config or a `ConfigError`; `tests/test_background_findings.py`
holds the findings folder's contract over generated names, bytes and reports in memory, and
`tests/test_findings_folder.py` reads a table of real folders of untrusted names and bytes.

The hot paths' benchmarks live in `benchmarks/`, apart from the tests, and use pytest-benchmark,
which doesn't time under xdist, so they run unspread:

```sh
uv run pytest benchmarks -n 0 --benchmark-only
```

`benchmarks/task_save.py` isn't a pytest benchmark: `uv run python benchmarks/task_save.py` times
saving a board of a few hundred tasks after each of a run of changes, of one task, a task added at
the front and one taken off near it, and prints each kind's median and slowest save.
`benchmarks/test_task_finish.py` times finishing one task on boards of 50, 500 and 1,500 tasks,
through publishing its `TaskListChanged`, logging it in SQLite and sending it to two connections
that ask for brief tasks, so a task list change that grew with the board would show.
`benchmarks/test_finding_list_page.py` times a `list_findings` page since a recent landing in a
SQLite store of 300 saved sessions, so a page that read every saved session's tasks again would
show.
`benchmarks/test_scenario_results.py` times hearing a first `scenarios` run of 300 scenarios,
each passing, against a store held in memory, so a run whose results were saved or decided one
scenario at a time would show.
`benchmarks/test_scenario_history.py` times recording that run of 300 scenarios, each with a
full history of 100 steps, in a SQLite database, checking it takes one store call and leaves
each history at 100 steps, so steps saved one scenario at a time, or trimming that grew with the
history, would show.
`benchmarks/test_background_hearing.py` times background tests hearing a turn's usage
`TaskChanged` in each of four workspaces with boards of 300 tasks, their branches in real
repositories, and then a message in one of them, through the look that follows, so a turn that
read the branch commits again, woke the owner or looked again at workspaces it didn't concern
would show.
`benchmarks/test_background_catalog.py` times a change to the background settings, through the
`Catalog` it sends, with three workspaces each keeping 50 saved sessions of 200 tasks in SQLite, so
a background change that listed every saved session again would show. It borrows the tests'
hosts and connection helpers, which `pythonpath = ["."]` in `pyproject.toml` lets `benchmarks/`
import.

`.orbit/config.toml` runs them as the `bench` set every 10 landings, through `tools/benchmarks.sh`:
its first run saves the baseline and passes, and each later run fails when a mean is more than 10%
slower than it. The baseline stays as it is, so a slowdown spread over many changes shows too;
after a slowdown you accept, delete its `benchmarks.json` and the next run saves another. Run
without a directory, `sh tools/benchmarks.sh` keeps a baseline of your own in `.benchmarks/`.
Strict mypy checks `benchmarks/` with the rest, in every task's Quick checks, so a change that
breaks a benchmark's calls fails there rather than landings later in the `bench` set;
`tests/test_strict_types_config.py` keeps `benchmarks` in mypy's `files`.

Mutation testing and fuzzing run as background rounds rather than checks: `uv run python
tools/mutation_round.py` mutates the Domain code with mutmut, a dev dependency, a file at a time,
and `uv run python tools/fuzz_round.py` fuzzes the property-based tests with `hypothesis fuzz`,
from the dev dependency `hypothesis[fuzz]` (see
[Orbit's mutation and fuzz rounds](mutation-round.md)); `.orbit/config.toml` has no `mutation` or
`fuzz` set for them yet.

The web app in `web/` has its own toolchain and checks (see
[The web app's code](web-frontend.md)); install its packages with `npm --prefix web ci`.

Orbit verifies its own agents' work with the same checks: `.orbit/config.toml` lists them as its
verification steps, the quick ones first (see [Verification steps](../verification/steps.md)).
`okflint validate` checks the docs bundle against `okf-base.yaml`, and
`tests/test_docs_links.py` checks the relative links in the README and every doc, which okflint
skips in indexes and the log, and their anchors: an anchor on a Markdown file, or a bare one on
its own document, must be the GitHub slug of one of that file's headings. It also checks every
concept's `covers`: each entry, a path or a glob, must match a file of the repository.

Orbit's conventions live in skills, which orbit gives its own agents: `code-style`, `python` and
`application` among the skills it ships (see [The skills orbit ships](../skills/shipped.md)), and
the project's own `layers`, `orbit` and `lessons` in `.orbit/skills/` (see
[The project's skills](../skills/project-skills.md)). `CLAUDE.md` points a session outside orbit
at them. Where each kind of code goes is in [Code types](code-types.md).

## Real-Podman tests

Tests that need a real Podman, such as those of the runner's Podman adapter
(`tests/test_podman_real.py`), carry the `podman` marker and skip unless three variables are
set: `ORBIT_PODMAN_TESTS=1` asks for them, `ORBIT_TEST_CONTAINER_HOST` is the test Podman's
socket URL, and `ORBIT_TEST_SCRATCH` a directory that the tests and the test Podman see at the
same path, the only place the tests bind from. They reach Podman with `podman-remote --url`
(or `podman --remote --url`), never plain `CONTAINER_HOST`, label what they start
`orbit.test=<run id>`, and remove it when they end; the first of a run removes what a crashed
run left: another run's containers created more than six hours ago, longer than any test run, so
runs sharing a test Podman never remove each other's live containers. Every container goes as the
runner removes its own (`remove_containers`, through `build_remove_arguments`), with `--volumes`,
so the anonymous volume an image's `VOLUME` gives it, such as the git image's `/git`, goes too,
and a named one stays: left behind, each held one of the test Podman's 2,048 locks, until none
were left for a container. A run notes the test Podman's volumes as it starts and, at its end, warns
in the summary (`volumes left in the test Podman`), with their count and names, of the volumes no
container uses that it gained since (`choose_left_volumes`); volumes carry no labels, so one may be
another run's, and the warning fails nothing.

The images they build go too, failed builds' steps included. Podman puts a build's `--label` on
its last image alone, and a failed build leaves its finished steps as untagged images nobody knows
the ids of, so a test builds inside `owning_images` (`tests/real_podman.py`), entered before its
first build, and writes its Dockerfiles through `label_dockerfile`, which adds `LABEL
orbit.test=<run id> orbit.test.build=<owner id>` after each `FROM`: every step after it carries
both labels, and no other test's build can share it. When the block ends, however it ends, it
removes the containers carrying its `orbit.test.build`, then its dangling images, pass by pass
until their parents are gone too. Which images go is decided by the pure rules beside
`choose_crashed` (`choose_owned_images`, `choose_left_images`), over `podman images --all --format
json` (`list_test_images`, which lists again, up to `IMAGE_LISTING_ATTEMPTS` times, when Podman
fails a listing with exit status 125 because another worker removed an image while it read it,
and notes Podman's stderr on the error once every try fails), and only the ids chosen are removed, with `image rm --no-prune`, never a parent with them: a
cleanup through `podman image prune --filter label=…` and `podman ps --filter label=…`, tried
first, removed images other tests were still using. A tagged image, such as the base images the
tests pull, is never chosen. A test killed by its timeout runs no `finally`, so
the run's end, once every worker is done, removes the run's own dangling images (a worker that used
the test Podman tells the controller its run id), and the first of a run removes another run's
dangling images older than six hours, as it does its containers.

For Orbit's own development, the stack's `podman-test` service
(`deploy/compose.habitat-dev.yaml`) provides the socket and the scratch, and shares them with the
`runner` service alone, which it starts with `--test-socket /run/podman-test/podman.sock
--test-scratch /var/lib/orbit-test`; the `orbit` service gets neither. It holds 8 GB and 4,096
processes, the limit `deploy/limit-processes.sh` sets after `podman-compose up -d`, as
podman-compose 1.3.0 passes none on (see [The runner service](../serving/container.md#the-runner-service)).
A containers.conf drop-in of its own sets `exit_command_delay = 1` in `[engine]`, so its API
service ends each exec's `conmon` a second after the exec exits rather than five minutes, when a
few hundred execs would hold over 1,000 processes. Orbit's own
`.orbit/config.toml` sets `[habitat] test_podman = true`, so the runner mounts them into Orbit's
check containers, with all four variables set, `ORBIT_PODMAN_USERNS_TESTS=1` among them, and the
real-Podman tests run in Orbit's own "Container tests (real Podman)" step, only for a task changing
the code that runs containers (see [Orbit's own steps](../verification/steps.md#orbits-own-steps)
and [The test Podman](../habitats/runner.md#the-test-podman)); agents' containers never get them. Run them
yourself with:

```sh
ORBIT_PODMAN_TESTS=1 uv run pytest -m podman -n 2
```

CI runs them in a `podman` job of their own, against a rootless Podman service it starts. Its `check` job runs the full suite, `uv run pytest --cov`, on every push to `main` and every pull request, and caches
mypy's `.mypy_cache` keyed on the Python version and `uv.lock`, so a cold mypy is paid only when
either changes. After the unit tests it runs the spec folder's checks with `uv run python
tools/spec_checks.py`: it reads `spec/orbit.toml`, the marker Orbit writes with the first proof
of a review finding that lands, and runs its `lint` command, then its `bug-regression` command,
from the repository's root, stopping at the first that fails with its exit status. Without the
marker it prints `No spec folder; nothing to run.` and passes; a marker that can't be read fails
with status 1, saying why. `tests/test_config_file.py`, which holds every tracked file to the unit
test step's `paths` or to the files the quick checks read, accepts those under `spec/` too, as
the spec checks cover them.

Among them, `tests/test_egress_real.py` proves the network allow-list: a runner of its own on the
test Podman, with a gateway image the test builds (`tests/gateway_images.py`, the relay and proxy
modules of this checkout), its proxy told each workspace's list as Orbit tells it. In `open`, a
run on the workspace's run network with the proxy's variables reaches `https://pypi.org/` and
`https://example.org/` with `curl`, from an image the test builds with Debian's `curl`. In
`mirrors-only`, a habitat build on the run network installs a one-file package with `pip install
--index-url "$PIP_INDEX_URL"` from a stand-in mirror, an HTTPS server in a container on the egress
network with a certificate `openssl` makes, its name in `mirror_hosts` and its index in
`mirror_env`, and fails with the proxy's 403 when `PIP_INDEX_URL` names `pypi.org`. A case
needing a public host the test Podman can't reach is skipped, saying which.

Those that start user-namespaced containers, such as the runner's mapped containers
(`tests/test_podman_userns_real.py`), carry the `podman_userns` marker as well and skip unless
`ORBIT_PODMAN_USERNS_TESTS=1` is set too. Set it once `podman-test` has the options in
`deploy/compose.habitat-dev.yaml` (recreate the service by hand after they change). CI's `podman`
job leaves them out, as GitHub's rootless Podman maps ids differently. Run them with:

```sh
ORBIT_PODMAN_TESTS=1 ORBIT_PODMAN_USERNS_TESTS=1 uv run pytest -m podman_userns -n 2
```

Among them, `tests/test_egress_real.py`'s `allow-list` case needs `ORBIT_TEST_UPSTREAM_HOST`,
the name the test Podman's containers reach the test's process by, and skips without it; that
file is the only one that reads the variable, through `tests/real_podman.py`'s `needs_upstream`
(and `find_upstream_host`, which names the host its gateway reaches).
Orbit's check containers don't set it, as nothing reaches into them, so Orbit's own checks skip
it. In it, a run reaches `https://pypi.org/`, a public registry, and is refused
`https://example.org/` with the proxy's 403, reaches nothing with `--noproxy '*'`, and the refusal
reaches Orbit's `/egress/refused`, recorded as an `orbit.egress.refused` event with the task id
of the run's container's labels.

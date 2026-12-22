---
type: concept
title: Tests on the habitat path
description: How the suite runs agents and steps in habitats, through LocalRuntime, the local stand-in HabitatRuntime, and a habitat seeded proven, the shared factories that build hosts, desks and backends that way, the contract tests the runtimes share, the CLI's stand-in runner, and the stand-in runner process the full-stack test starts.
covers:
  - tests/local_runtime.py
  - tests/habitat_path.py
  - tests/agent_fakes.py
  - tests/test_habitat_runtime_contract.py
  - tests/test_local_runtime.py
  - tests/local_runner.py
  - tests/test_local_runner.py
---

# Tests on the habitat path

Orbit runs every agent and every check in a habitat, with no host mode (plan 00088, decisions
14 and 16). The shared factories build what they make on the habitat path, and tests that run
agents and steps do so through a stand-in runtime that runs commands on the machine running the
tests, a test double only.

## LocalRuntime

`tests/local_runtime.py`'s `LocalRuntime` is a `HabitatRuntime` whose containers are only
records. `start` records the spec and gives an id (`local-<n>`), and the binds' targets are their
sources, so paths work as they are. `spawn` runs the command here, in its directory, with the
container's variables, those the caller gives and this process's `PATH`, so `tests/fake_claude.py`
and the stand-ins work, its streams piped, killing it and what it started as its block is left;
each container's commands carry a process tag of their own, so `stop` kills what they left and
`list_processes` lists those still alive. `build` and `add_slice` give fixed ids, the slice
`local`; `ensure_gateway` gives the MCP host's own URL, as runs here reach it directly;
`find_capacity` gives more memory than any test asks for; pods run their containers the same way.

It passes the contract tests the runtimes share, in `tests/test_habitat_runtime_contract.py`:
containers listed by their labels until stopped or pruned and a pod's stopped with it, on the
runtimes that start containers (`CONTAINING`: `LocalRuntime` and `FakeBuildRuntime`), and a
command reporting what it prints and how it exits, on those and `FakeHabitatRuntime` too
(`RUNNING`).

## The shared factories

`session_for`, `desk_for`, `build_host` and the builders in `tests/plane_fakes.py`,
`tests/batch_runner_fakes.py` and `tests/session_builders.py` build on the habitat path unless a
test names `habitats` itself:

- the habitats settings `LOCAL_HABITATS` in `tests/habitat_path.py`, the runtime `LocalRuntime`
  and checkouts that are only names (`FakeCheckouts`), unless the test gives its own;
- a store, the test's or a fresh `FakeStore`, keeping the workspace's habitat seeded `proven` on
  the slice `local`, detected from the tree as it stands, so nothing builds as a host opens; a
  fake tree tracks a root `Dockerfile` at its base, as a repository whose habitat is proven
  does, and a fake tree's commit that names no files tracks what its base does;
- a tree, the test's or a fresh `FakeTree`, as orbit gives every workspace whose agents it runs
  one, and with it each turn in a container, each run's workspace made from checkouts of the
  mirror, the gateway reaching orbit from a host on a port of its own (`FakeHost`, at `URL`),
  and `fetch_page`, which refuses every page.

A test of the code that still serves a host with habitat checkouts and no tree, a shape orbit
never builds, names `tree=NO_TREE`: nothing houses its agents, and they work in directories on
the machine (the workspace's root, `FakeTempDirs`, `FakeCopies`). A test that runs real commands
in the coder's tree gives a `FakeTree` whose `path` exists.

A test waits for the habitat's detection, with `counted_on`, before it runs a set or arms a tree
failure meant for later. A test that names `habitats` itself builds the rest of the habitat path
itself too; a host it gives no habitat checkouts is a plain directory's, whose work orbit refuses.

## The CLI's runner

Every command that runs agents asks the runner first, and exits when none answers. An autouse
fixture in `tests/conftest.py` has the CLI reach its runner through a fresh `LocalRuntime`, so
every CLI test starts; the tests of the runner check put the real `RunnerClient` back.

## The full-stack test's runner

The web app's full-stack test runs a real `orbit serve`, which finds its runner over a socket
rather than through the autouse fixture. `tests/local_runner.py` is that runner, run as
`uv run python -m tests.local_runner <socket>`: the runner's own server, `serve_runner`, with a
`LocalPodmanRunner` that hands each request to a fresh `LocalRuntime`, so containers are only
records and their commands, the planner's stand-in `claude` among them, run on the machine with
the runner's `PATH`. It answers a `capacity` with `LOCAL_CAPACITY`, leaves the registries alone,
prints `Stand-in runner listening on <socket>` once it answers, and runs until interrupted.
`tests/test_local_runner.py` drives it through the real `RunnerClient`.

---
type: concept
title: Tests on the habitat path
description: How the suite runs agents and steps with habitats on, through LocalRuntime, the local stand-in HabitatRuntime, and a habitat seeded proven, the shared factories that build hosts, desks and backends that way, the contract tests the runtimes share, and the opt-out for tests of host-path code.
covers:
  - tests/local_runtime.py
  - tests/habitat_path.py
  - tests/agent_fakes.py
  - tests/test_habitat_runtime_contract.py
  - tests/test_local_runtime.py
---

# Tests on the habitat path

Orbit is moving to run every agent and every check in a habitat, with no host mode left (plan
00088, decision 16). The suite gets there first: the shared factories build what they make on the
habitat path, and tests that run agents and steps do so through a stand-in runtime that runs
commands on the machine running the tests, a test double only.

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
containers listed by their labels until stopped or pruned, a pod's stopped with it, and a
command reporting what it prints and how it exits, on `LocalRuntime`, `FakeBuildRuntime` and
`FakeHabitatRuntime` alike.

## The shared factories

`session_for`, `desk_for`, `build_host` and the builders in `tests/plane_fakes.py`,
`tests/batch_runner_fakes.py` and `tests/session_builders.py` build on the habitat path unless a
test names `habitats` itself:

- habitats enabled (`LOCAL_HABITATS` in `tests/habitat_path.py`), the runtime `LocalRuntime` and
  checkouts that are only names (`FakeCheckouts`), unless the test gives its own;
- a store, the test's or a fresh `FakeStore`, keeping the workspace's habitat seeded `proven` on
  the slice `local`, detected from the tree as it stands, so nothing builds as a host opens; a
  fake tree tracks a root `Dockerfile` at its base, as a repository whose habitat is proven
  does, and a fake tree's commit that names no files tracks what its base does;
- for agents working in a tree, as orbit houses only those: each turn in a container, each run's
  workspace made from checkouts of the mirror, the gateway reaching orbit from a host on a port
  of its own (`PortedHost`), and `fetch_page`, which refuses every page.

What changes there is the habitat path's decided behaviour: the habitat's proof in place of the
startup check, a step's environment only `NO_COLOR=1` beside its image's, roles working in
checkouts of the mirror, the habitat's tools granted, and a landing's habitat check. A test waits
for the habitat's detection, with `counted_on`, before it runs a set or arms a tree failure meant
for later.

A test of host-path code opts out with `habitats=HOST_PATH`; `tests/habitat_path.py` lists those
still on it, each code the next step of plan 00088 deletes.

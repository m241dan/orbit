---
type: concept
title: Tests on the habitat path
description: How the suite runs agents and steps in habitats, through LocalRuntime, the local stand-in HabitatRuntime, and a habitat seeded proven, the shared factories that build hosts, desks and backends that way, the contract tests the runtimes share, the CLI's stand-in runner, and the stand-in runner process the full-stack test starts.
covers:
  - tests/local_runtime.py
  - tests/habitat_path.py
  - tests/agent_fakes.py
  - tests/plane_fakes.py
  - tests/pair_fakes.py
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
`find_capacity` gives more memory than any test asks for; `read_memory_use` gives every container
it holds `memory_use`, none unless a test sets it, and none for any other, noting each read in
`memory_reads` and failing with `memory_failure` while it's set; `read_cpu_use` gives a container
it holds what `cpu_usage` holds for it, none unless a test sets it, fails for any other, and fails
with `cpu_failure` while it's set; pods run their containers the same way.

It passes the contract tests the runtimes share, in `tests/test_habitat_runtime_contract.py`:
containers listed by their labels until stopped or pruned, a pod's stopped with it, and no
memory use for a container stopped or never started, on the runtimes that start containers (`CONTAINING`: `LocalRuntime` and `FakeBuildRuntime`), and a
command reporting what it prints and how it exits, on those and `FakeHabitatRuntime` too
(`RUNNING`).

## The shared factories

`session_for`, `build_desk`, `desk_for`, `build_host`, `host_for`, `parts_for` and the builders in
`tests/plane_fakes.py`, `tests/batch_runner_fakes.py` and `tests/session_builders.py` build on
the habitat path. `host_for` gives a host that runs no agent, and `parts_for` its `HostParts`,
for a test's own subclass of `WorkspaceHost`; every test builds its hosts through one of these,
as a host always has agents, a store, a usage ledger, a habitat runtime, settings,
fallback files, a verification, storage settings, what recovers fallback files, telemetry,
a schedule clock, a seed source and a findings folder reader (`keep_records` gives a fresh
`FakeStore`, and for the others what `HOST_STAND_INS` makes, where the test names none:
`count_seeds` draws 1, 2, 3 and so on, and `read_no_findings_folder` finds none), and its agents always have the parts `agents_for` gives stand-ins for: a `planner_role` and `read_checks` that read what the test
gave, a `load_checks` that loads a work's config text over no user config (`load_project_checks`), `file_names` that list no file, a `container_scanner` that can scan no container, as
the stand-in runtime's are only records, an `mcp` proxying no server and `pages` that refuse
every page. They build with:

- the habitats settings `LOCAL_HABITATS` in `tests/habitat_path.py`, the runtime `LocalRuntime`
  and checkouts that are only names (`FakeCheckouts`, or `WrittenCheckouts`, whose checkouts read
  back the files written into them), unless the test gives its own; a
  `session_for` test that wants other habitat settings on the same path, such as another
  `memory_mb`, names them `path_habitats`;
- a store, the test's or a fresh `FakeStore`, keeping the workspace's habitat seeded `proven` on
  the slice `local`, detected from the tree as it stands, so nothing builds as a host opens; a
  fake tree tracks a root `Dockerfile` at its base, as a repository whose habitat is proven
  does, with a text for each root Dockerfile it tracks that has none, so its recipe can be read,
  and a fake tree's commit that names no files tracks what its base does;
- a tree, the test's or a fresh `FakeTree`, as orbit gives every workspace whose agents it runs
  one, and with it each turn in a container, each run's workspace made from checkouts of the
  mirror, the gateway reaching orbit from a host on a port of its own (`FakeHost`, at `URL`),
  and `fetch_page`, which refuses every page.

A test that names its host's `habitats` itself, as the tests of detection and builds do, gets a
store with no habitat seeded, no tree, and the stand-in runtime unless it gives its own;
given a tree, a
`habitat_runtime` and
`habitat_checkouts`, as a repository's host has them, its agents are housed the same way, in
containers of its runtime and checkouts of its own. A host it gives no habitat checkouts is a
plain directory's, whose work orbit refuses; only tests build one, as orbit refuses a plain
directory when it's added, before a host is built.

`build_desk` gives a desk and the launcher playing its agents, for a test that drives a chat, a
lane or a run itself, and `desk_for` the desk alone. Both house the desk's turns in containers
of a `LocalRuntime` at a run site, from the image of a habitat proven from the tree's root
`Dockerfile`, or of the record a test's `habitat_record` reads, its runs' workspaces made from
the test's `habitat_checkouts` if it gives them. A test that starts an `AgentRun` itself gives
it a place, `RUN_PLACE` or one of its own, as the lanes do, so its turn runs in a container.

Orbit never builds a workspace whose agents work outside containers, and has no code that runs
a turn in a directory on the machine, so the factories build two shapes only: a repository's,
and, with `tree=NO_TREE`, a plain directory's, with neither tree nor habitat checkouts, and so
no mounts, gateway or containers. Entry builds the first alone: `open_workspace` refuses a
directory outside a git repository before it takes its lock (see
[Served workspaces](../workspaces/served-workspaces.md#adding-and-removing)), so the second
shape is the host's own backstop, and the tests that serve a workspace through the CLI
(`tests/test_serve.py`, `tests/test_serve_workspaces.py`, `tests/test_restoring_served.py`,
`tests/test_cli.py`, `tests/test_cli_overview.py`) serve throwaway repositories made by
`init_repo` in `tests/git_repo.py`. Every turn there is refused with
`Orbit runs agents only in git repositories; run git init here.` before an agent starts,
whichever way it's asked for: `tests/test_plain_directory_doors.py` covers the planner's turns
that carry on its work, deliver a consultation and take a pair's text, and
`tests/test_role_workspace.py` every role workspace.

A test that needs a repository's habitat unproven gives its host a runtime whose builds fail
(`FakeBuildRuntime` with a build failure) and a builder that gives up, so its agents are housed
as any other's.

A test that builds a work lane, its turns, a log writer or an outbox by hand gets the parts
orbit always wires from `beside_for`, `work_parts_for`, `catch_overflow` and `outbox_for` in
`tests/agent_fakes.py`: each takes what the test names and fills the rest with stand-ins, such
as an uncapped line for coders, memory that is always free, a wait for the habitat that asks
no builder, and fallback files kept in memory.

The parts of a session a test builds by hand come from the same file, each filling what the
test leaves out with a stand-in that does nothing: `review_hooks_for` a review lane's hooks,
`seat_hooks_for` a conversational seat's, `halt_for` a storage halt, `triggers_for` a
trigger engine that kicks no lane and runs no checks, `lanes_for` a session's lanes beside
the planner's, and `trace_as` a tracing type that records nowhere. `Unpausable` pauses no
runtime and `refuse_nothing` refuses no work. Orbit's own code holds none of these: every
part its host builds is given whole.

A test that runs real commands in the coder's tree gives a `FakeTree` whose `path` exists. A
test waits for the habitat's detection, with `counted_on`, before it runs a set or arms a tree
failure meant for later.

## Reading what orbit keeps to itself

Where a test asserts on state no caller in orbit reads, a helper beside the fakes reads it, so
the class holds no method for tests alone: `coders_running` and `checks_running` in
`tests/plane_fakes.py` count the slots a control plane's coders and check runs hold,
`queued_work` in `tests/agent_fakes.py` gives the commands a read-only host queued, and
`has_landed_sides` in `tests/pair_fakes.py` says whether a pair's landings remember a landed
side.

## The CLI's runner

Every command that runs agents asks the runner first, and exits when none answers. An autouse
fixture in `tests/conftest.py` has the CLI reach its runner through a fresh `LocalRuntime`, so
every CLI test starts; the tests of the runner check put the real `RunnerClient` back.

## The full-stack test's runner

The web app's full-stack test runs a real `orbit serve`, which finds its runner over a socket
rather than through the autouse fixture. `tests/local_runner.py` is that runner, run as
`uv run python -m tests.local_runner <socket>`: the runner's own server, `serve_runner`, with one
`LocalPodmanRunner` over one `LocalRuntime`, which `serve_local_runner` builds and every request shares, so containers are only
records and their commands, the planner's stand-in `claude` among them, run on the machine with
the runner's `PATH`. It answers a `capacity` with `LOCAL_CAPACITY`, leaves the registries alone,
prints `Stand-in runner listening on <socket>` once it answers, and runs until interrupted.
`tests/test_local_runner.py` drives it through the real `RunnerClient`.

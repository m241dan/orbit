---
type: plan
title: Runner and Podman adapter requirements
status: in-progress
date: 2026-12-13
---

# Runner and Podman adapter requirements

The requirements for step 2 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code and against spikes S1 (`00070-spike-s1-nested-podman.md`), S3 (`00072-spike-s3-shared-checkouts.md`) and S4 (`00071-spike-s4-state-ownership-disk.md`); this record stands without the design. Nothing a user of `orbit serve` sees changes: this step adds `orbit runner` and the adapter that will talk to it, which later steps wire in.

## Goal

The Habitat Builder runs every agent and check in a container. Only one small process may hold the Podman socket (design decision 4): `orbit runner`, which accepts a narrow, allow-listed set of requests from `orbit serve` over a Unix socket and refuses anything else, so a bug in the control plane can't start a privileged container. This step builds the runner, its Podman adapter, the client adapter behind a `HabitatRuntime` port, a stand-in `podman` for tests, and real-Podman tests that run only where a test Podman is given.

## Definition of done

- The runner refuses a request for a privileged container, added capabilities, host networking, a device, and a bind source outside its roots, each with a test.
- With real Podman, `start`, a command run in the container (`exec`), `stop` and removing a previous runner's leftovers work on `docker.io/library/debian:bookworm-slim`.
- Every check in `.orbit/config.toml` passes; the real-Podman tests skip there unless asked for, and run in a CI job of their own.

## Requests

1. The runner serves `start`, `exec`, `stop`, `list` and `prune`. `build` and `add_slice` come with step 5 (build and prove), the first step that calls them. Over all of the design's requests now: nothing builds an image before step 5, and a build's context comes from step 3's checkouts.
2. `start` takes a container spec and returns the container id. The container runs an idle `sleep infinity` under `podman run --detach --init`, and every command runs in it through `exec`. Over running the agent as the container's main process: decision 15's container per turn holds several commands (the runtime, its MCP servers), and stopping the container ends them all.
3. `exec` runs a command in one of the runner's containers, with a working directory and environment, and keeps its connection for the session: the client sends stdin chunks, the end of stdin and signals; the runner sends stdout and stderr chunks and finally the exit status. A signal reaches the command run, not the container's idle process. Closing the connection kills the command.
4. `stop` removes a container, killing what runs in it. `list` returns the runner's containers carrying given labels, with id, image, labels and state. `prune` removes every one of them carrying given labels.
5. Every request gets exactly one outcome: its result, a refusal naming why, or a failure carrying Podman's message.

## Refusals

6. A request is a closed model: a field it doesn't know, such as `privileged`, `cap_add` or `devices`, makes it a refusal. Over refusing named flags: there is no field through which a flag could reach Podman.
7. The network is `open` (Podman's default network) or `none`. Anything else, `host` included, is refused. Steps 7 and 9 add the gateway's internal network and the allow-list modes.
8. A bind's source is allowed only when its real path, with symlinks resolved, is one of the runner's roots or inside one; its target must be absolute and not `/`, `/proc`, `/sys`, `/dev` or under them. The roots are the directories the runner was started with (`--checkouts`, `--homes`, `--mirrors`, `--workspaces`, `--contracts`, each optional). A runner given none allows no binds.
9. An image reference or an environment variable name that could be read as an option (leading `-`), or an environment name that isn't `[A-Za-z_][A-Za-z0-9_]*`, is refused.
10. Labels: every container the runner starts carries `orbit.runner=<id>` beside the request's labels, and a request can't set `orbit.runner` itself. `exec`, `stop` and `list` only reach containers carrying the runner's own label; another container's id is refused as unknown.
11. The arguments the runner gives Podman come only from the spec, built by a pure function: never `--privileged`, `--cap-add`, `--device`, `--security-opt`, `--userns`, `--uidmap` or a host network.

## Container spec

12. `ContainerSpec` (Domain, `orbit.agent.domain.containers`) holds `image`, `user`, `binds`, `env`, `network`, `memory_mb`, `cpus` and `labels`. A bind is `BindMount(source, target, mode)`, mode `read-only` (`--mount type=bind,src=…,dst=…,ro`), `writable` (`--mount type=bind,src=…,dst=…`) or `overlay` (`-v src:dst:O`), as the design's table gives. Over the design's logical mounts (a checkout at a commit) in the spec: the runner can only check concrete paths against its roots, and step 7 turns logical mounts into binds once step 3's checkouts can materialize them. `home_files` and `allowed_hosts` join the spec in the steps that use them (7 and 9).

## The runner process

13. `orbit runner --socket PATH [--checkouts DIR] [--homes DIR] [--mirrors DIR] [--workspaces DIR] [--contracts DIR] [--id ID] [--podman PROGRAM] [--podman-url URL]`. `--id` defaults to `local`; `--podman` to `podman`; `--podman-url` adds `--url URL` to every Podman call. `--gateway-image` waits for step 7, which starts the gateway.
14. The socket is created with mode 0600, replacing a stale socket file left at that path, and removed when the runner stops. Over TCP: only `orbit serve`'s user can open it.
15. At start, before it serves, the runner removes every container carrying its own `orbit.runner=<id>` label, so a crashed runner leaves nothing behind.
16. Podman runs with `PODMAN_USERNS` and `CONTAINER_HOST` removed from its environment (spike S1: a client inheriting keep-id asks the server for it, and every run then fails).
17. The wire is JSON lines, one model module (`orbit.agent.external.runner_wire`) that the runner's server and its client both import, with byte chunks base64-encoded.

## The client

18. `HabitatRuntime`, a port in `application/ports.py` with `start(spec) -> str`, `spawn(container_id, command, cwd, env)` (an async context manager over a running process), `stop(container_id)` and `listed(labels) -> list[ContainerInfo]`, raising `RuntimeFailed` on a refusal, a Podman failure or a runner that doesn't answer. `build` and `add_slice` join it in step 5.
19. `RunningProcess`, a Protocol in `ports.py` naming what Orbit's callers use of a process (its streams, `wait`, `returncode`, signals), which `asyncio.subprocess.Process` satisfies. `Spawner.spawn` returns it, so step 7 can hand the runtimes a process running in a container without changing how they read it.
20. `RunnerClient` (`orbit.agent.external.runner_client`) implements `HabitatRuntime` over the socket. Leaving `spawn`'s block kills the command if it still runs, as `spawned` does on the host.

## Tests

21. A stand-in `podman` (`tests/fake_podman.py`), run as `python fake_podman.py SCENARIO.json …` as `tests/fake_claude.py` is, records every call's arguments and answers from its scenario.
22. Real-Podman tests carry a `podman` pytest marker and skip unless `ORBIT_PODMAN_TESTS=1` and `ORBIT_TEST_CONTAINER_HOST` are set. They reach the test Podman with `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"` (or `podman --remote --url …` where `podman-remote` isn't installed), never plain `CONTAINER_HOST`, with a `HOME` and `XDG_RUNTIME_DIR` of their own. They bind only under `$ORBIT_TEST_SCRATCH`, the same path for the tests and the test Podman, label what they start `orbit.test=<run id>`, remove it on every exit path, and the first of a run prunes what a crashed run left. They use no user namespace: spike S4 found that one needs the runner's outer container to unmask more than S1's options do.
23. A new `podman` job in `.github/workflows/ci.yml`, on `ubuntu-latest`, starts a rootless Podman service on a socket in the job's temp directory and runs the marked tests against it.

## Import contracts

24. Only `orbit.agent.external` and `orbit.cli` import `runner_wire`, `podman_runner`, `runner_server` and `runner_client`: a `forbidden` contract from `orbit.agent.application`, `orbit.agent.domain`, `orbit.protocol`, `orbit.tui`, `orbit.headless`, `orbit.client`, `orbit.web` and `orbit.execution`.

## How it will be built

1. Write this record.
2. Add `ContainerSpec`, `BindMount` and the runner's rules (`orbit.agent.domain.containers`, `orbit.agent.domain.runner_rules`: `check_spec`, `build_run_arguments`, `build_exec_arguments`).
3. Add `PodmanRunner` (`orbit.agent.external.podman_runner`), the stand-in `podman`, the real-Podman test harness and its CI job.
4. Add the wire (`runner_wire`), the socket server (`orbit.agent.external.runner_server`) and `orbit runner` (`orbit.cli.runner`), with the refusals over the socket and the `docs/habitats/` area.
5. Add `HabitatRuntime`, `RunningProcess`, `RuntimeFailed` and `RunnerClient`, the import contract, and mark this record done.

## Deferred

- User namespaces (`--uidmap`, spike S4's recommended mapping of the identity user to the checkout's owner) wait for steps 7 and 8, and for the owner to confirm that the runner's outer container can run them with its own pid and network namespaces (likely `--security-opt unmask=ALL`, untested).
- The gateway and the internal network: step 7. `build` and `add_slice`: step 5. `--test-socket` and `--test-scratch`: step 11.

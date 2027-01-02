---
type: concept
title: The runner
description: orbit runner, the one process holding Podman, packaged as the orbit-runner image, serving a narrow set of requests on a private Unix socket; its options, the wire, pods, run networks and the gateway, image builds, removing a workspace's images, the memory it can give containers (capacity, --memory-mb) and the agent slice's Dockerfile, the test Podman it gives checks alone (--test-socket, --test-scratch), the in-memory /tmp a check may ask for (tmp_mb), the registries drop-in it writes (configure_registries) and the registry logins its Podman reads (--auth-file), the exited frame's ending, telling a kill for memory by the container's memory.events, sampling a turn container's memory every 10 seconds and the memory_use request answering its peaks, the cpu_use request answering a container's CPU time from its cgroup's cpu.stat, every refusal, the socket's permissions, the orbit.runner label, the leftovers it removes as it starts, RunnerClient, the HabitatRuntime orbit serve reaches it through, and ContainerSpawner, which starts every command in a container through it.
covers:
  - src/orbit/cli/runner.py
  - src/orbit/agent/external/runner_wire.py
  - src/orbit/agent/external/runner_server.py
  - src/orbit/agent/external/runner_client.py
  - src/orbit/agent/external/container_spawner.py
  - src/orbit/agent/domain/runner_rules.py
  - src/orbit/agent/domain/cgroup_memory.py
  - src/orbit/agent/domain/cgroup_cpu.py
  - src/orbit/agent/domain/runner_auth.py
  - src/orbit/agent/external/real_paths.py
  - src/orbit/agent/external/podman_runner.py
  - src/orbit/agent/domain/containers.py
  - src/orbit/agent/domain/runner_memory.py
---

# The runner

Agents and checks run in containers. Only one small process holds Podman: `orbit runner`.
It accepts a narrow, allow-listed set of requests over a Unix socket and refuses anything else,
so a bug in the control plane can't start a privileged container. `orbit serve` reaches it through `RunnerClient` (see [The client](#the-client)), and the habitat
proof runs its steps in containers through it (see [Building a habitat](building.md)), as do a
task's verification, `run_check`, the recheck and named sets (see
[In the habitat](../verification/steps.md#in-the-habitat)), and every agent turn (see
[How a turn runs in a container](runs.md)).

```bash
orbit runner --socket /run/orbit/runner.sock --checkouts /srv/checkouts --homes /srv/homes
orbit runner --socket runner.sock --podman podman-remote --podman-url unix:///run/podman.sock
```

Once listening it prints `orbit runner listening on <socket>`, and serves until Ctrl+C, which
answers every open connection, closes them and removes the socket.

## Options

- `--socket PATH`, required: the Unix socket it serves on.
- `--checkouts DIR`, `--homes DIR`, `--mirrors DIR`, `--workspaces DIR`, `--contracts DIR`, each
  optional: the roots containers may bind from; a paired task's contract is bound from orbit's
  `<state>/contracts`, which `--contracts` names. Each is resolved to its real path; one that isn't
  a directory exits with status 2, `--checkouts <dir> isn't a directory.` A runner given none
  allows no binds.
- `--id ID`, default `local`: the runner's id, the value of the `orbit.runner` label on every
  container it starts, of letters, digits, `_` and `.`, starting with a letter or digit. One
  holding a `-`, which would let two runners' run networks share a name (see [The
  gateway](gateway.md#networks)), exits with status 2, `--id '<id>' isn't letters, digits, '_'
  and '.', …`.
- `--podman PROGRAM`, default `podman`, and `--podman-url URL`, which adds `--url URL` to every
  Podman call, and marks that Podman remote, so the runner refuses to change its registries
  (see [The wire](#the-wire)). Podman never gets orbit's `PODMAN_USERNS` or `CONTAINER_HOST`.
- `--auth-file PATH`, optional: registry logins for Podman. When it's a file holding something,
  every Podman call gets `REGISTRY_AUTH_FILE` set to PATH with its symlinks resolved, the file
  checked; an empty one, such as `/dev/null`, a directory or a missing path sets nothing
  (`has_logins`; see [Image registries](images.md#the-auth-file)). A file holding something that gives its group or
  others any permission, execute included, or under any directory of its real path, from `/` down, that they
  can write to without the sticky bit, or whose file or any such directory is owned by anyone
  but the runner's uid or root, exits with status 2, naming the path, the offending real path
  and what to do (`refuse_auth_file`, by `check_private_path` of
  [Secret files](../development/secret-files.md), given each step's `PathEntry` as `read_real_path` states them), and so
  does a path the
  runner can't stat for any reason but its not existing, naming the reason
  (`word_unreadable_auth_file`).
- `--owner-id N`, a non-negative number, default 0: the id that owns the runner's roots as its
  Podman sees them; mapped containers run their user as it (see [Mapped
  containers](#mapped-containers)). 0 for a runner whose root is the owner's user, as in the
  compose stack's runner container, in the default rootless namespace. A negative or non-numeric one exits
  with status 2.
- `--gateway-image REF`, optional: the image its gateway runs `orbit egress` from (see [The
  gateway](gateway.md)); without it, every `gateway` request is refused.
- `--run-subnets CIDR`, default `10.213.0.0/16`: the IPv4 pool its egress network and each
  workspace's run network take a /24 from. One that isn't an IPv4 CIDR, or holds fewer than two
  /24s, exits with status 2, `--run-subnets takes an IPv4 CIDR such as 10.213.0.0/16: …`.
- `--memory-mb N`, optional, a positive number: the memory, in MB, it answers a `capacity` with
  (see [The wire](#the-wire)), as for a runner reaching Podman on another machine. Without it,
  the runner reads its own: the smallest limit the `memory.max` of its cgroup v2 (the `0::`
  line of `/proc/self/cgroup` names the cgroup, under `/sys/fs/cgroup`) or of any cgroup above
  it, up to the root, sets, as a limit on an ancestor binds it too; else, where every one says
  `max` or can't be read, the machine's `MemTotal` from `/proc/meminfo`. One that isn't a positive number, such as
  `0`, exits with status 2.
- `--test-socket PATH` and `--test-scratch DIR`, optional, both or neither: a Podman for tests,
  its API socket and the scratch directory its tests share with it (see [The test
  Podman](#the-test-podman)). One alone exits with status 2, `--test-socket and --test-scratch
  go together: give both or neither.`; so does a socket's directory or a scratch that isn't a
  directory (`--test-socket's directory <dir> isn't a directory.`), and one that couldn't be
  bound at its own path, holding `,` or `:` or under `/proc`, `/sys` or `/dev` (`The test Podman
  can't be mounted into check containers: …`). Both are resolved to their real paths.

## The test Podman

A spec carries its `kind`, which orbit sets: `check` for a verification step's, a `run_check`'s,
a proof step's or an integration check's container, `turn` for an agent turn's, and `other`, the
default, for anything else; and its `test_access`, `none`, the default, or `test-podman`. Orbit
asks for `test-podman` on the check containers of a repository whose `.orbit/config.toml` sets
`[habitat] test_podman = true` (see [The habitat](../configuration/project-config.md#the-habitat)),
and never on a turn's. The runner gives a spec asking for it, in a `start` or a `start_pod`, the
socket's directory and the scratch as writable binds at their own paths, after the spec's own,
and the variables `ORBIT_TEST_CONTAINER_HOST=unix://<socket>`, `ORBIT_TEST_SCRATCH=<scratch>`,
`ORBIT_PODMAN_TESTS=1` and `ORBIT_PODMAN_USERNS_TESTS=1`, over any of the spec's by those names,
so the real-Podman tests run in the check that asks for them, Orbit's own "Container tests (real
Podman)" step (see [Real-Podman tests](../development/setup.md#real-podman-tests)). It refuses `test-podman` on a spec whose
`kind` isn't `check`, and from a runner given no `--test-socket`, so a coder's or reviewer's
container never sees the socket. The binds are the runner's own: a client still can't send a
bind outside the roots, and its `binds` are checked as before.

The test Podman sits outside the egress allow-list and is shared across tasks. Its service, the
development stack's `podman-test` (`deploy/compose.habitat-dev.yaml`), is on `edge` and pulls
images there, outside the gateway's proxy and any repository's `allowed_hosts`. The containers it
starts get no network unless they ask for one (its containers.conf drop-in sets `netns="none"`).
But a container that asks, with `--network bridge` or a network its caller creates, and a build's
`RUN` steps reach whatever `edge` does, the internet included. Since any code holding the socket
can ask, that's a default, not a bound. Every check of every task given `test-podman` shares the
one socket and the one scratch, so one task's check can see and change another's test containers
and files. So `test_podman` is for Orbit's own repository alone, whose real-Podman tests ask for
the networks they need by name.

## An in-memory /tmp

A check container's spec may carry `tmp_mb`, the size of an in-memory `/tmp`; the key is left out
of a spec without one, so a runner that doesn't know it still accepts every spec that doesn't use
it. The runner passes it to Podman as `--tmpfs /tmp:rw,exec,nosuid,nodev,mode=1777,size=<N>m`,
beside `--memory`, which it leaves as it is. `exec` is spelled out because Podman's tmpfs default
is `noexec`, and tests write and run scripts in `/tmp`. Files in it are memory, so they count
towards the container's memory limit, which is why the size must be below it. Only a container
whose `kind` is `check` may have one, in a `start` or a `start_pod`; a turn's never does.
A project sets it with `[habitat] check_tmp_mb` (see
[The habitat](../configuration/project-config.md#the-habitat)); without it, every container
starts without one.

## Packaging

`deploy/Containerfile`'s `orbit-runner` target packages the runner (see
[Hosting in a container](../serving/container.md)): Podman's own image,
`quay.io/podman/stable:v5.6`, with orbit's bundle and `orbit` launcher. Spike S1's findings are
baked in: a containers.conf drop-in turns the image's shared namespaces and disabled cgroups back
into isolation, or `--memory` and `--pids-limit` would be accepted and not applied, and its
entrypoint, `/usr/local/bin/orbit-runner-start`, refuses to start when its `/proc/self/uid_map`
(or the file `ORBIT_RUNNER_UID_MAP` names) is the identity map, `0 0 4294967295`, of a rootful
container (see [Rootless only](../serving/podman.md#rootless-only)), then moves the container's processes out of its
cgroup's root and enables the cpu, memory and pids controllers before it execs `orbit runner`
with the container's command, so the options above follow the image name. Podman's storage,
`/var/lib/containers`, is a volume. It runs as root inside, which is the host's user when the
container runs in the default rootless namespace.

```bash
podman build -f deploy/Containerfile --target orbit-runner -t localhost/orbit-runner:latest .
```

## The socket

The socket file is created with mode 0600, so only the runner's user can connect. A stale socket
left at the path, one nothing listens on, is replaced. A socket another runner still listens on
is left alone, and so are that runner's containers: the runner exits with status 2, `Can't listen
on <socket>: another runner is listening on it`, before removing any leftovers. Anything else
there, such as a regular file, is left alone too and the runner exits with status 2: `Can't
listen on <socket>: it exists and isn't a socket`. The socket is removed when the runner stops.

## Leftovers

Before it serves its first request, the runner removes every pod and then every container
carrying its own `orbit.runner=<id>` label, its gateway among them, with their anonymous volumes,
so a runner that crashed leaves nothing
behind for the next one with its id; its networks stay, and are reused. If Podman fails then, it exits with status 2: `Can't remove the runner's leftover
containers: <Podman's message>`.

## The wire

One connection carries one request. Every line is one JSON object of at most 1 MiB, its newline
left out; byte chunks are base64. The request is the first line, chosen by its `request` field:

- `start`: `image`, `user`, `binds` (each `{source, target, mode}`, mode `read-only`, `writable`
  or `overlay`), `env`, `network` (`none`, or `{"workspace_id": …}`, that workspace's run
  network alone, `--network orbit-run-<runner id>-<workspace id>`, with no capability added;
  see [The gateway](gateway.md#networks); never Podman's default network, which only a `build`
  may name), `memory_mb` (passed to Podman as `--memory <n>m --memory-swap <2n>m`, so the
  container may swap as much again as its limit, Podman's own default; neither when it's
  `null`), `labels` and
  `identity` (`image`, the default, or `mapped`; see [Mapped containers](#mapped-containers)),
  `home_files` (see [Home files](#home-files)), `kind` and `test_access` (see [The test
  Podman](#the-test-podman)), and `tmp_mb` (see [An in-memory /tmp](#an-in-memory-tmp)).
  Answered `{"frame": "started",
  "container_id": …, "address": …}` once the home files are written, `address` the container's
  address on its workspace's run network, read with `podman inspect --format '{{(index
  .NetworkSettings.Networks "orbit-run-<runner id>-<workspace id>").IPAddress}}'`, or `null` on
  any other network; a failed read removes the container and fails the request.
- `exec`: `container_id`, `command`, `cwd`, `env` and `memory_watch`, `"watched"` or
  `"unwatched"`, the default, which is left off the request, so a runner a version older reads it,
  and a request without it reads as `"unwatched"`. A `"watched"` request is answered first with
  `{"frame": "watching"}` once the command has started, and the client waits for that frame before
  handing the process on. A runner a version older has no `memory_watch` and refuses a watched
  request with `memory_watch: Extra inputs are not permitted`, which `runner_wire`'s
  `is_refused_for_memory_watch` tells apart from every other refusal; the client then sends the
  exec again unwatched on a new connection, so the command runs and only its memory ending is
  lost, its `exited` frame reading as `"exited"`. Any other refusal fails the spawn with its
  reason, unretried. The connection stays open for the session:
  the client sends `stdin` (`data`), `close_stdin` and `signal` (`number`) frames, and the runner
  sends `stdout` and `stderr` frames (`data`) and finally `{"frame": "exited", "status": …}`. A
  signal reaches the command, not the container, and only the six the runner forwards are
  taken: 1 (HUP), 2 (INT), 3 (QUIT), 10 (USR1), 12 (USR2) and 15 (TERM), `runner_rules`'
  `FORWARDED_SIGNALS`. Any other, such as 19 (STOP) or 9 (KILL), would act on the runner's relay
  rather than the command, so it's refused like any bad frame, which ends the session and kills
  the command. Closing the connection kills the command. The `exited` frame says how the
  command ended in `ending`: `"killed_for_memory"` when the command, its `memory_watch`
  `"watched"`, was killed with SIGKILL as the container's memory ran out, else `"exited"`, always
  so for an unwatched command, which is left off the frame, so a runner or client a version older
  reads it, and a frame without it reads as `"exited"`; `status` keeps its meaning either way,
  137 for a command killed for memory as for one killed with SIGKILL. See
  [A kill for memory](#a-kill-for-memory).
- `stop`: `container_id`, removing the container with `podman rm --force --volumes`, so the
  anonymous volumes its image declares (`VOLUME`) go with it; a named volume mounted into it
  stays. Answered `{"frame": "done"}`.
- `start_pod`: `specs`, each a `start`'s fields but `request`, and `labels`. See [Pods](#pods).
  Answered `{"frame": "started_pod", "pod_id": …, "container_ids": [...]}`, the containers in
  the order of `specs`.
- `stop_pod`: `pod_id`, removing the pod and its containers with `podman pod rm --force`, which
  removes its containers' anonymous volumes too, never a named one.
  Answered `{"frame": "done"}`.
- `list`: `labels`. Answered `{"frame": "containers", "containers": [...]}`, each with `id`,
  `image`, `labels` and `state`; a pod's infra container, which carries the pod's labels, is
  left out.
- `processes`: `container_id` and `parents`, `"listed"` or `"unlisted"`, the default, which is
  left off the request, so a runner a version older reads it, and a request without it reads as
  `"unlisted"`. Answered `{"frame": "processes", "processes": [...]}`, every
  process in the container, each with `pid`, `start_ticks`, the clock ticks since boot it
  started at, `command`, its command line of at most 1024 characters, and, only when the request
  is `"listed"`, `parent_pid`, its parent's pid, the fourth field of its stat line, by pid; so an
  unlisted request's frame carries no `parent_pid`, and a client a version older, whose
  processes have none, reads it. Check reuse compares pids and start
  times alone to tell the processes an agent left running, and follows parent pids only to leave
  out those under a process Orbit started for the turn
  (see [Reused steps](../verification/steps.md#reused-steps)), so the client always asks for
  them. A runner a version older has no `parents` and refuses a listed request with
  `processes.parents: Extra inputs are not permitted`, which `runner_wire`'s
  `is_refused_for_parents` tells apart from every other refusal; the client then asks again
  without `parents` on a new connection, and reads that runner's processes as having no known
  parent. Any other refusal fails the listing with its reason, unretried. The runner reads them with
  `podman exec <id> /bin/sh -c <script>`, `runner_rules`' `LIST_PROCESSES`, which prints, for
  each process but its own shell, a record of three lines: its pid, taken from its `/proc` path
  with the shell's builtins, its `/proc/<pid>/stat` line, read with the builtins too, and its
  `/proc/<pid>/cmdline`, cut to its first 1024 bytes (`MAX_COMMAND_LINE_BYTES`) by `head -c` inside
  the container, so an agent's processes with huge argument lists can't swell the listing, and
  the NUL-separated arguments turned into spaces by `tr` (newlines too, so the command line
  stays one line). `head` and `tr` are the only outside programs it runs, and it runs them as
  `command -p head` and `command -p tr`, from the system's default path rather than a `PATH` an
  agent may have put its own ahead on; `sh` is named by its full path for the same reason. The
  runner decodes the output replacing bytes that aren't UTF-8, as a cut through a character
  leaves, and the parser cuts the command to 1024 characters (`MAX_COMMAND_CHARACTERS`) again. A process gone
  mid-listing is left out, and one whose command line can't be read gets an empty one. The
  command is that command line, or, when it's empty, as for a kernel thread or a zombie, the
  stat line's command name. An answer without `command`, from an older runner, reads as an
  empty one, and one without `parent_pid` as a process whose parent isn't known; a listed
  request's process whose parent isn't known is left off the frame likewise. Unlike `podman top`'s elapsed time, the stat line's start time is the same from
  one listing to the next, and the script needs only the `sh` the runner already runs commands
  under, Debian's `dash` and Wolfi's busybox `ash` alike; its tests run it once under each, the
  busybox case only where `busybox` is on `PATH`, with a hostile `head` and `tr` first on `PATH`
  and children whose command lines hold a newline or run past the cut, and test what a hostile
  `tr`'s forged output would do against the parser alone. A
  listing that isn't whole records of three lines, a record whose first line isn't a pid, or one
  whose stat line isn't a stat line of that pid, as a process whose name holds a newline would
  print, or two records of one pid, fails the request rather than leave a process out, as does
  a container that has stopped. A stat line that fails names its own reason: no `)` closing its
  name, too few fields to reach its start time, field 22, a process id or start time that isn't
  a whole number in bounds, or another process's pid. So a forged command line can garble only its own record's
  command, and never hide a process or change another process's command without failing the
  listing. It can still add a record of a pid no process has, which only makes check reuse find
  a stray and refuse.
- `prune`: `labels`, removing every one of the runner's pods carrying them, with their
  containers, and then every one of its containers carrying them; pods go first, as a pod's
  infra container carries its labels and goes only with it. A pod's labels are its own, apart
  from its containers', so a container carrying them may sit in a pod that doesn't: the
  runner's pods holding such a container go too, with `podman pod rm --force`, so neither the
  pod nor its infra container (nor a mapped pod's user namespace) is left behind, and the
  containers in no removed pod then go with `podman rm --force --volumes`, each removal taking the
  containers' anonymous volumes with them. Other runners' pods are never
  removed. Answered `{"frame": "done"}`.
- `build`: `context` (a directory), `dockerfile` (a path relative to it), `target` (a stage, or
  `null`), `labels`, `network` (`"open"`, the default, `"none"` or `{"workspace_id": …}`, a
  workspace's run network, as `start` takes it) and `build_args` (variables by name). The runner
  runs `podman build --file <context>/<dockerfile> [--target <target>] --label orbit.runner=<id>
  --label … [--network orbit-run-<id>-<workspace>] [--build-arg NAME=value …] --iidfile <file>
  <context>`, from the real paths it checked, its id file in a temporary directory of its own;
  on a run network it first asks Podman for its gateway's address there and adds `--add-host
  orbit-gateway-<id>:<address>` after `build`, as the network's DNS doesn't answer a build's
  steps, so they reach the proxy by the name its variables give (none when the gateway isn't
  there);
  refusing a build argument whose name isn't an environment variable's
  (`[A-Za-z_][A-Za-z0-9_]*`) or a run network whose workspace id names none; never
  `--privileged`, `--security-opt`, `--volume` or `--secret`. Orbit builds a habitat on its
  workspace's run network with the proxy's variables, and the mirrors' in `mirrors-only`, as
  build arguments (see [Network modes](network.md#through-the-proxy)). The
  build's output comes as `stdout` and `stderr` frames as Podman prints it, then `{"frame":
  "built", "image_id": …}`, the bare id without `sha256:`. A build that meets a store race is
  run again (see [Store races](#store-races)).
- `add_slice`: `habitat_image`, `tools_image` and `labels`. The runner writes the agent slice's
  Dockerfile (see [The agent slice](#the-agent-slice)) in a temporary directory of its own, not
  under its roots and removed afterwards, and builds it as `build` does, streaming its output
  and answering `built`.
- `remove_images`: `workspace_id` and `keep`, a list of image ids. The runner lists every one of
  its images of that workspace, the steps of their builds included (`podman images --all
  --format json --filter label=orbit.workspace=<workspace_id> --filter label=orbit.runner=<id>`),
  keeps again only those carrying both labels, as it does for containers, and removes each whose
  id, compared without `sha256:`, is neither in `keep` nor that of an image a kept one is built
  on, following each listed image's `ParentId`, each before every listed image it was built on,
  so a slice goes before its build's steps and the habitat image, and newest first among images
  that order leaves alone, with `podman rmi`, never `--force`. Podman's `Created` is whole
  seconds, and a build's steps often share a second with the image built on them, so the time
  alone can't order them. Every image the runner builds is
  untagged, and so are its build's steps, and `podman rmi` also removes, by itself, each untagged
  image the removed one was built on that's left with no other image built on it; that takes the
  steps of a habitat's build, which carry no label, with it. An image built on a kept one, such
  as the slice of a kept habitat or a step of its build, is removed with `--no-prune`, so the
  kept habitat stays. An image a container uses Podman leaves in place, exiting 2, and the
  runner passes it over; one already gone, as one an earlier removal took with it is, Podman
  says is `image not known`, exiting 1, and the runner counts it as removed; any other failure
  fails the request at that image. Answered `{"frame": "removed", "image_ids": […]}`, the ids it
  removed, the steps of a slice's build, which carry the habitat's labels, among them.

- `remove_network`: `workspace_id`. The runner lists the containers on that workspace's run
  network, disconnects its own gateway from it, and removes it, unless another container is on
  it, counting one already gone as removed (see [The gateway](gateway.md#networks)). Answered
  `{"frame": "done"}`.
- `gateway`: `upstream_host`, `upstream_port` (1 to 65535), `workspace_id`, `allowed`, what
  that workspace's runs may reach through the gateway's proxy (`"open"` or a list of host
  names), `mirrors`, those of its hosts the proxy may reach at a private address too (none when
  left out), and `report_token`, the token the proxy reports refusals with (empty for none). The
  runner lists its gateway (`podman ps --all`, filtered to its gateway's labels), and when that
  runs relaying to the upstream on the workspace's run network, its allow file already holding
  the request's list, answers straight away, waiting on no other request. Otherwise, one request
  at a time and having listed the gateway again, it lists every network (`podman network ls
  --format json`), creates its egress network and the workspace's run network if they're
  missing, on subnets from its pool, and starts its gateway, connects it to the run network, or
  restarts it when it's stopped or relays elsewhere, then writes the gateway's allow file when
  what it holds changed or the gateway started (see [The gateway](gateway.md#the-allow-file)). Answered `{"frame":
  "gateway", "url": "http://orbit-gateway-<id>:8080/mcp"}`.
- `capacity`, with no fields: the memory, in MB, the runner can give containers, `--memory-mb`
  when given, else what its cgroup or the machine says (see [Options](#options)), read off the
  loop by `orbit.agent.external.meminfo`'s `read_memory_capacity` through
  `orbit.agent.domain.runner_memory`'s parsers. Answered `{"frame": "capacity", "memory_mb":
  N}`, N at least 1, or `failed` when neither file can be read. The gate on containers' memory
  limits asks it at the first hold, and again at each later hold while it couldn't be read,
  every container passing meanwhile (see [Taking turns](../tasks/taking-turns.md#containers-memory-limits)).
- `memory_use`: `container_id`: the highest memory use sampled in that turn container, sampled
  once more first (see [A turn's memory use](#a-turns-memory-use)). Answered `{"frame":
  "memory_use", "highest_anon_bytes": A, "highest_swap_bytes": S, "times_at_limit": N}`, each
  from 0 to 2⁶³ − 1; a container the runner doesn't sample, as one that isn't a turn's or is
  gone, answers zeros, and a sample that can't be read keeps the ones before, so it never fails.
- `cpu_use`: `container_id`: the CPU time that container has used since it started (see
  [A container's CPU use](#a-containers-cpu-use)). Answered `{"frame": "cpu_use", "usage_usec":
  U}`, U from 0 to 10¹⁸ − 1 microseconds; refused for a container that isn't the runner's, and
  `failed` when Podman fails, as for a container gone or one without a `cpu.stat`, or when what it
  prints isn't one. Only a client that reads CPU use asks it, so a client a version older never
  sees the frame; a runner a version older refuses the request, as it knows no `cpu_use`, and the
  client's read then fails.
- `configure_registries`: `mirrors`, each public registry's mirrors in order (`{"docker.io":
  ["mirror.example.com/docker"]}`), and `blocked`, the registries to block, in order, both empty
  by default. The runner checks every registry and mirror is `host[:port][/path]` without a
  scheme, as `[images]` requires (`orbit.agent.domain.registries_conf`'s `check_registry_plan`),
  and refuses the first that isn't, naming it, writing nothing. It renders the drop-in itself,
  `render_registry_plan`, so only `location`, `[[registry.mirror]]` locations and `blocked` can
  reach the file, never `insecure`, `[aliases]`, a `prefix` rewrite or credential helpers. It
  writes it, whole, through a temporary file beside it, readable by all, to its own Podman's
  `/etc/containers/registries.conf.d/90-orbit.conf`, making the directory if it's missing, and
  answers `done`, or `failed`, `Can't write <path>: …`. A runner given `--podman-url` refuses it:
  `This runner reaches a remote Podman and can't change its registries.` `orbit serve` sends it
  as it starts (see [Image registries](images.md)).

Images carry the `orbit.runner=<id>` label too; the runner removes only those carrying it, and
only through `remove_images`.

Every request gets exactly one outcome: its answer, `{"frame": "refused", "reason": …}` naming
why, or `{"frame": "failed", "message": …}` carrying Podman's message (or saying the runner
failed, or `the runner is stopping` for a connection still open when it stops). A failed build's
message, worded by `runner_rules`' `word_build_failure`, is `podman build exited with <status>: `
and the last 20 lines of its stderr, or of its stdout when its stderr is empty. One connection's failure never stops the runner.

### Store races

Podman's builds and removals share one image store, and a `podman build` reading it for a cached
layer while another process removes an image, as a `remove_images` for another workspace does,
can fail on the layer that went: `podman build exited with 125: Error: checking if cached image
exists from a previous build: getting top layer info: layer not known`. The build itself is
sound, so the runner runs it again, for a `build` and an `add_slice` alike, 3 times in all at
most (`BUILD_ATTEMPTS`). `runner_rules`' `can_retry_build` tells such a failure: Podman exited
with 125, its status for an error of its own, and a line of its stderr opening `Error:` holds one
of `STORE_RACE_MARKERS`, today `layer not known`. Every other failure fails the request at once,
as does the last attempt's, with that attempt's message.

Each attempt's output comes as `stdout` and `stderr` frames as any build's does, a failed
attempt's included, and before each further attempt the runner sends a `stderr` line of its own,
worded by `word_build_retry`: `orbit: an image was removed while podman build read its layers;
building again, attempt 2 of 3`. It then waits before that attempt, so a removal still going has
time to finish: 2 seconds after the first failed attempt and 4 after the second
(`find_build_retry_wait`, `BUILD_RETRY_WAIT` times the attempts that failed), through the `Sleep`
`PodmanRunner` is given. Each attempt writes its image id to a file of its own, so the id
answered is the one the attempt that succeeded wrote.

## A kill for memory

The runner tells a kill for memory from any other exit by the command exiting with SIGKILL's
status, 137 (`SIGKILLED_STATUS`, 128 + SIGKILL, as the relay and `podman exec` report it), while
the container's cgroup `memory.events` `oom_kill` count rose (`PodmanRunner.watch_exec`). It
watches only an `exec` whose `memory_watch` is `"watched"`, which only the agent launchers ask for,
through `SpawnOptions.memory_watch` (`cli_turns.started`), as only they read a process's `ending`;
every other `exec`, such as a check's step, an integration service or its readiness probe, runs
with `PodmanRunner.exec` alone, sparing the two reads, each a Podman process, and ends
`"exited"`. The
count covers every process in the container, so a rise alone could be another process's, such
as a coder's `pytest` killed while Claude Code lived on and later failed for its own reasons. Once
the container is found to be its own, it reads the file before it starts the command and again
once the command has exited, each time with `podman exec <id> /bin/sh -c …`, which prints
`/sys/fs/cgroup/memory.events` as the container sees it (`build_memory_events_arguments`, in
`runner_rules`): a container has a cgroup namespace of its own, so that is its own cgroup's file,
and the read works the same for a remote Podman, whose host's `/sys/fs/cgroup` the runner can't
see. `parse_memory_events` (in `orbit.agent.domain.cgroup_memory`) reads the counts, a missing
or malformed line counting 0, and `tell_ending` decides the ending from the two readings and the
command's exit status: a rising `oom_kill` with the status 137 is `"killed_for_memory"`, and an
equal one, or any other status, `"exited"`. A read that fails, as in an
image without `/bin/sh` or a container already gone, counts as `"exited"` and adds an
`orbit.habitat.memory_events_unread` event to the span current, its `error` Podman's; it never
fails the exit, and a first read that failed skips the second.

## A turn's memory use

A container started with the kind `turn` (see [The test Podman](#the-test-podman)) has its memory sampled
while it lives: `PodmanRunner.start` starts a task of the runner's own, one per container in a
`KeyedJobs` with no current span, that every `MEMORY_SAMPLE_INTERVAL` (10 seconds), through the
sleep the runner is given, prints three files of the container's own cgroup with one
`podman exec <id> /bin/sh -c …` (`build_memory_sample_arguments`, in `runner_rules`), each under a
line `== <path>`, a file missing printing nothing: `memory.stat`, whose `anon` line is the
anonymous memory its processes hold (`parse_memory_stat`), `memory.swap.current`, the swap in use
(`parse_swap_current`), and `memory.events`, whose `max` count is how often it hit its limit.
`parse_memory_sample` reads them, a missing or malformed figure counting 0, and
`fold_memory_sample` keeps the highest `anon` and swap and the most `max` events of the samples so
far, a `MemoryPeaks` (all in `orbit.agent.domain.cgroup_memory`). `memory.peak` isn't read, as it
counts cached files the kernel can drop. A sample that fails sends the task to list the
container as `_check_own` does: when it's no longer listed as the runner's, as when it was removed
by hand or Podman's store was reset, the task ends and forgets its peaks; when it's still listed,
or the listing fails too, the failure was passing, and the task keeps the peaks and samples again
on its next round. A `memory_use` request samples once more and answers the peaks, or the ones
before when that sample fails. Removing the container, by a `stop` or a `prune`, stops its task
and forgets its peaks, and so does a `stop` that fails because the container is already gone: one
refused as not the runner's, or whose removal fails and whose container is then no longer listed.
So the runner keeps samples only of the containers that exist, and stopping serving stops every
task.

## A container's CPU use

A `cpu_use` request lists the container as `_check_own` does, then prints
`/sys/fs/cgroup/cpu.stat` as the container sees it, its own cgroup's file, with one
`podman exec <id> /bin/sh -c …` of shell builtins (`build_cpu_stat_arguments`, in
`runner_rules`), as `memory.events` is read, so it works the same for a remote Podman.
`parse_cpu_stat` (in `orbit.agent.domain.cgroup_cpu`) takes its one `usage_usec` line, the
microseconds of CPU the cgroup's processes have used, as a `timedelta`; unlike the memory files,
a missing, repeated or malformed line, a negative or fractional value or one past 18 digits is a
failure, never 0, as the file is read inside a container an agent may have worked in. A cgroup
without the cpu controller, as under cgroup v1, has no `cpu.stat`, and the read fails. The runner
keeps nothing: each request is one listing and one read. Orbit reads a check step's container as
the step starts and once it has ended, and a turn's as each turn starts and finishes, and
records the difference on their spans (see [Agent spans](../telemetry/agent-spans.md)).

## Pods

A `start_pod` starts up to four containers that reach each other on `localhost` and nothing
else, as a paired task's integration does (see
[decision 14](../plans/00086-feature-paired-tasks.md)). The runner creates the pod with
`podman pod create --network none --label orbit.runner=<id> --label …`, the request's labels,
and then starts each spec in it, in order, as `start` starts one (its labels, user, variables,
binds, memory limit and home files) but with `--pod <pod id>` and no network argument of its own, the
pod's network namespace being the one its containers share (`runner_rules`'
`build_start_arguments` for a `PodStart` and a `PodMemberStart`). Mapped containers share the pod's
user namespace, so the pod itself takes the id maps (`pod create --uidmap … --gidmap …`) and its
containers only `--user 1000:1000`, as Podman lets no container joining a pod bring maps of its
own. If any step fails, the runner removes the pod with what it started (`podman pod rm
--force`) and fails the request. `exec`, `processes` and `stop` work on a pod's containers as on
any of the runner's.

## Mapped containers

A spec's `identity` (`ContainerSpec.identity`) says whom its container runs as. With `image`,
the default, it runs as the spec's `user`, with no id maps, as every spec did before. With
`mapped`, it runs as `--user 1000:1000` in a user namespace of its own, the spec's `user` left
aside, so files it writes in a writable bind belong to whoever owns the runner's roots and a
compromised command isn't root on them. Its maps are the runner's to choose, from its
`--owner-id`: a request can't carry any, so `uidmap`, `gidmap` or `userns` in a `start` is
refused as an unknown field, and `--userns` is never given. For an owner of 0 they are:

```
--uidmap 0:1:1000 --uidmap 1000:0:1 --uidmap 1001:1001:64536
--gidmap 0:1:1000 --gidmap 1000:0:1 --gidmap 1001:1001:64536
```

`runner_rules`' `build_id_maps` computes them for any owner: container id 1000 maps to the
owner, and every other container id up to 65536, in order, to the ids from 1 up to 65536 that
aren't the owner, so no id is mapped twice on either side and no other one to the runner's
root. An owner among those ids takes one of them, so the last container id, 65536, goes
unmapped; for an owner of 1001 the maps are `0:1:1000`, `1000:1001:1` and `1001:1002:64535`.

## Home files

A spec's `home_files` (`ContainerSpec.home_files`, a `start`'s `home_files`) maps paths relative
to the home of the container's user to the text written there, such as
`{".claude/settings.json": "{}"}`; none by default. Once the container is started, and before
the runner answers `started`, it writes each one with `podman exec --interactive <id> sh -c
<script> <path>`, the text on stdin: the script, `runner_rules`' `WRITE_HOME_FILE`, runs as the
container's user (the mapped user for a mapped spec), so the files are that user's, goes to
`$HOME`, makes the directories the path lies in and writes the file, all owner-only, as a home
file may hold an agent's token. Nothing is copied from the runner's own disk. A file that can't
be written fails the `start` with Podman's message, `podman exec exited with <status>: …`, and
the container is removed first.

Binds into a mapped container's home, such as a role's conversations at `~/.claude/projects`
or a login at `~/.local/share/kiro-cli/data.sqlite3`, need their parent directories, and when
the image has none the OCI runtime (crun, runc) makes them itself, owned by the container's
root, mode 0755: the mapped user could then write no home file beside them, such as
`~/.claude/settings.json`.
So before the home files, for a mapped spec with binds, the runner runs `podman exec --user 0:0
<id> sh -c <script> 1000 1000 <targets…>` (`runner_rules`' `build_owner_arguments` and
`OWN_BIND_PARENTS`): walking up from each bind target's parent, it gives the mapped user the
directories owned by root below the first that isn't, when that one is the user's, such as its
home (`~/.claude`; `~/.local`, `~/.local/share` and `~/.local/share/kiro-cli`). It never changes
a bind target itself, `/`, or a directory under none of the user's, such as `/work`'s parent or
`/home`, and changes a symlink itself rather than what it names. Failing, it fails the `start`
as a home file does, the container removed first. An image spec runs as before: its user is
the image's, and root, as a spec's user usually is, can write anywhere.

A path that is empty, absolute, has a `..` component or a NUL, or ends in a directory (`a/`,
`a/.`) is refused before anything starts, and so are home files holding more than 512 KiB
(`MAX_HOME_FILES_BYTES`, counted in UTF-8 bytes) together, which keeps a `start` well under the
wire's 1 MiB line. Orbit uses them to give each agent's container the runtime files it writes
fresh every turn (see [An identity's runtime state](identity.md#home-files)).

## The agent slice

`add_slice` builds this Dockerfile, `runner_rules`' `build_slice_dockerfile`, over the habitat
image:

```dockerfile
FROM <habitat_image>
COPY --from=<tools_image> /opt/orbit-tools/bin/ /opt/orbit-tools/bin/
ENV PATH=/opt/orbit-tools/bin:$PATH
RUN set -e; entry() { if command -v getent >/dev/null 2>&1; then getent passwd 1000; else grep '^[^:]*:[^:]*:1000:' /etc/passwd; fi; }; if ! entry >/dev/null; then useradd --create-home --uid 1000 --user-group orbit-agent 2>/dev/null || useradd --create-home --uid 1000 --gid 1000 orbit-agent 2>/dev/null || adduser -D -u 1000 orbit-agent 2>/dev/null || echo 'orbit-agent:x:1000:1000::/home/orbit-agent:/bin/sh' >> /etc/passwd; fi; home=$(entry | head -n 1 | cut -d: -f6); mkdir -p "${home:-/home/orbit-agent}"; chown 1000:1000 "${home:-/home/orbit-agent}"
```

The `RUN` line makes sure a user with uid 1000 and a home it owns exists: an image that already
has one, as many dev images do, keeps it, and otherwise `orbit-agent` is added with Debian's
`useradd`, BusyBox's `adduser` (Wolfi, Alpine) or, with neither, a line of `/etc/passwd`; users
are read with `getent`, or from `/etc/passwd` where there's none. The image's default user is
kept: before building, the runner reads it (`podman image inspect --format {{.Config.User}}`),
and when it isn't empty (root) the Dockerfile wraps the `RUN` line in `USER root` and `USER
<that user>`. A default user that's more than a name or id and a group fails the request
before anything is built, with `runner_rules`' `check_image_user` reason: `the image '<habitat_image>'
has the user '<user>', more than a name or id and a group`.

## Refusals

Each refusal's reason names the field or value at fault:

- a line that isn't JSON, isn't an object, names an unknown `request`, or is longer than 1 MiB;
- a field the request doesn't know, such as `privileged`, `cap_add` or `devices`: every model is
  closed, so there is no field through which a flag could reach Podman. A bind, a run network
  and a listed container are the frozen dataclasses `BindMount`, `RunNetwork` and
  `ContainerInfo`, which the closed models hold to the same refusals of an unknown or missing
  key and a wrong type;
- a `network` other than `none` or a workspace's run network (a `build` may also name `open`),
  `host` and any network's name included; a run network whose workspace id isn't one word of letters, digits and `_.-`
  starting with a letter or digit, or whose runner's id holds a `-` or isn't one word of
  letters, digits and `_.`; a value of the wrong type, NaN or infinity;
- any bind at all when the runner was given no roots, with its own reason;
- a bind whose source has no known real path, or isn't an absolute, normal path (one with a `.`
  or `..` part), or holds `,` or `:`, itself or with symlinks resolved, or, with symlinks
  resolved, isn't one of the roots or inside one;
- a bind whose target isn't an absolute, normal path (one with a `.` or `..` part), holds `,` or
  `:`, or is `/`, `/proc`, `/sys`, `/dev` or under them;
- an image or user that could be read as an option, an empty image, a variable name that isn't
  `[A-Za-z_][A-Za-z0-9_]*` (in a `start` or an `exec`), or a memory limit that isn't positive;
- a home file whose path is empty, absolute, has a `..` component or a NUL, or ends in a
  directory, or home files holding more than 512 KiB together;
- a label name, in a `start`, `start_pod`, `list` or `prune`, that is `orbit.runner`, the
  runner's own, or is empty or holds `=`;
- a spec asking for `test_access` `test-podman` whose `kind` isn't `check` (`only a check's
  container may reach the test Podman, not a turn's`), or when the runner was given no test
  Podman (`the runner has no test Podman (--test-socket and --test-scratch)`), in a `start` or a
  `start_pod`;
- a spec with a `tmp_mb` whose `kind` isn't `check` (`only a check's container may have an
  in-memory /tmp, not a turn's`), that isn't positive (`the in-memory /tmp of 0 MB isn't
  positive`), or, when the spec has a memory limit, that isn't below it (`the in-memory /tmp of
  4096 MB isn't below the memory limit of 4096 MB`), in a `start` or a `start_pod`;
- a `start_pod` with no specs or more than four, a spec whose `network` isn't `none`, the pod's
  being none, specs some mapped and some not, as they share the pod's user namespace, or a spec
  `start` would refuse, for the same reason; nothing reaches Podman then;
- a `remove_images` with an empty `workspace_id`;
- an `exec` with an empty command or a working directory that isn't an absolute, normal path;
- a `build` when the runner was given no roots; a `context` that isn't an absolute, normal path,
  or, with symlinks resolved, isn't one of the roots or inside one, so no image is ever built from
  a context outside them; a `dockerfile` that's empty, absolute or has a `..` part, or, with
  symlinks resolved, isn't inside the context; a `target` that's empty or could be read as an
  option; a label named `orbit.runner`, empty or holding `=`;
- an `add_slice` whose `habitat_image` or `tools_image` could be read as an option or isn't one
  word of letters, digits and `._/:@-` (so it can't add a line to the Dockerfile), or a label as
  for a `build`;
- a `gateway` when the runner was given no `--gateway-image` (or one that's empty or starts with
  `-`), when its id or the workspace id isn't such a word, its upstream host neither a host name
  nor an IP address, or its port outside 1 to 65535, when `allowed` lists what isn't a host
  name, when its pool has no /24 left, or when a network with other labels holds the name of its
  egress or run network;
- a `remove_network` when the runner's id or the workspace id isn't such a word;
- a `configure_registries` naming a registry or mirror that isn't `host[:port][/path]` without
  a scheme, or when the runner reaches a remote Podman (`--podman-url`);
- a `container_id` that isn't one of the runner's own containers, carrying its `orbit.runner`
  label. Before an `exec`, `stop` or `processes` the runner asks Podman for that one container
  (`podman ps --all --format json --filter id=<container_id> --filter
  label=orbit.runner=<id>`, `runner_rules`' `build_own_arguments`), so the check costs the same
  however many containers there are, and takes it only when a listed id is exactly
  `container_id`, as Podman's id filter also lists every container whose id begins with it;
- a `pod_id` that isn't one of the runner's own pods, checked the same way with `podman pod ps
  --format json --filter id=<pod_id> --filter label=orbit.runner=<id>`;
- during an `exec`, a frame that isn't one of the client's, or a well-formed `signal` frame for
  a signal not in `FORWARDED_SIGNALS`, either of which also kills the command.

## The client

`orbit serve`'s side reaches the runner through the `HabitatRuntime` port (in
`orbit.agent.application.ports`): `start(spec)` returns the container, a `StartedContainer` of
its id and its address on its workspace's run network, if it's on one, `spawn(container_id,
command, cwd, env)` runs a command in it, `stop(container_id)` removes it, `list_processes(container_id)`
lists every process in it, each a `ProcessIdentity` of pid, start time and command, told apart
by pid and start time alone, `list_containers(labels)`
returns the runner's containers carrying those labels, each a `ContainerInfo`, and
`prune(labels)` removes them, the pods carrying them and the runner's pods holding them, a
`prune` request.
`start_pod(specs, labels)` returns the pod, a `StartedPod` of its id and its containers' ids in
the order of `specs`, and `stop_pod(pod_id)` removes it with its containers. `build(spec,
on_line)`, `spec` a `BuildSpec` (`context`, `dockerfile`, `target`, `labels`), and
`add_slice(habitat_image, tools_image, labels, on_line)` return the built image's id, calling
`on_line` with each line of the build's output as it comes, stdout's and stderr's apart, a line
longer than the client's `limit` in pieces of that length. `remove_images(workspace_id, keep)`
removes the runtime's images of that workspace but those kept, and returns the ids removed.
`remove_network(workspace_id)` removes that workspace's run network, as a purge asks.
`find_capacity()` returns the memory the runtime can give containers, a `Memory` made from the
MB a `capacity` request answers. `read_memory_use(container_id)` returns a turn container's `MemoryPeaks`, a
`memory_use` request; a turn reads it just before its container is removed (see
[How a turn runs in a container](runs.md#the-memory-a-turn-used)). `read_cpu_use(container_id)`
returns the CPU time a container has used, a `timedelta` from a `cpu_use` request, raising
`RuntimeFailed` when the runner refuses or fails it. `configure_registries(plan)` makes `plan`, a
`RegistryPlan` of each registry's mirrors and those blocked, the runtime's registries, a
`configure_registries` request.
`ensure_gateway(target)`, `target` a `GatewayTarget` (`upstream_host`,
`upstream_port`, `workspace_id`, `egress` and `report_token`), readies the gateway, tells its
proxy what that workspace's runs may reach, and returns the MCP URL runs on its run network reach
Orbit at (see [The gateway](gateway.md)). `RunnerClient`
(`orbit.agent.external.runner_client`), given the socket's path, implements it, opening one
connection a request. The backend builds one at the socket path of `[habitats] runner` (see
[Habitat settings](settings.md)), asks it for its capacity before it starts, exiting when it
doesn't answer, and hands it to the workspace host for the habitat builder.

`ContainerSpawner` (`orbit.agent.external.container_spawner`) is the `Spawner` the backend gives
the runtimes and the step runner: a command in a `ContainerPlace` starts through the runtime's
`spawn`, in the place's directory with the options' environment; there's no host place. A
`RuntimeFailed`
as the command starts, or raised inside the block (the runner answers an exec's refusal only once
the process is waited on), becomes an `OSError` with its message, so callers report it as a start
failure. The habitat proof runs `setup` and the task checks in container
places (see [Building a habitat](building.md)), and so do a task's verification, `run_check`, the
recheck and named sets (see [In the habitat](../verification/steps.md#in-the-habitat)), and
an agent's turn runs in a `ContainerPlace` of its own (see [How a turn runs in a
container](runs.md)); a turn no container houses never starts.

Every failure is a `RuntimeFailed`, its message saying which: `The runner refused: <reason>`,
`The runner couldn't carry out the request: <Podman's message>`, or, when nothing accepts a
connection at the path (it's missing, or a stale socket), `The runner isn't answering at
<socket>: …`. An answer that isn't the request's outcome, or none, fails too.

`spawn` opens an `exec` session and yields a `RunningProcess`, the same shape as a process
started on the host: its `stdout` and `stderr` are streams fed from the runner's frames, writing
to its `stdin` sends `stdin` frames of at most 64 KiB and closing it sends `close_stdin`,
`send_signal` sends a `signal` frame (one of the six the runner forwards), and `wait()` returns
the `exited` status, or raises `RuntimeFailed` when the runner refused or failed the command;
its `ending` is then the frame's `ending`, `"exited"` until it arrives. The launchers raise
`KilledForMemory` (a port exception beside `ResumeFailed`) in place of `Crashed` for a process
that ended `"killed_for_memory"` without finishing its turn (see
[How a turn runs in a container](runs.md#a-turn-killed-for-memory)).
The streams read lines of up to the `limit` of `spawn`'s `ProcessReading`, defaulting to
`MAX_STREAM_BUFFER_BYTES` (64 KiB) as `SpawnOptions.limit` does on the host, whose `memory_watch`
the `exec` request carries; `ContainerSpawner` passes `SpawnOptions.limit` and
`SpawnOptions.memory_watch` on in it, so an agent's CLI, whose turn asks for `MAX_TURN_LINE_BYTES` (64 MiB), reads the same long lines in a
container as beside orbit. `RunnerClient`'s own `limit` cuts only a build's output into lines.
The client stops reading the session's frames while more than twice that waits unread in either
stream, until the caller reads it down. The socket's flow control then holds back the runner's `drain`, and through it
the command's pipe, so a command writing more than its caller reads blocks as it would on the
host rather than piling its output up in orbit's memory. `communicate` reads both streams at
once, so it never stalls that way.
Leaving the block while the command runs ends the session, which the runner answers by killing
the command, and waits up to ten seconds for the runner to close the connection; the client
reads on through any output still held back, so leaving doesn't wait the whole ten seconds.

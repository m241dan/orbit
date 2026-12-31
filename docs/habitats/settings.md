---
type: concept
title: Habitat settings
description: The [habitats] table of your config.toml, where agents' work always runs, with the runner socket orbit serve reaches orbit runner at, the tools_image the agent slice copies from, the bootstrap_image every none-, read- or write-level role and every habitat-builder run runs in, as the planner does before its repository's habitat is proven, mcp_listen and mcp_upstream_host, how the runner's gateway reaches orbit serve, memory_mb, agent_memory_mb and reader_memory_mb, the memory limits of a check's container and of a turn's by its workspace level, and the network settings, network, public_registries, mirror_hosts, mirror_env, open_network and fetch_blocked, and pod_commands, which keeps memory free for a Forge pod, and local_pods, the most Forge pods that run at once; every command that starts a backend (orbit serve, and orbit-tui chat and orbit overview in-process) reads it as it starts and refuses to start when no runner answers there; a config still setting the removed enabled key is refused.
covers:
  - src/orbit/agent/domain/habitat_settings.py
  - src/orbit/agent/domain/hosts.py
  - src/orbit/agent/external/user_config.py
---

# Habitat settings

The `[habitats]` table of your own `config.toml`, in the config directory (see
[Where orbit keeps things](../storage/where.md)), says how this machine runs agents' work in
habitats, where every agent and check runs:

```toml
[habitats]
runner = "unix:///run/orbit/runner.sock"   # where orbit serve reaches orbit runner
tools_image = "localhost/orbit-tools:latest"   # the image the agent slice copies tools from
bootstrap_image = "localhost/orbit-bootstrap:latest"   # none, read and write roles', the builder's
mcp_listen = "10.89.0.3"   # orbit's address on its network with the runner, for the gateway
mcp_upstream_host = "orbit"   # the name or address the gateway reaches orbit serve by
memory_mb = 4096   # a check's and a shell-level turn's memory limit, in MB; 0 for none
agent_memory_mb = 1024   # a write-level turn's memory limit, in MB; 0 for none
reader_memory_mb = 512   # a none- or read-level turn's memory limit, in MB; 0 for none
network = "allow-list"   # what runs may reach: "allow-list", "open" or "mirrors-only"
public_registries = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "crates.io",
  "static.crates.io", "proxy.golang.org", "deb.debian.org", "packages.wolfi.dev"]
mirror_hosts = []   # the mirrors runs may reach in mirrors-only
mirror_env = {}   # variables naming the mirrors, such as PIP_INDEX_URL, for mirrors-only builds
open_network = []   # workspaces, by id, kept open in allow-list
fetch_blocked = []   # hosts fetch_page refuses, with every host under them
pod_commands = []   # workspaces, by id, whose shell-level agents use run_command in Forge pods
local_pods = 2   # the most Forge pods, checks and commands, at once; unset, as memory allows
```

Habitats are always on: there's no host mode. A git workspace's coder works in a checkout of the
workspace's mirror (see [Mirrors and checkouts](mirrors.md) and
[Where tasks run](../tasks/worktree.md)), and every agent turn and check runs in a container
through the runner. A plain directory, not a git repository, isn't served at all: adding it is
refused, as habitats work from a mirror of a repository (see
[Where tasks run](../tasks/worktree.md#outside-a-git-repository)).

Every command that starts a backend reads these settings as it starts: `orbit serve`, and
`orbit-tui chat` and `orbit overview` when they run their backend in-process. Each first asks the
runner at `runner` what it can give containers, waiting up to ten seconds, and exits with status
1 when it doesn't answer: `No orbit runner answers at /run/orbit/runner.sock. Start one
(podman-compose up -d runner, or orbit runner --socket /run/orbit/runner.sock …) and try again.`
Commands that only read, such as `orbit status`, `orbit config show` and `orbit db …`, don't ask
it. A change takes effect at the next start of whichever command runs the backend.

`enabled`, the switch habitats once had, is gone: a config still setting it stops the backend
with status 2 and `habitats.enabled was removed: habitats are always on now; delete the key from
your config.toml.`
`runner` is where `orbit serve` reaches `orbit runner` (see [The runner](runner.md)), a
`unix://` URL with an absolute socket path, by default `unix:///run/orbit/runner.sock`. The
backend builds a `RunnerClient` at that path and starts processes through a
`ContainerSpawner` over it, which starts the habitat proof's steps in containers (see
[Building a habitat](building.md)), and every verification step, `run_check`, the recheck and
named sets too (see [In the habitat](../verification/steps.md#in-the-habitat)), and every
agent turn (see [How a turn runs in a container](runs.md)). `tools_image` is the image the agent slice copies Claude Code, Kiro and uv from,
`deploy/Containerfile`'s `orbit-tools` stage, by default `localhost/orbit-tools:latest`, as
nothing publishes it yet; it can't start with `-`. `bootstrap_image` is the image every role at
the `none`, `read` or `write` workspace level runs in, and every habitat-builder run, and the
planner and any other exempt `shell`-level role before the repository's habitat is proven, with
the agent slice added (see [The run image](bootstrap.md#the-run-image)): `deploy/Containerfile`'s `bootstrap` stage, by default
`localhost/orbit-bootstrap:latest`, built locally as
[The bootstrap image](bootstrap.md#the-bootstrap-stage) says; it can't start with `-` either.
`mcp_listen` is the address orbit serve's MCP server also listens on, for the runner's
gateway, an IP address: orbit's address on the network it shares with the runner,
read in its canonical spelling, so `::0` is `::` and `::ffff:127.0.0.1` is `127.0.0.1`. It
has no default: unset, the MCP server listens on `127.0.0.1` alone and the gateway can't reach
it; set to `127.0.0.1` it listens there alone too. Loopback, `127.0.0.1` or `::1`, takes
requests without a token whatever it's set to. `0.0.0.0` or `::`, every interface, belongs only inside the compose container, whose
`deploy/config.example.toml` sets it; straight on a workstation it would offer the MCP server to
the whole LAN. `mcp_upstream_host` is the name or address
the gateway reaches orbit serve by, by default `orbit`, the compose service name (see [The
gateway](gateway.md#reaching-orbit-serve)). Three settings size the containers orbit
starts, each in MB. `memory_mb`, by default 4096, is a Forge pod's: a container that runs a
repository's code, which the code still calls a check step's (`StepImages`), so every verification
and `run_check` step's, every habitat proof step's, set run's, background round's and pair's
container carries it. An agent's turn runs in the habitat, the image it lives in, and its
container's size follows its role's workspace level, the task's `workspace_level`:
`reader_memory_mb`, by default 512, for a turn at `none` or `read`, one that only reads;
`agent_memory_mb`, by default 1024, for one at `write`, which changes files; and, for now,
`memory_mb` for one at `shell`, whose checks and proofs still borrow it. Each is passed to Podman
as `--memory <n>m`, with `--memory-swap <2n>m`, so the container may swap as much again as its
limit, Podman's own default, which the memory gate doesn't count (see
[The runner](runner.md#the-wire)); the gate counts each limit: a turn or check run waits while the
limits held leave less than its own of what the runner can give (see
[Taking turns](../tasks/taking-turns.md#containers-memory-limits)). `0` sets no limit for that
size, and what it sizes never waits. Habitat builds aren't containers orbit sizes, so it doesn't apply to them. A
project's in-memory `/tmp`, its `[habitat] check_tmp_mb` (see
[The habitat](../configuration/project-config.md#the-habitat)), is memory too: its files count
towards `memory_mb`, which it must be below, else the project's config is refused as it's read.

`pod_commands` lists workspaces, by id, that run commands in Forge pods, by default none. Listing
a workspace changes how every agent there at the `shell` level is launched, of any role: at the
`write` level, with no shell of its own and with Orbit's `run_command` tool, starting from the
bootstrap slice and holding `agent_memory_mb` (see
[What a role's agents may use](../runtimes/role-tools.md#running-commands-in-a-forge-pod)). While it
lists any workspace, the memory gate keeps room for one Forge pod: an agent's turn starts only if
`memory_mb` would still be free or held by Forge pods afterwards, waiting agents go before
waiting checks, and background rounds never take that room (see
[Room kept for a Forge pod](../tasks/taking-turns.md#room-kept-for-a-forge-pod)). An id that names
no workspace served still counts, as `open_network`'s do. Empty, the gate is as it was.

`local_pods` is the most Forge pods that run at once on this machine, checks and commands
together, by default unset: as many as memory allows. A check that borrows its turn's memory
still counts, and still waits for a free place; a pair's integration check counts as one;
background rounds and agents' turns never count, nor wait for it. `[server] max_checks` still caps
check runs on its own (see
[Forge pods on this machine](../tasks/taking-turns.md#forge-pods-on-this-machine)).

`network` says what runs may reach: `allow-list`, by default, the hosts their work needs; `open`,
anything, which `open_network` gives the workspaces named there in `allow-list`; `mirrors-only`, the mirrors and the hosts orbit itself needs. `public_registries` are
the package registries runs may reach in `allow-list`, by default PyPI, npm, crates.io, the Go
proxy, Debian's and Wolfi's; `mirror_hosts` the mirrors they may reach in `mirrors-only`, by
default none; and `mirror_env` the environment variables naming those mirrors, such as
`PIP_INDEX_URL`, which every run, check, proof and build gets in `mirrors-only`. `open_network` lists workspaces, by id, kept
open in `allow-list`, and `fetch_blocked` hosts `fetch_page` refuses, each with every host under
it. [Network modes and allowed hosts](network.md) says how each workspace's hosts are chosen;
the gateway's proxy applies them, as every contained run, check, proof and build goes through it
(see [The gateway](gateway.md#the-proxy) and
[Through the proxy](network.md#through-the-proxy)).

`orbit config show` lists them as `habitats.runner`,
`habitats.tools_image`, `habitats.bootstrap_image`, `habitats.mcp_listen`,
`habitats.mcp_upstream_host`, `habitats.memory_mb`, `habitats.agent_memory_mb`,
`habitats.reader_memory_mb`, `habitats.network`,
`habitats.public_registries`, `habitats.mirror_hosts`, `habitats.mirror_env`,
`habitats.open_network`, `habitats.fetch_blocked`, `habitats.pod_commands` and `habitats.local_pods`, each with the layer it came from, and
the user reference config (see [Your own config.toml](../configuration/user-reference.md)) carries
them commented out at their
defaults, `mcp_listen` and `local_pods` unset and `public_registries` by how many it holds, too long for a line.

The registries the runner's Podman pulls images through, their mirrors and its registry logins
are the `[images]` table's, beside this one (see [Image registries](images.md)).

## Limits that depend on the machine

How much memory, CPU and disk orbit may use, and how many agents, checks or containers run at
once, depends on the machine it runs on, so no such number is written into orbit's logic. Each is
either a setting with a stated default, as `memory_mb`, `agent_memory_mb` and
`reader_memory_mb` are, their defaults of 4096, 1024 and 512 held in one place,
the settings model, or worked out from what the machine reports, as the runner's capacity is,
which the memory gate reads (see
[Taking turns](../tasks/taking-turns.md#containers-memory-limits)). A number that depends on
another is worked out from that setting, as the memory gate's waiting is from `memory_mb`, and
its tests give the setting a value other than the default. A review finding that a change writes
such a number into the logic is worth fixing before anything builds on it.

## Invalid settings

An unknown key in `[habitats]`, `enabled`, as above, a
`runner` that isn't a `unix://` URL with an absolute path (such as `"http://x"` or
`"unix://relative"`), a `tools_image` or `bootstrap_image` that's empty or starts with `-`, an
`mcp_listen` that isn't an IP address, an `mcp_upstream_host` that's neither a host name nor
an IP address, a `memory_mb`, `agent_memory_mb` or `reader_memory_mb` that's negative or not a whole number, a `network` other than
`open`, `allow-list` or `mirrors-only` (such as `"closed"`), a `public_registries`,
`mirror_hosts` or `fetch_blocked` entry that isn't a host name (such as `"https://x"`,
`"mirror:8080"` or `"mirror-.lan"`), a `mirror_env` name that isn't an environment variable
name (such as `1X`) or a value that's empty, an `open_network` or `pod_commands` entry that isn't a string, or a `local_pods` that isn't a whole number of at least 1 (such as `0`),
stops whichever of `orbit serve`, `orbit-tui chat` or `orbit overview` starts the backend with
status 2 and a message naming the file and the key, such as `habitats.foo`; other tables are
ignored here.

A host name here is dot-separated labels of letters, digits and `-`, none starting or ending
with `-`, the rule `orbit.agent.domain.hosts` holds for the config, the gateway and the runner
alike, so an `mcp_upstream_host` such as `"orbit-.lan"` is refused as orbit starts rather than
by the runner when the gateway is asked for.

The [mirrors and checkouts plan](../plans/00075-feature-mirrors-and-checkouts.md) records why the
switch is the machine's and read at start-up.

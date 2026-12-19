---
type: concept
title: Habitat settings
description: The [habitats] table of your config.toml, whose enabled switch, experimental and off by default, runs the coder's work in a checkout made from a mirror of each repository, with the runner socket orbit serve reaches orbit runner at, the tools_image the agent slice copies from, the bootstrap_image the planner and the habitat builder run in before a habitat is proven, mcp_listen and mcp_upstream_host, how the runner's gateway reaches orbit serve, memory_mb, the memory limit of each run container, and the network settings, network, public_registries, mirror_hosts, mirror_env, open_network and fetch_blocked; every command that starts a backend (orbit serve, and orbit chat and orbit overview in-process) reads it as it starts.
covers:
  - src/orbit/agent/domain/habitat_settings.py
  - src/orbit/agent/domain/hosts.py
  - src/orbit/agent/external/user_config.py
---

# Habitat settings

The `[habitats]` table of your own `config.toml`, in the config directory (see
[Where orbit keeps things](../storage/where.md)), says whether this machine runs agents' work in
habitats:

```toml
[habitats]
enabled = false   # run agents' work in trees made from a mirror of each repository
runner = "unix:///run/orbit/runner.sock"   # where orbit serve reaches orbit runner
tools_image = "localhost/orbit-tools:latest"   # the image the agent slice copies tools from
bootstrap_image = "localhost/orbit-bootstrap:latest"   # the planner's before a proven habitat
mcp_listen = "10.89.0.3"   # orbit's address on its network with the runner, for the gateway
mcp_upstream_host = "orbit"   # the name or address the gateway reaches orbit serve by
memory_mb = 4096   # the memory limit of each run container, in MB; 0 for none
network = "allow-list"   # what runs may reach: "allow-list", "open" or "mirrors-only"
public_registries = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "crates.io",
  "static.crates.io", "proxy.golang.org", "deb.debian.org", "packages.wolfi.dev"]
mirror_hosts = []   # the mirrors runs may reach in mirrors-only
mirror_env = {}   # variables naming the mirrors, such as PIP_INDEX_URL, for mirrors-only builds
open_network = []   # workspaces, by id, kept open in allow-list
fetch_blocked = []   # hosts fetch_page refuses, with every host under them
```

`enabled` runs agents' work in trees made from a mirror of each repository, the first step
towards running them in containers. It's experimental and off by default, and it's the machine's
choice rather than a project's, so it lives in your own config, not in a workspace's
`.orbit/config.toml`. On, a git workspace's coder works in a checkout of the workspace's mirror
rather than the worktree in `.git/orbit` (see [Mirrors and checkouts](mirrors.md) and
[Where tasks run](../tasks/worktree.md)); the backend reads it from its user config as it builds
each workspace's agents. Work the worktree held back when you turn it on, commits on your
repository's `orbit/coder` and stashes, stays in your repository, and orbit goes on noting it as a
frontend attaches.

Every command that starts a backend reads it as it starts: `orbit serve`, and `orbit chat` and
`orbit overview` when they run their backend in-process, so a chat's coder works in a mirror's
checkout too. A change takes effect at the next start of whichever command runs the backend.
`runner` is where `orbit serve` reaches `orbit runner` (see [The runner](runner.md)), a
`unix://` URL with an absolute socket path, by default `unix:///run/orbit/runner.sock`. With
`enabled` on, the backend builds a `RunnerClient` at that path and starts processes through a
`ContainerSpawner` over it, which starts the habitat proof's steps in containers (see
[Building a habitat](building.md)), and every verification step, `run_check`, the recheck and
named sets too (see [In the habitat](../verification/steps.md#in-the-habitat)), and every
agent turn (see [How a turn runs in a container](runs.md)). `tools_image` is the image the agent slice copies Claude Code, Kiro and uv from,
`deploy/Containerfile`'s `orbit-tools` stage, by default `localhost/orbit-tools:latest`, as
nothing publishes it yet; it can't start with `-`. `bootstrap_image` is the image the planner
runs in before its repository's habitat is proven, and every habitat-builder run, with the agent
slice added: `deploy/Containerfile`'s `bootstrap` stage, by default
`localhost/orbit-bootstrap:latest`, built locally as
[The bootstrap image](bootstrap.md#the-bootstrap-stage) says; it can't start with `-` either.
`mcp_listen` is the address orbit serve's MCP server also listens on, with `enabled` on, for the
runner's gateway, an IP address: orbit's address on the network it shares with the runner,
read in its canonical spelling, so `::0` is `::` and `::ffff:127.0.0.1` is `127.0.0.1`. It
has no default: unset, the MCP server listens on `127.0.0.1` alone and the gateway can't reach
it; set to `127.0.0.1` it listens there alone too. Loopback, `127.0.0.1` or `::1`, takes
requests without a token whatever it's set to. `0.0.0.0` or `::`, every interface, belongs only inside the compose container, whose
`deploy/config.example.toml` sets it; straight on a workstation it would offer the MCP server to
the whole LAN. `mcp_upstream_host` is the name or address
the gateway reaches orbit serve by, by default `orbit`, the compose service name (see [The
gateway](gateway.md#reaching-orbit-serve)). `memory_mb` is the memory limit, in MB, of each
container a run or check starts, by default 4096: every agent turn's, every verification and
`run_check` step's, and every habitat proof step's container carries it, passed to Podman as
`--memory <memory_mb>m` (see [The runner](runner.md#the-wire)), and the memory gate counts it:
a turn or check run waits while the limits held leave less than it of what the runner can give
(see [Taking turns](../tasks/taking-turns.md#containers-memory-limits)). `0` sets no limit, and
nothing waits. Habitat builds aren't containers orbit sizes, so it doesn't apply to them.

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

`orbit config show` lists them as `habitats.enabled`, `habitats.runner`,
`habitats.tools_image`, `habitats.bootstrap_image`, `habitats.mcp_listen`,
`habitats.mcp_upstream_host`, `habitats.memory_mb`, `habitats.network`,
`habitats.public_registries`, `habitats.mirror_hosts`, `habitats.mirror_env`,
`habitats.open_network` and `habitats.fetch_blocked`, each with the layer it came from, and
the user reference config (see [Your own config.toml](../configuration/user-reference.md)) carries
them commented out at their
defaults, `mcp_listen` unset and `public_registries` by how many it holds, too long for a line.

The registries the runner's Podman pulls images through, their mirrors and its registry logins
are the `[images]` table's, beside this one (see [Image registries](images.md)).

## Invalid settings

An unknown key in `[habitats]`, an `enabled` that isn't `true` or `false` (such as `"yes"`), a
`runner` that isn't a `unix://` URL with an absolute path (such as `"http://x"` or
`"unix://relative"`), a `tools_image` or `bootstrap_image` that's empty or starts with `-`, an
`mcp_listen` that isn't an IP address, an `mcp_upstream_host` that's neither a host name nor
an IP address, a `memory_mb` that's negative or not a whole number, a `network` other than
`open`, `allow-list` or `mirrors-only` (such as `"closed"`), a `public_registries`,
`mirror_hosts` or `fetch_blocked` entry that isn't a host name (such as `"https://x"`,
`"mirror:8080"` or `"mirror-.lan"`), a `mirror_env` name that isn't an environment variable
name (such as `1X`) or a value that's empty, or an `open_network` entry that isn't a string,
stops whichever of `orbit serve`, `orbit chat` or `orbit overview` starts the backend with
status 2 and a message naming the file and the key, such as `habitats.foo`; other tables are
ignored here.

A host name here is dot-separated labels of letters, digits and `-`, none starting or ending
with `-`, the rule `orbit.agent.domain.hosts` holds for the config, the gateway and the runner
alike, so an `mcp_upstream_host` such as `"orbit-.lan"` is refused as orbit starts rather than
by the runner when the gateway is asked for.

The [mirrors and checkouts plan](../plans/00075-feature-mirrors-and-checkouts.md) records why the
switch is the machine's and read at start-up.

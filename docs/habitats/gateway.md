---
type: concept
title: The gateway
description: The runner's gateway container, which relays the MCP requests of runs on a workspace's internal run network to orbit serve; orbit egress, its streaming reverse proxy, with its rules and timeouts; the routed egress network and the run networks the runner creates from its subnet pool and removes when a workspace is purged; how the gateway reaches orbit serve, which also listens for it; and the settings and options that shape them.
covers:
  - src/orbit/agent/domain/egress.py
  - src/orbit/agent/external/egress_proxy.py
  - src/orbit/cli/egress.py
  - src/orbit/agent/domain/runner_networks.py
  - src/orbit/agent/application/gateway_link.py
---

# The gateway

A run in a habitat container sits on its workspace's run network alone, which has no route out.
The one thing on that network it can reach is the runner's gateway: a container that relays its
MCP requests to `orbit serve`, so the run reaches Orbit's tools and nothing else. Spike S2
([MCP through a gateway](../plans/00079-spike-s2-mcp-through-gateway.md)) chose its shape.

## The relay: `orbit egress`

```bash
orbit egress --listen 0.0.0.0:8080 --upstream http://orbit:18779/mcp
```

`orbit egress` is a streaming HTTP reverse proxy (`orbit.agent.external.egress_proxy`, a
Starlette app over an `httpx` client, served by uvicorn), its rules in
`orbit.agent.domain.egress`. `--listen` takes `HOST:PORT` (`[IPV6]:PORT` for IPv6), `--upstream`
an `http://` URL with a host, a port and a path, and nothing else: no credentials, query or
fragment. Either one malformed exits with status 2, `--listen takes HOST:PORT, such as
0.0.0.0:8080, not <given>.`, and an address it can't listen on with `Can't listen on <listen>:
<reason>`. Listening, it prints `orbit egress relaying <listen> to <upstream>`, and Ctrl+C stops
it.

- Only the upstream's own path is relayed; any other path is answered 404.
- Each request goes on to the upstream over HTTP/1.1, its connections kept alive between
  requests, with its method, query and headers, but those of the connection (`Connection`,
  `Keep-Alive`, `Transfer-Encoding`, `TE`, `Trailer`, `Upgrade` and the `Proxy-` ones).
  `Authorization`, `Mcp-Session-Id` and `Mcp-Protocol-Version` pass through untouched. `Host` is
  set to `127.0.0.1:<upstream port>`, the only host Orbit's MCP host answers, so its check against
  DNS rebinding stays on.
- Bodies stream both ways unbuffered: the request's as the client sends it, and the answer's
  chunk by chunk as the upstream writes it, so each event of a server-sent stream reaches the run
  when Orbit sends it, whatever `x-accel-buffering` says.
- When the client goes, the upstream request is closed at once, even while no chunk is on its
  way. That doesn't cancel the call in Orbit: the MCP SDK doesn't when a connection drops, so
  Orbit ends an agent's calls itself when its run ends.
- Timeouts: 5 seconds to connect to the upstream (`CONNECT_TIMEOUT`), and 31 minutes between the
  bytes read or written (`IDLE_TIMEOUT`), past an agent's 30-minute tool timeout, so a call Orbit
  holds that long is still answered; there's no limit on a request as a whole. An upstream that
  can't be reached answers 502.
- It logs nothing of bodies or headers, and no access log.

## Networks

The runner creates its networks on demand, as the first `gateway` request for them comes, each
labelled `orbit.runner=<id>` and `orbit.network=egress` or `run`, and takes their subnets from
the IPv4 pool `orbit runner --run-subnets CIDR` names, by default `10.213.0.0/16`, away from the
networks Podman picks by itself (spike S2 saw an inner Podman choose an outer network's subnet):

- **The egress network**, `orbit-egress-<runner id>`, routed. Only the gateway joins it;
  through it the gateway reaches `orbit serve`.
- **A run network** per workspace, `orbit-run-<runner id>-<workspace id>`, `--internal`, so it
  has no route out, labelled `orbit.workspace=<workspace id>` too.

A runner's id holds no `-` (letters, digits, `_` and `.`, starting with a letter or digit), so
the first `-` after `orbit-run-` ends it and no two runners' run networks share a name: without
it, runner `a`'s network for workspace `b-W` and runner `a-b`'s for `W` would both be
`orbit-run-a-b-W`. A workspace's id may hold `-`. `orbit runner --id` refuses an id with a `-`,
and so does a `gateway` request or a `start` on a run network, checked against the runner's own
id: `the runner's id 'a-b' isn't [A-Za-z0-9][A-Za-z0-9_.]*`.

Each network created takes the first /24 of the pool that no network Podman lists overlaps, nor
the other network created with it, the egress network first. Naming the run network for its
runner too, and checking every subnet against what's there, keeps a runner restarted under
another `--id`, or a second runner on the same Podman, clear of the networks earlier runners
left. A pool with no /24 left refuses the request: `the run subnets <pool> have no /24 left for
a network`.

Each is found again by its name and its labels and reused, never created twice; a network
carrying the labels under another name, such as `orbit-run-<workspace id>` from before run
networks' names held the runner's id, isn't reused: the correctly named one is created on a free
/24, the old one's subnet still taken, so the gateway's connect and the runs' `--network` name a
network that's there. A network under the right name but with other labels, such as one another
runner left before runners' ids lost their `-`, or one made by hand without orbit's labels,
refuses the request, since Podman won't create a second network of that name: `the network
<name> is already there with labels other than this runner's, so it belongs to something else;
remove it so the runner can create its own`. Runs join their workspace's
run network alone (`ContainerSpec.network` is `RunNetwork(workspace_id)`), with no capability
added; there they reach the gateway, by its container name, and that network's DNS, which
answers only its containers' names, and nothing else.

A run network lasts until its workspace is purged (see [Forgetting a
workspace](../storage/forgetting.md)): the runner's `remove_network` request (see [The
runner](runner.md#the-wire)) lists the containers on it (`podman ps --all --format json --filter
network=orbit-run-<runner id>-<workspace id>`), disconnects the runner's own gateway from it
(`podman network disconnect`), and removes it (`podman network rm`, never `--force`), so its /24
goes back to the pool and the next workspace's run network takes it again. Without that, every
workspace opened with habitats on, purged ones and batches' short-lived clones included, kept
its /24 for good, and after about 255 of them the default pool refused every new workspace's
gateway. A network already gone counts as removed, as Podman's `network not found` (exiting 1)
says; one that a run container, another runner's gateway or any container but the runner's own
gateway is on is kept, the gateway still on it, and so is one Podman says is in use (exiting 2).
It holds the same lock as readying the gateway, one request at a time. The egress network and
every other run network are left alone, and the gateway stays on the run networks it was on.
The request is refused, touching nothing, for a workspace id that names no run network, as a
`gateway` request is.

## The gateway container

The runner's `gateway` request (see [The runner](runner.md#the-wire)) readies one gateway per
runner, `orbit-gateway-<runner id>`, from the image `orbit runner --gateway-image REF` names;
without one, the request is refused: `the runner was started without --gateway-image, so it runs
no gateway`. It runs `orbit egress --listen 0.0.0.0:8080 --upstream http://<host>:<port>/mcp`
(as `--entrypoint orbit`), on the egress network, connected to each run network it's asked for
with `podman network connect`, labelled `orbit.runner=<id>` and `orbit.gateway=<upstream URL>`,
with no capability added. A gateway that's stopped, or relays to another upstream, as when `orbit
serve` restarted on another port, is removed and started again on the egress network and every
run network of its runner's it was on, by name `orbit-run-<runner id>-`, leaving another
runner's or an old `orbit-run-<workspace id>`. Runs reach Orbit at `http://orbit-gateway-<runner id>:8080/mcp`, the URL
the request answers. Carrying the runner's label, the gateway is removed with the runner's
leftovers when a runner with its id starts.

## Reaching `orbit serve`

`McpHost` binds `127.0.0.1`, which the gateway can't reach. With `[habitats] enabled` it also
listens on `[habitats] mcp_listen`, if it's set, on the same port: an address on every
interface, `0.0.0.0` or `::` (which takes IPv4 too), takes loopback in, so then it binds that
address alone, as it does `127.0.0.1` itself, and otherwise it binds `127.0.0.1` and the address
both. Its host check is the same either way, so a request must name
`Host: 127.0.0.1:<port>`, as the gateway sets it, or be answered `421 Invalid Host header`; and a
request that reaches it other than at loopback, `127.0.0.1` or `::1` (also as the
IPv4-mapped `::ffff:127.0.0.1` a socket on `::` sees), is answered 401 unless its bearer token is one
Orbit issued to an agent and hasn't revoked, which `McpHost` asks the desk's agent registry
through the check `start` is given, so no session opens for it. The token then decides who is
calling, as for any agent (see [How agents reach
orbit](../runtimes/reaching-orbit.md)). With habitats off, or `mcp_listen` unset, it binds
`127.0.0.1` alone, and then the gateway can't reach it. Set `mcp_listen` to Orbit's address on the
network it shares with the runner; `0.0.0.0` belongs only inside the compose container, whose
`deploy/config.example.toml` sets it.

The gateway reaches `orbit serve` by `[habitats] mcp_upstream_host`, by default `orbit`, the
compose service name, which the runner's Podman resolves through the stack's DNS, on the port
`McpHost` chose. Before every contained run the backend asks the runtime for the gateway
(`HabitatRuntime.ensure_gateway(upstream_host, upstream_port, workspace_id)`, through
`Desk.find_gateway_url` and the workspace's `GatewayLink`) and uses the URL it answers, keeping
none: a gateway gone since, removed by a runner restarted under the same id or a container that
died, is started or reconnected then, and asking for a ready one costs a single check. A refusal
or failure fails that run, and the next asks again. With habitats off, there's no gateway, and
`Desk.find_gateway_url` raises.

## Settings

- `[habitats] mcp_listen`: "Where orbit serve's MCP server also listens for the runner's
  gateway; unset, nowhere." An IP address, with no default: Orbit's address on the network it
  shares with the runner, or `0.0.0.0` inside the compose container alone.
- `[habitats] mcp_upstream_host`: "The name or address the runner's gateway reaches orbit serve
  by." A host name or IP address, default `orbit`.
- `orbit runner --gateway-image REF`: the image the gateway runs `orbit egress` from, one with
  `orbit` on its `PATH`; unset, no gateway.
- `orbit runner --run-subnets CIDR`: the IPv4 pool the networks take their /24s from, default
  `10.213.0.0/16`; one holding fewer than two /24s, or that isn't an IPv4 CIDR, exits with status
  2.

See [Habitat settings](settings.md) and [The runner](runner.md#options).

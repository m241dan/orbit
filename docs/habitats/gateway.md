---
type: concept
title: The gateway
description: The runner's gateway container, which relays the MCP requests of runs on a workspace's internal run network to orbit serve and proxies their HTTPS to the hosts their run network's list allows; orbit egress, its streaming reverse proxy and its CONNECT proxy, with their rules and timeouts; the allow file the runner writes into it; the refusals it reports to orbit serve, recorded as orbit.egress.refused; the routed egress network and the run networks the runner creates from its subnet pool and removes when a workspace is purged; how the gateway reaches orbit serve, which also listens for it; and the settings and options that shape them.
covers:
  - src/orbit/agent/domain/egress.py
  - src/orbit/agent/external/egress_proxy.py
  - src/orbit/cli/egress.py
  - src/orbit/agent/domain/runner_networks.py
  - src/orbit/agent/application/gateway_link.py
  - src/orbit/agent/application/egress_refusals.py
  - src/orbit/agent/application/cleanups.py
  - src/orbit/agent/external/gateway_wire.py
  - src/orbit/agent/domain/hosts.py
---

# The gateway

A run in a habitat container sits on its workspace's run network alone, which has no route out.
The one thing on that network it can reach is the runner's gateway: a container that relays its
MCP requests to `orbit serve`, so the run reaches Orbit's tools, and proxies its HTTPS to the
hosts its workspace's list allows (see [Network modes and allowed hosts](network.md)), and
nothing else. Spike S2 ([MCP through a gateway](../plans/00079-spike-s2-mcp-through-gateway.md))
chose its shape.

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

## The proxy

```bash
orbit egress --listen 0.0.0.0:8080 --upstream http://orbit:18779/mcp \
  --proxy-listen 0.0.0.0:3128 --allow-file /tmp/orbit-gateway-allow.json
```

Given `--proxy-listen HOST:PORT`, `orbit egress` also serves an HTTPS proxy there
(`serve_proxy` in `orbit.agent.external.egress_proxy`, on asyncio streams), as the allow file
`--allow-file` names allows, by default `/tmp/orbit-gateway-allow.json`; it prints `orbit egress
proxying on <proxy-listen> as <allow file> allows`. A `--proxy-listen` that isn't `HOST:PORT`, or
that can't be listened on, exits with status 2 as `--listen` does. Relay and proxy run together,
and either failing stops both. Without `--proxy-listen` there's no proxy.

For each connection the proxy reads the request's head, waiting 10 seconds for it
(`PROXY_CONNECT_TIMEOUT`, its first 8 KB at most), and decides by `check_connect`, in
`orbit.agent.domain.egress`:

- Only `CONNECT <host>:443 HTTP/1.x` is carried on, `<host>` a host name or an IPv4 address.
  Any other method, a plain `GET http://…` among them, another port, such as `CONNECT x:22`, or
  a head that doesn't come in time is answered `403 Forbidden`.
- The client's run network is found by its source address: the run network whose subnet holds
  it, as the allow file lists them. That network's list decides, by `is_allowed`: an `open`
  network's runs reach any host, a listed one's only the hosts listed, exactly. A host the list
  doesn't hold, or any host from an address on no run network, is answered 403 and reported.
- The proxy resolves the host itself, waiting 10 seconds, and connects only when every address it
  resolves to is public (`is_public_address`: globally reachable, not private, loopback,
  link-local, shared, reserved or multicast, an IPv4-mapped address judged as the IPv4 one it
  carries); a host resolving to none, or to `127.0.0.1`, a `10.x` address or the like, is
  answered 403 and reported. A mirror its list names, one of `mirror_hosts` in `mirrors-only`,
  may resolve to private addresses too, such as `10.x` or `fd00::…`, and to shared ones in
  `100.64.0.0/10`, as a carrier-grade NAT or a Tailscale node has, but never to loopback,
  link-local, multicast or unspecified ones (`check_connect` answers its `AddressReach`, and
  `is_reachable_address` judges each address by it), so a mirror on the owner's own network is
  reached. It connects to the first address that takes the connection within 10
  seconds, and answers `502 Bad Gateway` when the host can't be resolved or reached.
- Connected, it answers `200 Connection Established` and pipes bytes both ways until either side
  closes, or neither sends anything for 31 minutes (`IDLE_TIMEOUT`), then closes both.

It logs nothing of what it pipes, and no access log.

## The allow file

What the proxy allows each run network reaches it in a file the runner writes into the gateway,
`/tmp/orbit-gateway-allow.json` (`ALLOW_FILE`), so neither the lists nor the report token is on
its command line. It's a closed JSON model, `WireAllowances` in
`orbit.agent.external.gateway_wire`:

```json
{"report_token": "…", "networks": [
  {"subnet": "10.213.1.0/24", "workspace_id": "w1", "allowed": ["api.anthropic.com", "pypi.org"]},
  {"subnet": "10.213.2.0/24", "workspace_id": "w2", "allowed": "open"},
  {"subnet": "10.213.3.0/24", "workspace_id": "w3", "allowed": ["mirror.lan"],
   "mirrors": ["mirror.lan"]}]}
```

`mirrors`, none when left out, names the listed hosts that are mirrors, which the proxy may reach
at a private or shared address too.

Each listed host is folded as `is_allowed` compares hosts, by `list_egress`, lowercase and
without a trailing dot, before it's checked to be a host name, so a list naming `PyPI.org.` allows
`pypi.org`.

The proxy reads it again whenever its inode, size or modification time changes, off the event
loop; a file that's missing or isn't one leaves the last it read in force, and before it has read
one it refuses everything, reporting nothing. The runner writes it whole, through `podman exec
--interactive orbit-gateway-<runner id> sh -c 'cat > "$1.new" && mv "$1.new" "$1"' sh
/tmp/orbit-gateway-allow.json`, so the proxy never reads half of it.

Every `gateway` request carries the workspace's list, `allowed` (`"open"` or its hosts), its
`mirrors`, and the report token (see [The runner](runner.md#the-wire)). The runner keeps every run network's
list it was told, by workspace, with its subnet, as it created or listed it, the latest token,
and what it last wrote; after readying the gateway it writes the file when that changed, or when
the gateway started afresh, which holds none. So a list that changes reaches the running gateway
at the next request, without restarting it, and a restarted gateway gets every run network's list
again. A run network it removes leaves the file at its next write. Orbit asks for the gateway
before every contained run (see [Reaching `orbit serve`](#reaching-orbit-serve)), each time with
the list `choose_egress` gives then, from the `[habitats]` settings, the habitat's
`allowed_hosts` as its record holds them, the runtimes its roles run on and the host of its
`origin`, as `git remote get-url origin` gives it, read as the workspace opens: a habitat
change the owner confirms, or a role's runtime, reaches the gateway with the next run.

## Refusal reports

Each refusal that names a host, one a list refused, one from an address on no run network, or
one resolving to an address that isn't public, the proxy reports to `orbit serve`, best effort,
in a task of its own, after answering the client: `POST http://<upstream host>:<port>/egress/refused`
(`REFUSED_PATH`), with `Authorization: Bearer <report token>`, `Host` set as the relay sets it,
and the body `{"client_address": "10.213.1.5", "host": "evil.example"}` (`RefusalReport`). A
report the upstream can't take is dropped, never holding the client up; with no token, nothing
is reported.

Orbit gives the gateway a fresh random token as each workspace host is built (`orbit serve` or
a frontend running its backend in-process), through the runner. Its MCP host takes reports at
`/egress/refused` before any other check: a request other than a `POST` is answered 405, one
whose bearer token isn't that token 401 (`A refusal report needs the token orbit gave the
gateway.`), a body over 4 KB 413, and one that isn't a report 400; a report is recorded and
answered 204. Every other path is answered as before, so the token opens no MCP session.

To tell which run a refused address was, each workspace host keeps its own `RunAddresses`, in
its `RunSite`. `enter_container` (in `cleanups.py`), which starts and stops every container a run
uses, an agent turn's, a verification or check step's and a proof step's, notes the address of
each it starts, from the runner's `started` answer, with its labels, and forgets it before the
container is stopped, however the run ends, cancelled included, so an address the runner hands
out again is never taken for the run that had it. Each report is recorded as
its own `orbit.egress.refusal` span with an `orbit.egress.refused` event: the workspace, task id
and role of the container at that address, as its labels name them (a step's and a proof's name
no task), the host and the address; an address orbit didn't start is recorded with neither
workspace nor task (see [Spans](../telemetry/spans.md)).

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
workspace opened, purged ones and batches' short-lived clones included, kept
its /24 for good, and after about 255 of them the default pool refused every new workspace's
gateway. A network already gone counts as removed, as Podman's `network not found` (exiting 1)
says; one that a run container, another runner's gateway or any container but the runner's own
gateway is on is kept, the gateway still on it, and so is one Podman says is in use (exiting 2).
It holds the same lock as the requests that change the gateway, one at a time. The egress network and
every other run network are left alone, and the gateway stays on the run networks it was on.
The request is refused, touching nothing, for a workspace id that names no run network, as a
`gateway` request is.

## The gateway container

The runner's `gateway` request (see [The runner](runner.md#the-wire)) readies one gateway per
runner, `orbit-gateway-<runner id>`, from the image `orbit runner --gateway-image REF` names;
without one, the request is refused: `the runner was started without --gateway-image, so it runs
no gateway`. It runs `orbit egress --listen 0.0.0.0:8080 --upstream http://<host>:<port>/mcp
--proxy-listen 0.0.0.0:3128 --allow-file /tmp/orbit-gateway-allow.json` (as `--entrypoint
orbit`), on the egress network, connected to each run network it's asked for
with `podman network connect`, labelled `orbit.runner=<id>` and `orbit.gateway=<upstream URL>`,
with no capability added. A gateway that's stopped, or relays to another upstream, as when `orbit
serve` restarted on another port, is removed and started again on the egress network and every
run network of its runner's it was on, by name `orbit-run-<runner id>-`, leaving another
runner's or an old `orbit-run-<workspace id>`. Runs reach Orbit at `http://orbit-gateway-<runner id>:8080/mcp`, the URL
the request answers; a Kiro turn reaches it through a forwarder on its container's loopback, as
Kiro takes no plain `http` address but a loopback one (see
[How agents reach orbit](../runtimes/reaching-orbit.md)). Carrying the runner's label, the gateway is removed with the runner's
leftovers when a runner with its id starts.

## Reaching `orbit serve`

`McpHost` binds `127.0.0.1`, which the gateway can't reach. It also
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
orbit](../runtimes/reaching-orbit.md)). With `mcp_listen` unset, it binds
`127.0.0.1` alone, and then the gateway can't reach it. Set `mcp_listen` to Orbit's address on the
network it shares with the runner; `0.0.0.0` belongs only inside the compose container, whose
`deploy/config.example.toml` sets it. When a socket can't be bound, as with an `mcp_listen`
address that isn't on the machine or is taken, `start` closes any it bound and raises
`HostFailed`, `Orbit's MCP server: Can't listen on <address>: <the OS's reason>`: a turn then
ends in error with `AGENT_FAILED`, and a contained run fails as a gateway failure does.

The gateway reaches `orbit serve` by `[habitats] mcp_upstream_host`, by default `orbit`, the
compose service name, which the runner's Podman resolves through the stack's DNS, on the port
`McpHost` chose. Before every contained turn and build, once per verification, check run and
proof (as its first step starts, for all its steps), as the workspace opens and once the owner
confirms new hosts, the backend asks the runtime for the gateway
(`HabitatRuntime.ensure_gateway(target)`, a `GatewayTarget` naming the upstream host and port,
the workspace, what its runs may reach and the report token, through `Desk.find_gateway_route`
and the workspace's `GatewayLink` and its `GatewayPolicy`) and uses the URL it answers, and the
proxy variables made of it (see [Through the proxy](network.md#through-the-proxy)), keeping
none: a gateway gone since, removed by a runner restarted under the same id or a container that
died, is started or reconnected then. Asking for a ready one, on the workspace's run network
with its allow file already holding the list asked for, costs the Podman runner one command,
listing the gateway, and takes no lock, so it waits on no other workspace's request. Any other
request, one that must create a network, start, restart or connect the gateway, or write its
allow file, or one whose run network's subnet the runner doesn't know yet, as after it
restarts, takes the runner-wide lock and lists the gateway again under it, so what another
request did meanwhile isn't done twice; it lists the networks only when the gateway isn't ready
or that subnet isn't known. A refusal or failure fails that run, and the next asks again.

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

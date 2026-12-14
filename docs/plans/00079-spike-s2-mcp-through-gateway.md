---
type: plan
title: Spike S2, MCP through the gateway
status: done
date: 2026-12-14
---

# Spike S2, MCP through the gateway

Spike S2 of the Habitat Builder design (`.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`; this record stands without it): whether an agent in a run container on an internal network with no route out reaches Orbit's MCP host through a gateway container, as decision 29 needs. Step 7 (runs in habitats) follows its result. It changes no code.

## Why

- **Decision 29.** Run containers sit on an internal network inside the runner's Podman with no route out. One gateway container, `orbit egress`, joins that network and the runner's own network, relays MCP from runs to `orbit serve` (which checks each agent's bearer token), and later proxies HTTPS to allowed hosts. Runs get the gateway's address as their MCP URL.
- **Orbit's MCP host** speaks MCP over streamable HTTP with a bearer token per agent, and holds some calls open for a long time (an agent's tool timeout is 30 minutes, `MCP_TOOL_TIMEOUT=1800000`), so a relay that buffers or times out breaks them.

## Questions

1. **Runtimes.** In a container on an internal network, do Claude Code and Kiro (`kiro-cli acp`), at the versions Orbit's `orbit-tools` stage pins, accept an MCP server URL on that network (plain `http://<gateway>:<port>/mcp` with an `Authorization: Bearer` header), connect, list its tools and call one? Where a full agent turn needs model credentials, use what needs none (such as `claude mcp list`, or Kiro's equivalent, or the runtime's start-up handshake seen at the server) and say what wasn't covered.
2. **Relay.** Through a relay in a gateway container, does streamable HTTP pass to an MCP server outside the runner's Podman without buffering: a server-sent event stream delivered as it's written, a tool call held open for 10 minutes then answered, a call cancelled by the client, many calls at once? What relay works: an HTTP reverse proxy that streams, or a plain TCP forward of one port? What timeouts must it set?
3. **Networks.** With S1's options (`docs/plans/00070-spike-s1-nested-podman.md`), can the gateway join an `--internal` network and a network with a route out at once, while a run container on the internal network alone reaches the gateway and nothing else (no other host, no DNS outside)? From inside the runner's Podman, how does the gateway reach `orbit serve` in the outer stack, here the `orbit` container: by service name, by an address, through the outer network the test Podman sits on?

## Method

- Every test runs against the test Podman, `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, never plain `CONTAINER_HOST`, with `PODMAN_USERNS` unset and a `HOME` and `XDG_RUNTIME_DIR` the client owns (spike S1). Bind sources stay under `$ORBIT_TEST_SCRATCH`. Everything started is labelled `orbit.test=spike-s2` and removed at the end, networks and images included; nothing is left running.
- The MCP server is a small one written for the spike with the Python `mcp` SDK Orbit uses, run in Orbit's container (to test reaching the outer stack) and, where that can't be reached, in another container standing in for it, with a tool that streams progress and one that holds its answer.
- Runtimes come from an image built from the `orbit-tools` stage of `deploy/Containerfile`. No model credential, token or login of the owner's is copied into any container or this record.
- Scripts used stay out of the repository; the commands that matter are quoted in the results.

## Fallback

If streamable HTTP can't be relayed faithfully, the gateway forwards a plain TCP port to Orbit's MCP host instead of relaying HTTP.

## Results

Run by orbit's coder on 2026-12-14 against the test Podman.

### Result

**Runtimes:** Claude Code 2.1.304, in a run container on an `--internal` network with no route out, takes Orbit's own flags (`--mcp-config` with a plain `http://s2-gw:8005/mcp` URL and an `Authorization: Bearer ${VAR}` header, `--strict-mcp-config`), connects through the gateway, lists the server's tools and calls one: with no model credential, a stand-in Messages API on the same network asked it for the tool, and the server saw `tools/call echo` and Claude Code got the answer. But Claude Code itself aborts a call that sends nothing for 300 s, `MCP_TOOL_TIMEOUT=1800000` notwithstanding, with or without a relay, unless the server's entry sets `"timeout"` or the tool reports progress. Kiro 2.32.0 couldn't be tried: `kiro-cli acp`, `mcp list`, `mcp status` and even `agent validate` stop at `You are not logged in` before reaching any MCP server, so Kiro through the gateway is not covered. **Relay:** both an nginx reverse proxy with buffering off and a plain socat TCP forward carry streamable HTTP faithfully: progress events arrived one second apart as written, a tool call held 10 minutes was answered, a client's cancellation reached the server, and 500 calls at once over 10 sessions all came back in 6 s. What decides it is not the relay's kind but two things about Orbit's MCP host. It binds `127.0.0.1`, which nothing outside Orbit's container reaches. And its app, built with the `mcp` SDK's defaults, turns on DNS-rebinding protection, answering any `Host` but `127.0.0.1:*`, `localhost:*` or `[::1]:*` with `421 Invalid Host header`, which a TCP forward always triggers and an HTTP proxy avoids by setting `Host`. The relay's read timeout must outlast the 15 s gap between the SDK's SSE pings (`: ping`); a 10 s timeout broke a held call, nginx's 60 s default held. **Networks:** with S1's options the gateway joins an `--internal` network and a routed one at once, and a run container on the internal network alone reaches the gateway and that network's DNS, which answers only its containers' names: no other address, no outside name, no outside resolver. The gateway reaches Orbit's container by its compose service name, `orbit`, which the test Podman's DNS forwards to the outer stack's, or by its address on the `edge` network the test Podman sits on (10.89.0.3), and not as `orbit.dns.podman`.

### Host

- Orbit's container: Ubuntu 26.10, the `orbit` service of the stack with `compose.habitat-dev.yaml`, on the outer networks at 10.89.0.3 (`edge`, shared with the test Podman) and 10.89.1.3. The spike's MCP server ran there from Orbit's own environment (`uv run`): `mcp` 2.3.0 as `uv.lock` pins it, `sse-starlette` 3.5.0, uvicorn.
- Test Podman: `quay.io/podman/stable:v5.6`, Podman 5.6.2 server (Fedora 43, netavark 1.16.1, rootful in the stack's rootless outer container), reached with `podman-remote` 5.8.6, on `edge` only at 10.89.0.4, its DNS 10.89.0.1, the outer stack's aardvark.
- Runtimes: `localhost/s2-tools:1`, built from `deploy/Containerfile`'s `orbit-tools` stage (`--target orbit-tools`): Claude Code 2.1.304 and kiro-cli 2.32.0, the pinned versions, run from `/opt/orbit-tools/bin` with `HOME` in `/tmp`.
- Relay: `localhost/s2-relay:1`, Alpine 3.22.8 with nginx 1.28.3 and socat 1.8.1.3. Clients and stand-ins: `localhost/s2-mcp:1`, `python:3.14-slim` (Python 3.14.11) with `mcp` 2.3.0.
- Every command was `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, with `PODMAN_USERNS` and `CONTAINER_HOST` unset and `HOME` and `XDG_RUNTIME_DIR` in a temp directory. Every container, network and image was labelled `orbit.test=spike-s2`, bind sources were under `$ORBIT_TEST_SCRATCH`, and all were removed at the end. The server's bearer token and the stand-in model's API key were made-up strings; no credential, token or login was copied anywhere.

The server mirrored `McpHost`: an `MCPServer` whose `streamable_http_app()` is built with the defaults and served by uvicorn, behind a check of `Authorization: Bearer <token>` (401 otherwise), with three tools: `echo`, `stream(count, interval)` sending a log message and a progress notification per step, and `hold(seconds)`, logging when it starts, answers or is cancelled. It ran on `0.0.0.0` (port 18779, and 18781 logging each JSON-RPC method) with the SDK's host check as Orbit's, and on 18780 with the check off (`TransportSecuritySettings(enable_dns_rebinding_protection=False)`), to tell the relay's behaviour from the check's.

### 1. Runtimes

The networks and the gateway were those of question 3, the relay nginx with `Host` set (port 8005, below).

- **Claude Code, `claude mcp`.** `claude mcp add --transport http orbit http://s2-gw:8003/mcp --header "Authorization: Bearer …"` then `claude mcp list` gives `orbit: http://s2-gw:8003/mcp (HTTP) - ✔ Connected`. Plain `http` to a non-loopback name is accepted without complaint.
- **Claude Code as Orbit runs it**, with no credential:

  ```sh
  podman-remote --url "$ORBIT_TEST_CONTAINER_HOST" run --rm --label orbit.test=spike-s2 --network s2-int \
    -e HOME=/tmp/h -e S2_TOKEN=<made-up> -e MCP_TOOL_TIMEOUT=1800000 -e ENABLE_TOOL_SEARCH=false \
    localhost/s2-tools:1 claude -p --strict-mcp-config --output-format stream-json --verbose \
    --mcp-config '{"mcpServers":{"orbit":{"type":"http","url":"http://s2-gw:8005/mcp","headers":{"Authorization":"Bearer ${S2_TOKEN}"}}}}' hi
  ```

  The `init` event lists `mcp__orbit__echo`, `mcp__orbit__hold` and `mcp__orbit__stream` with `"mcp_servers":[{"name":"orbit","status":"connected"}]`. The server saw, each with `auth=ok` (so `${S2_TOKEN}` was expanded) and `ua=claude-code/2.1.304 (sdk-cli)`: `server/discover`, `subscriptions/listen`, `prompts/list`, `resources/list`, `tools/list`. The turn then ends with `"terminal_reason":"api_error"`, as there's no model.
- **A tool call without a credential.** A stand-in Messages API (`s2-model`, a few lines of Python on `s2-int`) answered the first `/v1/messages` with a `tool_use` of `mcp__orbit__echo` and the next with text. With `ANTHROPIC_BASE_URL=http://s2-model:8080`, a made-up `ANTHROPIC_API_KEY`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` and `--allowedTools mcp__orbit__echo,mcp__orbit__hold`, Claude Code called the tool: the server saw `tools/call ['echo']`, and the stream has `"type":"tool_result","content":[{"type":"text","text":"hi from claude"}]` and a `result`.
- **A held call in Claude Code.** With the stand-in model asking for `hold(600)` through the relay (8005) and `MCP_TOOL_TIMEOUT=1800000`, Claude Code gave up after 300 s: its `tool_result` reads `MCP server "orbit" tool "hold" sent no response or progress for 300s; aborting. If this server is configured in your MCP settings, set a per-server "timeout" (ms) to allow longer silent runs …`, and the server logged `hold 600.0: CANCELLED` at that moment. The SSE pings don't count as progress. It isn't the relay: a run on `s2-out` straight to the server (`http://orbit:18780/mcp`, no gateway) aborted `hold(360)` after 300 s the same way. Two things lift it, each through the relay. Adding `"timeout": 1800000` to the server's entry in `--mcp-config` let `hold(360)` answer, `held 360.0` after 360 s. And a tool that reports progress every 10 s (`stream(40, 10)`, 400 s) ran to its answer with no per-server timeout, so Claude Code sends a progress token and each notification restarts its 300 s clock.
- **Kiro.** With a V3 agent config like Orbit's in `~/.kiro/agents/s2.json` (`"mcpServers":{"orbit":{"url":"http://s2-gw:8005/mcp","headers":{"Authorization":"Bearer …"}}}`, `"includeMcpJson":false`), `kiro-cli acp --agent-engine v3` writes `error: You are not logged in, please log in with kiro-cli login` and exits before `initialize` is read; `kiro-cli mcp list`, `mcp status --name orbit`, `mcp add` and `agent validate --path …` say the same, and `chat --no-interactive` tries to open a browser. The server saw nothing. Kiro's binaries name no rule refusing plain `http` (no `https is required`, `insecure http` or the like in `kiro-cli` or `kiro-cli-chat`), and Orbit already gives Kiro a plain `http://127.0.0.1:<port>/mcp` URL, but whether it takes one on another host is untested.

### 2. Relay

The gateway, `s2-gw`, ran the relays side by side, each to Orbit's container:

| Port | Relay | To |
| --- | --- | --- |
| 8001 | `socat TCP-LISTEN:8001,fork,reuseaddr TCP:orbit:18779` | host check as Orbit's |
| 8002 | `socat TCP-LISTEN:8002,fork,reuseaddr TCP:orbit:18780` | host check off |
| 8003, 8005 | nginx, streaming (below), `Host` set to `127.0.0.1:<port>` | host check as Orbit's |
| 8004 | nginx's defaults, `location / { proxy_pass http://orbit:18780; }` | host check off |
| 8006 | nginx, streaming, `proxy_read_timeout 10s` | host check off |

```nginx
location / {
  proxy_pass http://orbit:18779;
  proxy_http_version 1.1;
  proxy_set_header Connection "";
  proxy_set_header Host 127.0.0.1:18779;
  proxy_buffering off;
  proxy_request_buffering off;
  proxy_cache off;
  proxy_read_timeout 3600s;
  proxy_send_timeout 3600s;
}
```

The client was the `mcp` SDK's own (`streamable_http_client` on an `httpx2` client with the bearer header), in a container on `s2-int` alone: `python /s2/client.py <mode> http://s2-gw:<port>/mcp`.

- **The host check.** Through the TCP forward to Orbit's check (8001) every request is refused, `HTTP/1.1 421 Misdirected Request` / `Invalid Host header`, because the client's `Host: s2-gw:8001` arrives unchanged. Straight from the gateway to `orbit:18779` gives the same. The SDK turns the check on whenever `streamable_http_app()` gets no `transport_security` and its `host` argument is left at `127.0.0.1`, which is how `McpHost` builds it, whatever address uvicorn then binds. nginx setting `Host 127.0.0.1:18779` passes it (8003, 8005). A TCP forward works only once the server's check allows the gateway's name (8002, check off).
- **Streaming.** `stream` with 5 events 1 s apart: through 8002, 8003 and 8004 alike the client got progress at 0.07, 1.07, 2.07, 3.07 and 4.08 s and the result at 5.1 s, the times the server wrote them. Even nginx's defaults didn't buffer, because the SDK's SSE responses carry `x-accel-buffering: no` (from `sse-starlette`), which nginx obeys and strips; another proxy may not.
- **Pings and timeouts.** On every SSE stream the server writes `: ping - <time>` every 15 s (`sse-starlette`'s default), seen raw with `curl -N` through 8004 at 01:23:23 and 01:23:38, the answer at 01:23:43. So a relay's idle read timeout only needs to outlast 15 s: through 8006 (10 s) a 40 s hold failed, `MCPError: SSE stream ended without a response`, nginx logging `upstream timed out (110: Operation timed out) while reading upstream` for both the POST and the session's standing `GET /mcp`. socat sets no idle timeout unless given `-T`.
- **Held 10 minutes.** Three SDK clients, side by side, each called `hold(600)` with a read timeout above it (`read_timeout_seconds=720`, `httpx2.Timeout(30, read=None)`), through socat (8002), streaming nginx (8003) and nginx's defaults (8004): each got `held 600.0 after 600.0s`, and the server logged each `answering` 600 s after `started`. nginx's 60 s default read timeout held only because of the pings. Claude Code, by contrast, gives up on a call silent for 300 s, relay or not (question 1).
- **Cancelled by the client.** The client cancelled `hold(60)` after 3 s: through 8002 and 8003 the server logged `hold 60.0: CANCELLED` (the SDK sends `notifications/cancelled`), and an `echo` on the same session 2 s later was answered. A client that just goes away is another matter: killing the client's container 6 s into `hold(45)` left the server's call running to `answering` at 45 s, through socat, through nginx and straight to the server with no relay alike. So the SDK doesn't cancel a call when its connection drops, and no relay changes that.
- **Many at once.** `many 50 10`, 50 concurrent `hold(5)` calls on each of 10 sessions: `500/500 held calls answered over 10 sessions in 6.1s` through socat (8002), `6.0s` through nginx (8003).

### 3. Networks

```sh
podman-remote … network create --label orbit.test=spike-s2 --internal s2-int   # 10.89.1.0/24, DNS on
podman-remote … network create --label orbit.test=spike-s2 s2-out              # 10.89.2.0/24, DNS on
podman-remote … run -d --name s2-gw --label orbit.test=spike-s2 --network s2-out --network s2-int localhost/s2-relay:1 …
```

- **The gateway on both.** It gets `eth0` 10.89.2.2 (`s2-out`, the default route) and `eth1` 10.89.1.2 (`s2-int`), both networks' DNS servers, and reaches `https://cgr.dev/` (307). Its `ip_forward` is 0, so it routes nothing between them.
- **A run on `s2-int` alone** has one address (10.89.1.3), one route (10.89.1.0/24, no default) and `nameserver 10.89.1.1`. It resolves `s2-gw` (10.89.1.2) and connects to its ports. It resolves nothing else: `orbit`, `podman-test`, `cgr.dev` and `example.com` give no answer, the internal network's aardvark forwarding nothing out, and `dig @8.8.8.8` fails with `network unreachable`. It connects to nothing else: Orbit's container (10.89.0.3:18780), the test Podman (10.89.0.4), an outside address (34.107.162.32:80) and the gateway's other address (10.89.2.2) all fail at once, and `https://cgr.dev/` can't resolve. The one other thing it reaches is the bridge's DNS server, 10.89.1.1:53. It has no `NET_ADMIN` or `NET_RAW` (`CapEff 00000000800405fb`), so it can't add a route through the gateway. It reaches every port the gateway listens on there, as the gateway's listeners were on `0.0.0.0`.
- **Reaching `orbit serve`.** From the gateway, `dig orbit` gives 10.89.0.3: the test Podman's own resolver is the outer stack's aardvark (10.89.0.1), so the routed network's DNS forwards compose service names to it. `curl http://orbit:18779/mcp` and `http://10.89.0.3:18779/mcp` both reached the server, out through `s2-out`'s NAT and the test Podman's `edge` interface. `orbit.dns.podman` doesn't resolve there, as the inner aardvark claims `dns.podman` for itself. A server in Orbit's container bound to `127.0.0.1` (as `McpHost` binds it) refuses at once: `Failed to connect to orbit port 18782`.
- **Subnets.** The test Podman gave `s2-int` 10.89.1.0/24, the same as the outer network Orbit's container has 10.89.1.3 on. It's harmless here, as the test Podman isn't on that network and Podman skips the subnets of its own routes (10.89.0.0/24 wasn't used), but a runner that later joins another outer network could lose its way to Orbit.

### Tests run

| Test | Through | Result |
| --- | --- | --- |
| `claude mcp list`, run on `s2-int` | nginx, `Host` set | `✔ Connected` |
| `claude -p` with Orbit's `--mcp-config`, no credential | nginx, `Host` set | connected, 3 tools listed, `${VAR}` header expanded; turn ends `api_error` |
| `claude -p` with a stand-in model asking for `echo` | nginx, `Host` set | `tools/call echo` answered, `tool_result` in the stream |
| `claude -p`, `hold(600)`, `MCP_TOOL_TIMEOUT=1800000` | nginx, `Host` set | aborted after 300 s, `sent no response or progress for 300s`; server `CANCELLED` |
| `claude -p`, `hold(360)` | none, straight to the server | aborted after 300 s, the same |
| `claude -p`, `hold(360)`, per-server `"timeout": 1800000` | nginx, `Host` set | `held 360.0` after 360 s |
| `claude -p`, `stream(40, 10)`, progress every 10 s | nginx, `Host` set | `streamed` after 400 s |
| `kiro-cli acp`, `mcp list`, `mcp status`, `agent validate` | nginx, `Host` set | `You are not logged in`; nothing reached the server |
| SDK client `list` | socat, Orbit's host check | `421 Invalid Host header` |
| SDK client `list` | socat, check off; nginx, `Host` set; nginx defaults | 3 tools, `echo` answered |
| `stream` 5 × 1 s | socat; nginx, `Host` set; nginx defaults | each event as written, 1 s apart |
| SDK client `hold(600)` | socat; nginx, `Host` set; nginx defaults | `held 600.0 after 600.0s`, each |
| `hold(40)` | nginx, `proxy_read_timeout 10s` | `SSE stream ended without a response` |
| SSE pings, raw | nginx defaults | `: ping` every 15 s |
| `hold(60)` cancelled by the client after 3 s | socat; nginx, `Host` set | server `CANCELLED`, session still answers |
| client killed 6 s into `hold(45)` | socat; nginx; no relay | server's call runs on to its answer |
| 50 calls × 10 sessions of `hold(5)` | socat; nginx, `Host` set | 500/500 in 6.1 s; 6.0 s |
| gateway on `--internal` and routed networks | | both addresses, egress, `ip_forward` 0 |
| run on `s2-int`: gateway, DNS, Orbit, test Podman, outside | | gateway only (and its network's DNS) |
| gateway to Orbit's container | | `orbit` and 10.89.0.3 reached; `orbit.dns.podman` not resolved; `127.0.0.1` bind refused |

### Recommendation for step 7

- **How `orbit egress` relays.** An HTTP reverse proxy that streams, not a plain TCP forward: it can set `Host` to what Orbit's MCP host accepts, so Orbit keeps the SDK's DNS-rebinding protection, and later it's the same process that proxies HTTPS to allowed hosts. It must, as the nginx above does: speak HTTP/1.1 upstream with keep-alive, pass the body both ways unbuffered, flushing each SSE chunk as it comes (don't count on `x-accel-buffering`), pass `Authorization`, `Mcp-Session-Id` and `Mcp-Protocol-Version` through untouched, set `Host` to `127.0.0.1:<port>`, and close the upstream when the client goes. **Timeouts:** an idle read and write timeout of at least 60 s (four of the SDK's 15 s pings), and better above the agent's tool timeout of 30 minutes, so a ping that stops doesn't decide it; no total timeout on a request; a connect timeout of a few seconds. Don't rely on the relay to cancel a call when the agent dies: the SDK doesn't, so Orbit ends an agent's calls itself when its run ends, as it does today. If a TCP forward is chosen instead (the fallback, which streamed as well), Orbit's `McpHost` must name the gateway in `TransportSecuritySettings.allowed_hosts` (`<gateway name>:<port>`), not turn the check off.
- **How `orbit serve` must listen.** `McpHost` binds `127.0.0.1`, which the gateway can't reach. With habitats on it must also listen where the runner's Podman can reach it: here Orbit's address on the network it shares with the runner (`edge`, 10.89.0.3), not `0.0.0.0`. Build the app with `host=` left as `127.0.0.1` (or an explicit `allowed_hosts`), so the check still holds whatever address uvicorn binds; the bearer token stays the gate.
- **How the gateway reaches `orbit serve`.** By the compose service name, `http://orbit:<port>/mcp`, from the gateway's routed network, which resolves it through the test Podman's resolver, the outer stack's DNS. Pass it to the gateway explicitly (a name or address and the port), since the port is chosen at start. Not `orbit.dns.podman`.
- **How the runner creates and joins networks.** Per habitat or workspace, one `podman network create --internal --subnet <fixed> orbit-run-<id>` and one routed `orbit-egress` network, each labelled, with subnets Orbit chooses away from the outer stack's networks (here the inner Podman picked 10.89.1.0/24, an outer network's). Start the gateway with `--network orbit-egress --network orbit-run-<id>` (or `podman network connect` for each new run network), and each run with `--network orbit-run-<id>` alone and no added capabilities. The gateway listens for MCP only on its internal-network addresses, and nothing else listens on them.
- **What runs get.** The MCP URL `http://<gateway name>:<port>/mcp`, the gateway's container name, which the internal network's DNS resolves; plain `http`, which Claude Code accepts. The header as today, `Authorization: Bearer ${ORBIT_…}` for Claude Code (expanded from the run's environment) and the literal token in Kiro's agent config, with the per-agent token passed into the run's environment, never written to the image. `MCP_TOOL_TIMEOUT=1800000` as today, and in Claude Code's `--mcp-config` entry a `"timeout": 1800000` beside `url` and `headers`: without it Claude Code 2.1.304 aborts any of Orbit's calls silent for 300 s, a held `run_check` or `consult` say, which holds for agents on the host today as much as for runs behind the gateway. A tool that reports progress keeps it alive too.

### Not covered

- Kiro through the gateway: every `kiro-cli` path that reaches an MCP server needs a login first, and no credential was used. Check that `kiro-cli acp` takes a plain `http` URL on another host and holds a long call, with a logged-in Kiro, before relying on it.
- A full agent turn on a real model. Claude Code's MCP side was exercised with a stand-in model; a real turn's other traffic (to Anthropic's API) needs the HTTPS proxy, which is a later step.
- Orbit's own `orbit serve` and `McpHost` (its per-token tool lists and middleware) behind the gateway: the server was a stand-in built the same way.
- An HTTP proxy written for `orbit egress` itself (in Python or otherwise): nginx stood in for one, and socat for a TCP forward.
- Runs with user namespaces (spike S4 found they need the host's network on this runner), and runners outside this stack, whose way to `orbit serve` differs.

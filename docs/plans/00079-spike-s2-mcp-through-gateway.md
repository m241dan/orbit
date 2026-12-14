---
type: plan
title: Spike S2, MCP through the gateway
status: in-progress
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

Not yet run.

---
type: plan
title: Kiro connects requirements
status: in-progress
date: 2027-01-01
---

# Kiro connects requirements

The decisions for letting Kiro connect to orbit's tools and recovering when it can't: phase 1, the only approved phase, of the owner's design "Testing on the real Kiro" (`.orbit/uploads/2027-01-01-testing-on-real-kiro.md`, written against `1dd9601eb`). This record stands without that upload.

## Goal

Kiro can't run in Orbit today. The first real run, with `kiro-cli` 2.32.0, failed before Kiro got any work: Kiro accepts tool-server addresses only over `https`, or `http` on localhost, and Orbit gives it `http://orbit-gateway-<runner>:8080/mcp`. Orbit also drops Kiro's reason, the planner can't recover from the failed turn, and a batch whose planner fails keeps saying "running".

## Definition of done

Orbit gives Kiro a tool address it accepts, a tool call through it works from a container like a Kiro turn's, a failed connection shows Kiro's reason, the planner starts afresh after one, and a batch whose planner fails ends as `stuck`. The owner reruns the real Kiro test after that. No test uses a real Kiro login or contacts Kiro's service.

## Decisions

### The address (behaviour)

1. In a Kiro turn's container, orbit's tools are reachable at `http://127.0.0.1:<KIRO_MCP_PORT>/mcp`, through a forwarder to the gateway, and `build_kiro_acp_agent_config` names that address (over serving the gateway over `https`: it needs certificates Kiro trusts, which nobody has tried; the November recordings worked at `http://127.0.0.1:<port>/mcp`).
2. Claude keeps the gateway's address.
3. The forwarder is a TCP forwarder run from a static program in the `orbit-tools` image, since the bootstrap image has no Python or Node. It streams, holds a call for at least 30 minutes, listens only on the container's loopback, and stops with the turn.
4. A Domain rule refuses any Kiro tool address that is neither `https` nor `http` to a loopback host, before the config is written.

### Kiro's reason (behaviour)

5. A failed `_kiro/mcp/status` keeps its `errorMessage`, and the turn's error reads `Kiro couldn't connect to orbit's MCP server at <url>: <reason>`, with no token in it.

### Recovering (behaviour)

6. A new Kiro session isn't remembered until its prompt has been sent, so the planner's next message after a failed connection opens a new session. A resumed session that had worked before is kept.
7. When a planner turn at the auto depth ends in an error that isn't a pause, auto stops, with the outcome `planner_failed` and the error as its reason, and a batch's repository is marked `stuck` with the error. Outages and usage limits still pause and retry as today. This holds on Claude and Kiro alike.

### Decided for you

8. The forwarder is busybox's `tcpsvd` running busybox's `nc` to the gateway per connection, from the static musl busybox of a pinned official busybox image, copied into `/opt/orbit-tools/bin/busybox` (over a Go or Rust program: the repository has neither toolchain; over socat: no trusted static build).
9. `KIRO_MCP_PORT` is a named constant in Domain beside the gateway's port.
10. `AutoEnded` gains an optional `reason`, set for `planner_failed`, an addition within protocol version 7; `planner_failed` is a new value of the open set `AutoOutcome`.

## Declared interface

Orbit comes up as a started `ControlPlane` over the workspace host, with a proven habitat: `session_for(*scripts, reviewers=(), usage=None, **options)` and `served(host, usage=None, parts=None)` (`tests/agent_fakes.py`), with `await plane.start()` and `await plane.close()`, and `greet(session)`, `send(session, command)` and `payloads(session)` to attach a frontend, send commands and read events. Agents are played by the stand-in `claude` (`tests/fake_claude.py`).

What scenarios call: the commands `SetPlannerDepth` (auto) and `SendMessage`; the events `AutoEnded(outcome, phases, summary, reason)` and `ErrorOccurred`.

## Scenarios

- **A failing planner turn ends auto**: Given a session at the auto depth, When the planner's turn ends in an error that isn't a usage limit or an outage, Then AutoEnded follows with the outcome planner_failed and the error as its reason.

## How it will be built

1. Write this record.
2. Give Kiro an address it accepts: the busybox forwarder in `orbit-tools`, started beside `kiro-cli acp` in the turn's container, `KIRO_MCP_PORT`, the address rule, and a real-Podman test.
3. Show Kiro's reason: `errorMessage` kept and added to the connection error.
4. Start afresh after a turn that never began: `_carry_on` remembers a session only once its prompt is sent.
5. End a batch whose planner fails: the `planner_failed` outcome, `AutoEnded.reason`, and the batch's repository marked `stuck`; this record's status set to done.

## Out of scope

- Phases 2 and 3 of the design (a real check through the smoke test, recording with orbit's own config, the tool-limit cases, raising the `kiro-cli` pin, the model notes): not approved.
- Comparing models, and running Claude through ACP.

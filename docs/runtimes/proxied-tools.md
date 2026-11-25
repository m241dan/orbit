---
type: concept
title: Proxied tools
description: How orbit offers MCP servers' tools to the agents whose roles allow them, by what names, over which connections, and what happens when a server fails.
covers:
  - src/orbit/agent/domain/mcp_proxy.py
  - src/orbit/agent/application/tool_proxy.py
  - src/orbit/agent/external/mcp_host.py
  - src/orbit/agent/external/mcp_client.py
  - src/orbit/agent/external/mcp_connectors.py
  - src/orbit/agent/external/mcp_stdio.py
  - src/orbit/agent/external/mcp_http.py
---

# Proxied tools

An agent's tool list, from orbit's MCP server, holds orbit's tools for its role, none of the
others, and then each tool its role allows from the servers it names (see
[MCP servers](mcp-servers.md)), by the name `<server>__<tool>`, with the server's own description
and input schema. A tool name may have only letters, digits, `.`, `_` and `-`, at most 128
characters in all, so a server's tool named otherwise is offered with each other character turned
into `_` (`get issue!` becomes `github__get_issue_`), and a name too long is cut and ends in a
short hash of the whole. So does a name that had characters replaced and is then the same as
another of the server's tools' (`get issue` beside `get_issue` is offered as `github__get_issue-`
and eight hex digits, while `get_issue` keeps `github__get_issue`), so each name stands for one
tool. A call to it goes to the server by its own name. A call to a proxied tool the agent's role
doesn't allow, or to one of orbit's tools it lacks, is refused (`roles.coder doesn't allow
github__create_issue.`), and the refusal is recorded on the agent's span. A role without `mcp`
sees orbit's tools for its role, and nothing is connected to for it. An agent's tools are fixed
for its run.

## Connections

Orbit connects to a server the first time an agent's tool list or call needs it, keeps the tools
it offers for as long as the connection lasts, and closes the connection once it has gone
`idle_minutes` without calls; the next call connects again. A `shared` server has one connection
for the workspace, started in a neutral directory of its own in the state directory
(`mcp/<workspace id>/<server>`), so no agent's server edits your checkout. With `shared = false`,
each agent gets its own, started in the agent's own workspace directory, and stopped when the
agent's run ends.

A server started by a `command` is a process of orbit's, given only `PATH` and `HOME` from orbit's
environment and then its `env`, its `$NAME` and `${NAME}` references filled in from orbit's
environment, else `credentials.toml`, as it starts (see [MCP credentials](mcp-credentials.md)); a
variable that isn't set fails the start (`GITHUB_TOKEN isn't set in orbit's environment or
credentials.toml.`). A server at a `url` is reached over streamable HTTP and sent its `headers`
with every request, their references filled in the same way as orbit connects, a variable that
isn't set failing the connection with the same message. Agents never see these values, and orbit
puts them in no log or span. Connecting, and a call, waits at most the server's
`timeout_seconds`.

## Failures

On first connecting to a server, orbit gives a notice for each tool a role's list names that the
server doesn't offer (`github offers no tool create_isue, which roles.coder.tools.mcp names.`);
agents never see that tool. A server that fails to start, crashes, doesn't answer in time, drops
the connection or sends a reply orbit can't read fails the call with the reason, and its
connection is dropped, so the next call starts it afresh. So does a server at a `url` that refuses
the connection, fails the TLS handshake or answers with an HTTP error status; one answering 401 or
403 says so (`MCP server semgrep refused orbit's credentials (HTTP 401).`). The first failure gives
a notice (`MCP server github failed: it exited with status 1. Agents' calls to it return errors
until it starts.`), and the failures after it none, until a call it answers ends the streak.

When an agent's run ends, its calls in flight are cancelled; when the workspace closes or orbit
exits, every connection is closed, the servers orbit started are stopped (terminated, then
killed), and the calls in flight are answered with an error. If listing the proxied tools fails
unexpectedly, orbit reports the error and the agent still gets its orbit tools, with none proxied.

Each proxied call records an `orbit.mcp.call` span with its server, tool and outcome, never its
arguments or results (see [Agent spans](../telemetry/agent-spans.md)). The
[tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.

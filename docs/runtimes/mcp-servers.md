---
type: concept
title: MCP servers
description: The external MCP servers a project declares in [mcp.<name>] tables for its roles, their fields, their names, and what's refused as the configuration loads.
covers:
  - src/orbit/agent/domain/mcp_servers.py
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/domain/skipped_settings.py
---

# MCP servers

A project declares the external MCP servers its roles may use in `.orbit/config.toml`, an
`[mcp.<name>]` table each, and a role's `[roles.<name>.tools]` names those its agents may use (see
[What a role's agents may use](role-tools.md)). Orbit connects to them itself and offers the
allowed tools as its own, so every runtime is held to the same list and every call is traced (see
[Proxied tools](proxied-tools.md)). A server is started by its `command`, or reached at its `url`
over streamable HTTP.

```toml
[mcp.github]
command = ["github-mcp-server", "stdio"]
env = { GITHUB_TOKEN = "$GITHUB_TOKEN" }
approve = ["create_issue"]

[mcp.semgrep]
url = "http://127.0.0.1:3010/mcp"
headers = { Authorization = "Bearer ${SEMGREP_TOKEN}" }

[roles.coder.tools]
mcp = ["semgrep", { server = "github", tools = ["get_issue", "list_issues", "create_issue"] }]
```

## A server's fields

- `command`, the program that starts it and its arguments, as a list, or `url`, the HTTP or HTTPS
  URL of one already running: exactly one of them. A `url` is `https`, or plain `http` only to
  this machine (`localhost` or a loopback address such as `127.0.0.1`), so credentials never cross
  the network in the clear.
- `env`: its environment variables, a table.
- `headers`: the HTTP headers sent with every request to it, a table; only with `url`.
- `shared`: whether the agents share one connection to it, rather than each having its own;
  `true` by default.
- `idle_minutes`: how long a connection it's idle on is kept, `10` by default.
- `timeout_seconds`: how long a call to one of its tools may take, `300` by default.
- `approve`: which of its tools' calls wait for your approval: none (`false`, the default), all
  (`true`), or those a list names (see [Approving calls](approving-calls.md)).

A value in `env` or `headers` may reference a variable as `$NAME` or `${NAME}`, which orbit fills
in from its own environment when it starts or connects to the server, else from
`credentials.toml` in the config directory (see [MCP credentials](mcp-credentials.md)); text
without a reference is passed as it is. So the file names a secret rather than holding its value.

## What's refused

A server's name is a plain name of at most 64 letters, digits, `-` and `_`, without `__`, which
parts a server's name from its tools' in the names agents see, not ending in `_`, which would blur
where that `__` is, and isn't the name of one of orbit's tools. Anything else is refused as the
configuration loads, naming the server and the file: a name that breaks those rules
(`mcp.get_task: get_task is one of orbit's tools; give the server another name`), both `command`
and `url` or neither (`mcp.github: a server has either a command or a url`), plain `http` to
another machine (`mcp.semgrep: url must use https unless it's on this machine.`), or `headers`
with a `command`. A field a project's server doesn't have is skipped with a warning instead, and
holds the server's calls for your approval (see
[Settings Orbit doesn't know](#settings-orbit-doesnt-know) below, and
[Settings Orbit doesn't know](../configuration/project-config.md#settings-orbit-doesnt-know) for
the project's file). Refused too is a role naming a server that isn't declared
(`roles.coder.tools.mcp: nope isn't a declared MCP server; the declared ones are github,
semgrep.`), the same server twice, or an empty `tools` list. A tool `approve` lists must be one
some role allowing the server can call: when every role allowing it lists its tools and none
lists that one, it's refused (`mcp.github.approve: create_issue isn't a tool any role allowing
github lists; they list get_issue.`).

## Settings Orbit doesn't know

A key Orbit doesn't know in a declared server's `[mcp.<name>]` table, or in an entry of a project
role's `tools.mcp` that names it, is skipped as any unknown key of `.orbit/config.toml` is (see
[Settings Orbit doesn't know](../configuration/project-config.md#settings-orbit-doesnt-know)), and
every call to that server waits for your approval, as with `approve = true`, until the file is
fixed: a misspelled `approve` would otherwise let calls run without asking, and a misspelled
`tools` in a grant would open all the server's tools. A setting from a newer version holds the
server the same way until Orbit is updated. Each of its skipped keys' warnings says so:
`.orbit/config.toml: Orbit doesn't know mcp.github.aprove, so it's skipped. Check the spelling, or update Orbit if a newer version added it. Every call to github waits for your approval until this is fixed.`
Servers no skipped key concerns keep their `approve` as written, and a grant naming a server
that isn't declared is still refused. A grant inside a role table skipped whole, for a role Orbit
doesn't know (see
[A project's own roles](../configuration/project-roles.md#a-role-orbit-doesnt-know)), grants
nothing, so it holds no server.

## Layers and reloading

`tools.mcp` is merged across the layers as one field, as a role's others are. Your `config.toml`
may set a declared server's `command`, `url`, `env` and `headers` for your machine (see
[Your machine's MCP servers](user-mcp-servers.md)). Orbit reads the servers as it opens the
workspace, so a change takes effect the next time it opens, as the rest of the configuration does.
`orbit config show mcp` lists each server's fields with their layers (see
[Seeing the configuration in effect](../configuration/config-show.md)).

The [tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.

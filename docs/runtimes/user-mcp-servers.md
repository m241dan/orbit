---
type: concept
title: Your machine's MCP servers
description: The [mcp.<name>] tables of your own config.toml, which point a server the project declares at your machine's copy, and what they can't do.
covers:
  - src/orbit/agent/domain/mcp_servers.py
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/external/user_config.py
---

# Your machine's MCP servers

An MCP server the project declares (see [MCP servers](mcp-servers.md)) may be pointed at your
machine's copy: an `[mcp.<name>]` table in your `config.toml` sets its `command`, `url`, `env` and
`headers`, each replacing the project's value; setting `command` or `url` replaces how the server
is reached, so the project's other one is dropped, and setting `command` drops the project's
`headers` too, as only a `url` takes them:

```toml
[mcp.github]
command = ["/opt/bin/github-mcp", "stdio"]
```

It sets nothing else of a server: any other field is refused, naming it and that it belongs in the
project's `.orbit/config.toml`, one this version of orbit doesn't know too, as your `config.toml`
isn't read the way the project's file is, where such a field is skipped (see
[Settings Orbit doesn't know](../configuration/project-config.md#settings-orbit-doesnt-know)). Nor can it add a server: one the project doesn't declare is
refused (`mcp.other: the user config can't add servers; declare it in .orbit/config.toml.`), after
your `config.toml`'s path, as roles would fail on machines without it. A personal role naming a
server the project doesn't declare is refused the same way, naming the role (see
[Your personal roles](../configuration/personal-roles.md)).

Your `config.toml` is read as the rest of it is (see
[Your machine's model, effort and runtime](../configuration/user-layer.md)), and
`orbit config show` names your `config.toml` as the layer of each field it overrides (see
[Seeing the configuration in effect](../configuration/config-show.md)). The
[tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.

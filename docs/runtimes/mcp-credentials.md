---
type: concept
title: MCP credentials
description: Where the variables MCP servers' env and headers reference come from, orbit's environment, else a private credentials.toml in the config directory.
covers:
  - src/orbit/agent/domain/credentials.py
  - src/orbit/agent/application/credentials.py
  - src/orbit/agent/external/credentials_file.py
  - src/orbit/agent/external/environment_credentials.py
  - src/orbit/protocol/privacy.py
---

# MCP credentials

A value in an MCP server's `env` or `headers` may reference a variable as `$NAME` or `${NAME}`
(see [MCP servers](mcp-servers.md)), which orbit fills in from its own environment when it starts
or connects to the server, else from `credentials.toml` in the config directory (see
[Where orbit keeps things](../storage/where.md)).

`credentials.toml` is a flat table of strings, one per variable:

```toml
GITHUB_TOKEN = "ghp_..."
SEMGREP_TOKEN = "..."
```

A variable set in orbit's environment wins over the file, which is read only for a variable the
environment doesn't set. Orbit reads the file afresh each time it starts or connects to a server
that needs it, so an edit applies to the next start without restarting orbit, keeps nothing of it
past that start, and puts its values in no log, span or agent's environment.

## A private file

The file must be readable and writable by you alone (`chmod 600`), in a directory others can't
write to; a missing file is no error, whoever can write to its directory. A file your group or
others can reach at all, even one only they can execute, is refused, and nothing is read from it
(`/home/you/.config/orbit/credentials.toml must be private: chmod 600 it.`), as is one that isn't
valid TOML, naming the file and the line, or that holds a value that isn't a string, naming its
key. A refused file fails the start of each server needing a variable the environment doesn't
set, saying both why (`MCP server github failed: GITHUB_TOKEN isn't set in orbit's environment or
credentials.toml. /home/you/.config/orbit/credentials.toml must be private: chmod 600 it.`), with
a notice to the workspace once per failure streak, like other server failures (see
[Proxied tools](proxied-tools.md)).

The [tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.

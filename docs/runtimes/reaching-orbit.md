---
type: concept
title: How agents reach orbit
description: Orbit's MCP server on 127.0.0.1, the unguessable token each agent calls it with, and when the token is revoked.
covers:
  - src/orbit/agent/external/mcp_host.py
  - src/orbit/agent/domain/agents.py
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/agent/domain/inherited_env.py
  - src/orbit/agent/external/kiro_agents.py
---

# How agents reach orbit

Orbit starts its MCP server the first time an agent starts, on a random port on `127.0.0.1`. Each agent
gets its own unguessable token, sent as `Authorization: Bearer …` with every call; orbit ignores calls
whose token it didn't issue, and revokes a token when its agent's run ends.

On Claude Code, the token is passed to the CLI in the `ORBIT_AGENT_TOKEN` environment variable,
which the MCP config references, so it never appears in the process list (see
[Running agents on Claude Code](claude.md)). On Kiro, it's in the agent's config, readable by you
alone (see [Kiro's agent configs](kiro-agent-configs.md)); each turn writes a new config with a new
token, and a resumed session is re-pointed to it with `session/set_mode` (see
[Running agents on Kiro](kiro.md)).

Orbit's server is the only one an agent is given: the external servers a role may use are proxied
through it (see [Proxied tools](proxied-tools.md)), and the tools an agent may call on it are its
role's (see [What a role's agents may use](role-tools.md)).

---
type: concept
title: Kiro's agent configs
description: The agent config orbit writes for each Kiro agent's run, with its prompt, orbit's MCP server and the tools its workspace level and web access allow, and when it's removed.
covers:
  - src/orbit/agent/external/kiro_agents.py
---

# Kiro's agent configs

Kiro takes an agent's prompt, MCP servers and tools from its agent config, so
orbit writes one for each agent's run, `~/.kiro/agents/orbit-<agent id>-<random hex>.json`, named
for that run alone, so runs in other workspaces or projects never share or shadow it, readable by
you alone as it holds the agent's token, just before the agent starts, and removes it when the
agent ends, cancelled or crashed included; one a crash of orbit itself left behind is removed a day
later, the next time orbit starts its Kiro runtime.

The config's prompt is orbit's rules and then the role's
instructions with the agent's skills (see [Delivering skills](../skills/delivery.md)), as Claude's
agents get them; its only MCP server is orbit's, by URL with the
agent's token (`includeMcpJson` is off, so no `mcp.json` of yours or the workspace's adds
others); and its tools are the orbit tools the role is granted, each named `@orbit/<tool>` (such
as `@orbit/get_task`), so, as on Claude, the agent isn't offered orbit's others, and the built-ins
the agent's workspace level and web access allow, all trusted up front:

- `none`: the role's orbit tools alone.
- `read`: the role's orbit tools and Kiro's read-only built-ins, `read`, `glob` and `grep`,
  which read and search files but neither write them nor run commands.
- `write`: those and `write`, which creates and edits files.
- `shell`: the role's orbit tools and every built-in (`@builtin`), which edit files and run
  commands without asking; without web access, every built-in but the web's and the experimental
  ones, named one by one.

With web access, `web_search` and `web_fetch` are added at `none`, `read` and `write`. The levels
themselves are in [Workspace levels and web access](workspace-levels.md).

The [Kiro runtime plan](../plans/00032-feature-kiro-runtime.md) records the requirements.

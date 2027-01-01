---
type: concept
title: Kiro's agent configs
description: The V3 agent config orbit writes into each Kiro agent's turn container, with its prompt, model, orbit's MCP server and the selectors and permission rules its workspace level and web access give.
covers:
  - src/orbit/agent/external/kiro_agents.py
---

# Kiro's agent configs

Kiro takes an agent's prompt, MCP servers and tools from its agent config, so
orbit writes one for each turn into the turn's container (see
[How a turn runs in a container](../habitats/runs.md)), as a home file,
`~/.kiro/agents/orbit-<agent id>.json` (`name_contained_config`; the container is the turn's own,
so no other run shares the name), and nothing is written on the machine orbit runs on. Configs an
older orbit left in your own `~/.kiro/agents`, `orbit-<agent id>-<random hex>.json`, are removed a
day after they were written, the next time orbit starts its Kiro runtime.

The config is in the format of Kiro's V3 engine. Its prompt is orbit's rules and then the role's
instructions with the agent's skills (see [Delivering skills](../skills/delivery.md)), as Claude's
agents get them; its only MCP server is orbit's, by URL with the agent's token (`includeMcpJson`
is false, so no `mcp.json` of yours or the workspace's adds others); the URL is the forwarder's on
the container's loopback, `http://127.0.0.1:47801/mcp`, not the gateway's, as Kiro takes a tool
server only over `https` or over `http` to a loopback host, and `build_kiro_acp_agent_config`
raises `ToolAddressRefused` with `refuse_kiro_mcp_url`'s reason, writing no config, for an address
Kiro wouldn't take (see [How agents reach orbit](reaching-orbit.md)); its `model` is the agent's,
when it has one, and left out otherwise, so Kiro picks with `auto`. Its tools are the orbit tools
the role is granted, each named `@orbit/<tool>` (such as `@orbit/get_task`), so, as on Claude, the
agent isn't offered orbit's others, each allowed by an `mcp` rule in `permissions.rules` matching
exactly `orbit/<tool>`, and the selectors and rules the agent's workspace level and web access
give, so they're trusted up front:

- `none`: the role's orbit tools alone.
- `read`: the `read` selector, Kiro's tools that read and search files but neither write them nor
  run commands, with an `fs_read` allow rule.
- `write`: those and the `write` selector, which creates and edits files, with an `fs_write`
  allow rule.
- `shell`: every built-in (`@builtin`), which edit files and run commands without asking, with a
  `builtin` allow rule; without web access, deny rules for `web_fetch` and `web_search` too.

With web access, the `web` selector and allow rules for `web_fetch` and `web_search`, which Kiro
treats apart, are added at `none`, `read` and `write`. A role with web access is granted orbit's `fetch_page` in place of Kiro's own fetching, so `web_fetch` is never
allowed: its config gets a deny rule for it instead, at every level, and `web_search`, which runs
in AWS rather than from the client, is allowed as before (see
[Fetching pages](../habitats/network.md#fetching-pages)). A permission Kiro asks for anyway, for a
tool the config didn't allow, is rejected (see [Running agents on Kiro](kiro.md)). The levels
themselves are in [Workspace levels and web access](workspace-levels.md).

In a workspace `[habitats] pod_commands` lists, a `shell`-level agent, such as the coder, is
launched at `write` instead: its config has the `read` and `write` selectors and no `@builtin`,
so no shell, and its tools include `@orbit/run_command`, with which it runs commands in a Forge
pod (see [What a role's agents may use](role-tools.md#running-commands-in-a-forge-pod)). An
unlisted workspace's config is as it was.

The [Kiro runtime plan](../plans/00032-feature-kiro-runtime.md) records the requirements, and the
[ACP runtime plan](../plans/00057-feature-acp-runtime.md) the V3 configs.

---
type: concept
title: What a role's agents may use
description: A role's [roles.<name>.tools] table, orbit's tools, the workspace level, web access and MCP servers, merged across the layers field by field.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/tools.py
  - src/orbit/agent/application/desk.py
  - src/orbit/agent/domain/verification.py
  - src/orbit/cli/options.py
  - src/orbit/tui/view/settings.py
---

# What a role's agents may use

What a role's agents may use is its `[roles.<name>.tools]` table:

- `orbit`: the orbit tools its agents may call, the Tools column of the built-in roles' table (see
  [Roles](../configuration/roles.md)); left out of a role of your own, `get_task`,
  `complete_task`, `report_progress` and `give_up`. Every role also has `read_skill`, which it
  mustn't list. The coder's `needs_habitat` is granted only while habitats are enabled; with
  them off, no role has it (see [Habitat needs](../habitats/needs.md)). Its `send_to_peer`,
  `check_peer` and `request_contract_change` are granted only to an agent whose task is a side
  of a working pair, or fixes one, while habitats are enabled (see
  [Paired tasks](../habitats/pairs.md#peer-mail)). The planner's `propose_paired_task` and
  `revise_contract` are granted only while habitats are enabled too; with them off, no role has
  them (see [Proposing a pair](../habitats/pairs.md#proposing-a-pair)). `fetch_page` comes with
  `web`: while habitats are enabled, every role with web access is granted it, in place of its
  runtime's own page fetching, and with them off no role has it (see
  [Fetching pages](../habitats/network.md#fetching-pages)); a role mustn't list it either.
- `workspace`: what its agents may do in their workspace, its **workspace level**: `none`, `read`
  (the default), `write` or `shell` (see the levels under
  [Workspace levels and web access](workspace-levels.md)). The `coder`, the
  `experimenter`, the `overview-writer` and the `habitat-builder` have `shell`, every other
  built-in role `read`.
- `web`: whether its agents may search and fetch the web, `true` by default, as it is for every
  built-in role. While habitats are enabled, they fetch pages with orbit's `fetch_page` alone.
- `mcp`: the external MCP servers its agents may use, none by default, each declared in an
  `[mcp.<name>]` table (see [MCP servers](mcp-servers.md)): a server's name for all its tools, or
  `{ server = "github", tools = ["get_issue", "list_issues"] }` for the tools it lists.

The workspace level and web access are set apart, so an agent at any level may have the web or
not, and `workspace = "none"` may still have the web or MCP servers. Each is merged across the
layers on its own, as a role's other fields are, so a project can set one and keep the rest: this
keeps the reviewer's orbit tools and web access, and takes away its workspace:

```toml
[roles.reviewer.tools]
workspace = "none"
```

## The old forms

The `tool_access` and the list of orbit's tools in `tools` that roles had before are refused as
the configuration loads, in the project's `.orbit/config.toml` or your `config.toml`, a line for
each showing the new form: `roles.coder.tool_access is gone; write [roles.coder.tools] workspace
= "shell", web = true.` (`off` was `workspace = "none", web = false`, `restricted` was `workspace
= "read", web = true` and `full` was `workspace = "shell", web = true`), and `roles.coder.tools
is now a table; write [roles.coder.tools] orbit = ["get_task", "complete_task"].`

## Tasks and sessions

A role's workspace level and web access are the defaults for tasks orbit queues in it. `--tools`
on `orbit chat` sets the level new tasks start with, `none`, `read`, `write` or `shell`, and
`--web` or `--no-web` their web access; `ctrl+l` picks the level, keeping their web access. The
TUI shows a task's or a conversational role's as the level followed by ` + web` with web access,
as in `read + web`. A task at the level `none` can't change files, so it isn't verified.

## Calls a role doesn't allow

An agent calling a tool its role doesn't have gets an error reply (the CLI only allows its role's
tools, too, and orbit's others are disallowed so the agent doesn't see them). A role asking for a
workspace level or web access its runtime can't give is refused as the configuration loads (see
[A role's runtime](../configuration/runtime.md)), and `workspace = "checkout"` can't have a level
that edits files (see [Rules across a role's fields](../configuration/role-rules.md)).

The [tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.

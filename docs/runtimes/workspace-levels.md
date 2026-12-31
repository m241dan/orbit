---
type: concept
title: Workspace levels and web access
description: The four workspace levels, none, read, write and shell, and web access, as Claude Code's tools and modes give them, a shell level launched at write with run_command in a workspace pod_commands lists, the older tool access they map to, and picking them for a session.
covers:
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/protocol/models.py
  - src/orbit/agent/domain/command_places.py
---

# Workspace levels and web access

What an agent may use is its **workspace level** and whether it has **web access**, set apart, so
an agent at any level may have the web or not. The levels, each allowing what the one before it
does:

- `none`: no built-in tools for the workspace; agents have only orbit's tools (`--tools ""`), or
  only `WebSearch` with web access (`--tools "WebSearch"`, allowed), with orbit's `fetch_page`
  in place of `WebFetch` (see below).
- `read` (default): read and search the workspace. Agents start in Claude Code's `--restricted`
  mode, which removes Bash and the other tools that run code and ignores your user, project and
  local settings files; `Read`, `Glob` and `Grep` are allowed, with `WebSearch` with web access,
  and `Edit`, `Write` and `NotebookEdit` are disallowed. `WebFetch` isn't allowed, as
  `--restricted` disables it. The project's `CLAUDE.md` still loads: `--restricted` skips it, so
  orbit names the agent's directory with `--add-dir` and sets
  `CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD=1`. `--restricted` also confines the file tools to
  the directories named, so orbit names the planner's uploads and a pair's contract the same way.
- `write`: also edit files, but run no commands. As at `read`, under `--restricted`, with `Edit`,
  `Write` and `NotebookEdit` allowed too and approved as they come (`--permission-mode
  acceptEdits`), and `Bash`, `PowerShell` and `Monitor`, which run commands, disallowed.
- `shell`: also run commands. Every tool call is auto-approved (`--permission-mode
  bypassPermissions`), so Claude can edit files and run commands without asking.

In a workspace `[habitats] pod_commands` lists (see [Habitat settings](../habitats/settings.md)),
an agent at the `shell` level has no shell of its own: it's launched at the `write` level, with
orbit's `run_command` tool, which runs any shell command line in a fresh Forge pod sharing the
project folder (see [What a role's agents may use](role-tools.md#running-commands-in-a-forge-pod)).
Its turn then starts from the bootstrap slice and holds `agent_memory_mb`, as a `write` level's
does. One rule, `choose_command_place` in `orbit.agent.domain.command_places`, says from the
level, the workspace and `pod_commands` how an agent runs commands: not at all (`none`, `read`
and `write`), in its own shell (`shell`, unlisted) or with `run_command` in a pod (`shell`,
listed); `choose_launch_level` gives the level it's launched at, and `choose_launch_tools`
the tools its launch adds, `run_command` for a pod only. Whether a workspace is listed is
`is_pod_workspace`, the one predicate `choose_command_place`, the recipe rules
(`choose_recipe_asker`) and the host's `WorkRecipes` all ask. The desk is given `pod_commands`
when it's built (`DeskWorkspace.pod_commands`), keeps the place each agent's launch chose, and
opens an agent's pod commands (`AgentDesk.enter_commands`) by that place, or, for a run whose
commands open before its launch, chooses it then and keeps it for the launch. A level the user picks applies
the same way: a `shell`-level task in a listed workspace runs at `write` with `run_command`. In
an unlisted workspace, or while `pod_commands` is empty, as it is by default, every launch is as
it was.

Without web access, `WebSearch` and `WebFetch` are disallowed at every level. An agent with web
access is granted orbit's `fetch_page` in its place, so `WebFetch` is
disallowed at every level too, and at `none` it gets `--tools "WebSearch"` alone; `WebSearch`,
which runs inside the model's call, is unchanged (see
[Fetching pages](../habitats/network.md#fetching-pages)).

Older frontends and saved sessions speak of **tool access** instead, which orbit maps both ways: `off` is `none`
without web, `restricted` is `read` with web and `full` is `shell` with web; `write` reads as
`full` to them. A role sets its level and web access in its `[roles.<name>.tools]` table (see
[What a role's agents may use](role-tools.md)); every shipped role but the
`lessons-writer`, the `scenario-writer` and the `arbiter` has web, and every one has `read` or
`shell` but the forge smith (`habitat-builder`), which has `write`. On Kiro, the levels name Kiro's own built-ins (see
[Kiro's agent configs](kiro-agent-configs.md)).

## Picking them for a session

A frontend picks them with `UpdateSettings`, the web app with the keys below (see
[The web app's settings](../web/settings.md)). A model picked with `ctrl+o` applies from the planner's next prompt and keeps its conversation
(with `default` picked, the planner uses `[roles.planner] model` if the config sets one), as does
an effort picked with `ctrl+y`; the workspace level picked with `ctrl+l` is what new tasks start
with in the task editor, keeping their web access. On another conversational role's tab, the three
pick that role's settings instead, leaving the planner's as they were. All are saved with the
session. `ctrl+l` does not change the planner's own level, which its role's tools give
(`[roles.planner.tools] workspace` in `.orbit/config.toml`, `read` by default).

The [tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.

---
type: concept
title: Where orbit keeps things
description: Every place orbit keeps its files, from the repository and its git directory to the state and config directories.
covers:
  - src/orbit/agent/external/directories.py
  - src/orbit/agent/external/temp_dirs.py
  - src/orbit/agent/external/run_file.py
  - src/orbit/agent/external/kiro_agents.py
  - src/orbit/agent/external/git_mirror.py
  - src/orbit/agent/external/git_checkouts.py
---

# Where orbit keeps things

| Home | Where | What |
|---|---|---|
| The repository | your checkout | your code, which agents change only through commits orbit lands |
| `.git/orbit` | the repository's git directory | the coder's worktree, the snapshots reviews and roles working on a `snapshot` run in, what earlier runs left there and `workspace.lock`, which says which orbit owns the repository (`.orbit/workspace.lock` outside git; see [Owning the repository](../workspaces/owning-the-repository.md)) |
| Temporary directories | the system's temporary directory | `orbit-agent-…`, the empty directory each run of a role whose `workspace` is `none` works in, removed after it (see [Where a role works](../configuration/role-workspaces.md)) |
| The store | the state directory | `orbit.db`, the saved sessions, their event logs, the super review count, the record moves and the schedules' last-fired times of every repository, `locks/`, and `fallback/` for events a failed write left unsaved (see [Storage failures](storage-failures.md)) |
| Mirrors and checkouts | `mirrors/` and `checkouts/` in the state directory | only with [`[habitats] enabled`](../habitats/settings.md): each workspace's bare mirror at `mirrors/<workspace-id>.git` and its shared checkouts at `checkouts/<workspace-id>/<name>`, the coder's tree among them as `checkouts/<workspace-id>/coder` (see [Mirrors and checkouts](../habitats/mirrors.md)) |
| Config files | `.orbit/config.toml` in the repository | the verification steps, setup, roles and limits, committed with your code |
| User config | `config.toml` in the config directory | your own settings for every repository, such as `[storage]`, `[server]`, `[remotes]`, `[telemetry]`, `[habitats]`, and in `[roles]` your machine's model, effort and runtime for roles, the planner's depth, and your personal roles, with the instructions files they name, and in `[runtimes]` the aliases of each runtime's models |
| The token | `token` in the config directory | what frontends show `orbit serve` to connect (see [The token](../serving/token.md)) |
| MCP credentials | `credentials.toml` in the config directory | the values MCP servers' `$NAME` references are filled from when orbit's environment doesn't set them, readable and writable by you alone (see [MCP credentials](../runtimes/mcp-credentials.md)) |
| Certificates | `certs/` in the config directory | the CA, server and client certificates and keys `orbit certs` makes for TLS and mutual TLS (see [Certificates](../serving/certificates.md)) |
| The run file | `run/server.json` in the state directory | where the `orbit serve` running on that state directory listens, beside `run/serve.lock`, which that serve holds |
| Runtime-owned | `~/.claude` | Claude Code's own: your login, read for usage limits, and the agents' conversations |
| Kiro agent configs | `~/.kiro/agents` | `orbit-<agent id>-<random hex>.json`, the temporary config each Kiro agent runs with, readable by you alone as it holds the agent's token; written just before the agent starts and removed when it ends, while ones left behind for over a day are removed when orbit next starts its Kiro runtime |

## The state directory

The state directory is `--state-dir`, else `$ORBIT_STATE_DIR`, else `$XDG_STATE_HOME/orbit`, else
`~/.local/state/orbit`. Orbit creates it readable by you alone, and `orbit.db` likewise. One
database serves every repository you run orbit in, each with its own sessions, found by the
repository's path (see [The SQLite store](sqlite-store.md)). Session locks are lock files in
`locks/` there, so two orbits on one repository keep out of each other's sessions only when they
share the state directory.

## The config directory

The config directory is `--config-dir`, else `$ORBIT_CONFIG_DIR`, else `$XDG_CONFIG_HOME/orbit`,
else `~/.config/orbit`. Its `config.toml` is optional, every setting having a default; `orbit
init --user` starts one from
[`reference/user-config.toml`](../../src/orbit/agent/external/reference/user-config.toml), shipped
with orbit, every setting commented out at its default (see
[Your own `config.toml`](../configuration/user-reference.md)), and
`orbit serve` writes that one when there's none (see
[The default user config](../serving/default-user-config.md)); `orbit chat` never does.
Its `[storage]` table sets how much of each session the store keeps (see
[How much the store keeps](storage-settings.md)).

---
type: concept
title: .orbit/config.toml
description: The project's own configuration file, what it can change, when orbit reads it and how it refuses an invalid one.
covers:
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/domain/config_errors.py
  - src/orbit/agent/external/config_file.py
---

# `.orbit/config.toml`

Each project brings its own verification steps, worktree setup, roles and limits in its
`.orbit/config.toml`; without one, nothing is verified and no setup runs. A project can change its
roles (see [A project's own roles](project-roles.md)), orbit's limits, its verification steps (see
[Verification steps](../verification/steps.md)), its worktree setup (see
[Where tasks run](../tasks/worktree.md)), its triggers (see [Changing and adding triggers](../triggers/configuring.md)),
its skills (see [A project's skills](../skills/project-skills.md)) and the MCP servers its roles may use (see
[MCP servers](../runtimes/mcp-servers.md)) there.

Every setting a project can change, with its default and what it does, is in orbit's reference
config, which `orbit init` writes to `.orbit/config.toml`, every setting commented out at its
default for you to uncomment what you change (see [The reference config](reference-config.md)).
Orbit's own [`.orbit/config.toml`](../../.orbit/config.toml) is the worked example: the reference
with orbit's eleven task checks, its Benchmarks step in the `bench` check set and its web browser
tests in the `browser` set and its full-stack test in the `stack` set, each run by its trigger, the `browser-report` and `stack-report` triggers reporting a failed run to the `tests-reviewer`, and its setup (`sh tools/setup-worktree.sh`, syncing
Python's and the web app's packages and fetching headless Chromium) filled in, under its own
comments on why.

Some settings belong to your machine rather than the project: your own `config.toml` sets the
model, effort and runtime of orbit's roles (see
[Your machine's model, effort and runtime](user-layer.md)) and how an MCP server is reached (see
[Your machine's MCP servers](../runtimes/user-mcp-servers.md)), and `[runtimes]` is yours alone: a
project's `.orbit/config.toml` setting it is refused (`runtimes: Extra inputs are not permitted`).

## Reading it

`orbit chat` reads `.orbit/config.toml` at startup, and `orbit serve` at startup and as a frontend
adds a workspace; each refuses an invalid one, naming each problem by its key, with list entries
counted from 1 as in `orbit config show` (for example `roles.coder.tools.workspace: Input should be
'none', 'read', 'write' or 'shell'`, or `verification.steps.1.command: Field required` for a first
step without a command). An invalid one stops `orbit chat` with status 2, and makes a workspace
`orbit serve` can't open. Resetting the planner reads its role again (see
[Resetting the planner](../planning/resetting.md)), and a landed change to the steps, sets, setup
and triggers applies from the next task on (see
[Checks reloaded on landing](../verification/reloading-checks.md)).

## A later version's settings

The settings of a later version of orbit, which the reference config shows commented out, are
refused while uncommented, naming the first: a `[models.<name>]` table, as in `[models.local]
isn't supported by this version of orbit yet; it's in the reference config for a later version.
Leave it commented out.`

`orbit config show` prints every setting in effect and where it came from (see
[Seeing the configuration in effect](config-show.md)).

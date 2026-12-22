---
type: concept
title: Your machine's model, effort and runtime
description: The [roles] tables of your own config.toml, which set orbit's roles' model, effort, runtime and the planner's depth on your machine, and how the layers resolve.
covers:
  - src/orbit/agent/domain/layers.py
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/external/user_config.py
---

# Your machine's model, effort and runtime

Which models, how much effort and which runtimes a machine can run is yours to say, not each
project's: the `[roles]` table in your `config.toml` in the config directory (see
[Where orbit keeps things](../storage/where.md)) sets `model`, `effort` and `runtime` for every
role, and a `[roles.<name>]` table sets them for one role, in every repository orbit runs in.
`[roles.planner]` may also set the planner's `depth` (see
[How deep the planner asks](../planning/depth.md)):

```toml
[roles]
model = "haiku"     # every role's model
effort = "low"      # every role's effort
runtime = "claude"  # every role's runtime

[roles.planner]
model = "opus"      # the planner's
depth = "product"   # how deep the planner asks
```

## The layers

Each of a role's fields comes from the most specific place that sets it: the project's
`.orbit/config.toml` for that role, then your `[roles.<name>]`, then your `[roles]`, then the roles
shipped with orbit, then orbit's defaults. So above, every role runs on `haiku`, the super-review
lenses' `opus` from the package included, unless the project sets a role's model; the planner runs
on `opus` unless the project sets the planner's; and a project's `[roles.planner] model = "sonnet"`
wins over both. Without a `[roles]` table, roles are just the project's over orbit's. A
`[roles.<name>]` table that sets only `model`, `effort` and `runtime` for a role neither orbit nor
the project has changes nothing; one that sets any other field defines a personal role (see
[Your personal roles](personal-roles.md)). A run's `--runtime` sits between your `[roles]` and any
role's own runtime (see [A role's runtime](runtime.md)).

The planner's `depth` is the one exception: yours wins over the project's, so above the planner
asks at `product` depth even if the project sets `[roles.planner] depth = "technical"`. A
project's depth is only a default for those who haven't set their own;
`orbit config show roles.planner.depth` names the file the depth in effect came from.

## What it may set

Only `model`, `effort` and `runtime` of orbit's own roles, and the planner's `depth`, belong to
your machine: any other field of one, such as `[roles.coder] verify = false`, is refused, naming
the file, the key and that it belongs in the project's `.orbit/config.toml`, so your machine can't
turn off a project's verification; so is any other field in `[roles]` itself. `depth` in
`[roles]`, or in a `[roles.<name>]` for any role but the planner, built in or your own, is
refused, naming the file and the key (`roles.coder.depth: depth applies only to the planner`).
`effort` takes the levels a role's does, and `depth` takes `technical`, `behaviour`, `product`,
`auto` and `autonomous`; any other value of either is refused, listing them; `runtime` takes the runtimes this version of
orbit knows, and any other is refused, naming the key (`roles.runtime = "nope": this version of
orbit knows the runtimes claude, kiro.`). A `[roles.<name>]` table names its role as a project's
does, with a plain name of letters, digits, `-` and `_`, and one that doesn't is refused, naming
the file and the key. `[[skills]]` and `[triggers.<name>]` belong in the project's
`.orbit/config.toml` too, and are refused as a role's field is (see
[Mapping paths to skills](../skills/mapping.md) and [Changing and adding triggers](../triggers/configuring.md)).

Your `config.toml` also adds aliases to a runtime's models (see
[Models and their aliases](models.md)) and points the project's MCP servers at your machine's
copies (see [Your machine's MCP servers](../runtimes/user-mcp-servers.md)).

## When it's read

`orbit serve` reads your `config.toml`'s roles, with
the config directory of the account it runs as, as it opens each workspace it serves, and
an orbit running its backend in-process as it opens its workspace; both read
them again, with the project's, when the planner is reset. An invalid one is refused as an invalid
`.orbit/config.toml` is: it stops an orbit running its backend in-process with status 2, and makes a
workspace `orbit serve` can't open.

The project's role value beats yours, so a project's deliberate choice holds everywhere, while
your machine can't turn off its verification; the
[user layer and config show plan](../plans/00029-feature-user-layer-and-config-show.md) records
the requirements.

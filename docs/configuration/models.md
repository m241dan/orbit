---
type: concept
title: Models and their aliases
description: The aliases each runtime's models go by, adding your own in [runtimes.<name>.models], and how a role's or task's model is checked and resolved.
covers:
  - src/orbit/agent/domain/runtimes.py
  - src/orbit/agent/domain/role_runtimes.py
  - src/orbit/agent/external/instructions/runtimes.toml
  - src/orbit/agent/external/runtimes.py
---

# Models and their aliases

A model is an alias or a full id, and which names are which is up to the role's runtime. Each
runtime has a table of aliases, each resolving to the id its agents are given: orbit ships them in
`runtimes.toml`, beside the built-in roles' `roles.toml`: Claude's pass `fable`, `opus`, `sonnet`
and `haiku` through as they are, for Claude Code to resolve to the latest model of each family,
and Kiro's are `auto`, `sonnet` (`claude-sonnet-4.5`) and `haiku` (`claude-haiku-4.5`). Your
`config.toml` adds aliases, or changes what one resolves to, in a `[runtimes.<name>.models]` table
for a runtime this version of orbit knows:

```toml
[runtimes.claude.models]
fast = "claude-haiku-5-5"  # a new alias
opus = "claude-opus-5-5"   # opus pinned to one model
```

Any other name is a full id if its runtime says it looks like one: on Claude, one starting with
`claude-`, such as `claude-sonnet-5-5`, is given to Claude Code as it is; on Kiro, one of lowercase
letters, digits, dots and dashes with at least one dash, such as `glm-5`.

## Checking a role's model

A role's `model`, the project's or the one your `[roles]` or `[roles.<name>]` sets, must be an
alias or a full id its runtime takes, or the configuration is refused as it loads, naming the
role, the model and the aliases: `roles.reviewer.model = "sonet": the runtime claude takes the
aliases fable, opus, sonnet, haiku or a full id starting with "claude-".`, after the path of the
file that sets it; when your `config.toml` sets the role's runtime and the project doesn't set its
model, your `config.toml` is named, as it is when a role asks for what a runtime it sets can't do
in a field the project doesn't set (the project file is named for the fields it sets); a run's
`--runtime` stands in for your `[roles] runtime`, so refusals of roles running on it name your
`config.toml` followed by ` with --runtime <name>`, and your `config.toml`'s other errors name it
alone; your all-roles `[roles] model` is named once, as `roles.model`. A `[runtimes.<name>]` table
for a runtime this version of orbit doesn't know is refused, naming it (`runtimes.nope: this
version of orbit knows the runtimes claude, kiro.`), as is one setting anything but `models`.
`[runtimes]` is yours alone: a project's `.orbit/config.toml` setting it has it skipped with a
warning, never applied (see [Settings Orbit doesn't know](project-config.md#settings-orbit-doesnt-know)).

## Picking and running a model

The model pickers, `ctrl+o` and the task editor's **Model**, offer `default`, then the aliases of
the runtime's models, in order, each with the id it resolves to muted beside it when that's
another, as in `fast  claude-haiku-5-5`. A task you add or edit, or a conversational role's
settings, with a model its role's runtime doesn't take is refused, naming the aliases (`coder's
model "sonet" doesn't resolve: the runtime claude takes the aliases fable, opus, sonnet, haiku or a
full id starting with "claude-".`). An agent is launched with the id its model resolves to, so with
the table above a task on `fast` runs Claude Code with `--model claude-haiku-5-5`. A model that no
longer resolves, such as a task's saved with an alias you've since taken out of your
`config.toml`, or one `--model` gives, fails the agent's run as it starts, saying why. `--model`
takes an alias or a full id, and its help lists Claude's aliases.

## When the tables are read

orbit reads the alias tables once, as it opens the workspace, and keeps them until it restarts:
resetting the planner rereads your `config.toml`, aliases included, and refuses a model the tables
as they are now don't resolve, such as an alias you've taken out since; and the reread model must
also be one the tables orbit opened with resolve, so one they don't, such as an alias you've added
since, keeps the planner's role too, naming the model and the aliases.

The [runtime port plan](../plans/00031-feature-runtime-port.md) and the
[Kiro runtime plan](../plans/00032-feature-kiro-runtime.md) record the requirements.

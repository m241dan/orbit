---
type: concept
title: Kiro's models and effort
description: The aliases orbit gives Kiro, the full model ids it takes, and what happens to an effort a Kiro model ignores.
covers:
  - src/orbit/agent/external/kiro_acp_runner.py
  - src/orbit/agent/external/instructions/runtimes.toml
  - src/orbit/agent/domain/runtimes.py
  - src/orbit/agent/domain/effort_notes.py
---

# Kiro's models and effort

## Models

Orbit gives Kiro the aliases `auto` (Kiro picks a model as it goes), `sonnet`
(`claude-sonnet-4.5`) and `haiku` (`claude-haiku-4.5`); Kiro has no Opus or Fable, so `opus` and
`fable` aren't aliases on Kiro rather than quietly meaning another model. A role on Kiro with no
model passes none, and Kiro uses `auto`. Any of Kiro's models can be named by its full id, a name of
lowercase letters, digits, dots and dashes with at least one dash, such as `glm-5` or
`qwen3-coder-next` (`kiro-cli chat --list-models` lists those your login has). A bare word, such
as `opus`, is taken for a mistyped alias and refused as the configuration loads:
`roles.coder.model = "opus": the runtime kiro takes the aliases auto, sonnet, haiku or a full id
of lowercase letters, digits, dots and dashes, with at least one dash.`. That includes the built-in
super-review lenses' `opus`, so a `drift-reviewer` on Kiro needs a model of Kiro's
(`[roles.drift-reviewer] model = "sonnet"`). Your `config.toml`'s `[runtimes.kiro.models]` adds
aliases (see [Models and their aliases](../configuration/models.md)).

## Effort

Kiro takes every effort level, passed as a session starts, but whether it's used is up to the
model: Kiro says of each model whether it takes effort (`hasEffort`), and `auto` doesn't. An agent
given an effort on a model that takes none runs without it, and the conversation says so once for each role in a session (`kiro's model auto
ignores effort; coder runs without it.`), and again after orbit restarts or you switch sessions.
How a role's effort is set is in [Effort](../configuration/effort.md).

The [Kiro runtime plan](../plans/00032-feature-kiro-runtime.md) records the requirements.

---
type: concept
title: Settings
description: A Settings and its fields, the workspace levels and how they map to tool_access, UpdateSettings and the model choices, and SetPlannerDepth.
covers:
  - src/orbit/protocol/models.py
  - src/orbit/agent/application/settings.py
---

# Settings

A `Settings`, the session's or a task's, holds the `model` (`null` for the backend's default), the
`workspace_level`, the `web` access, the `tool_access` and the `effort` (`low`, `medium`, `high`,
`xhigh` or `max`, the levels the Claude CLI offers, or `null` for its default). `effort` was added
to version 2, defaulting to `null`, so an older peer's settings read as having none.

The `workspace_level` says what the agent may do in its workspace, each level allowing what the
one before it does: `none`, nothing (orbit's tools only); `read`, read and search it (the
default); `write`, also edit files, but run no commands; `shell`, also run commands. `web` (`true`
by default) gives it web access, apart from its level, so `none` with `web` is allowed. Both were
added to version 2 in place of `tool_access` (`off`, `restricted` or `full`), which a `Settings`
still carries for older peers, mapped both ways:

| `tool_access` | `workspace_level` | `web` |
|---|---|---|
| `off` | `none` | `false` |
| `restricted` | `read` | `true` |
| `full` | `shell` | `true` |

A `Settings` given `tool_access` alone, as an older peer sends it, reads as the level and web
access the table gives it (a `web` given beside it is kept). A `Settings` given a
`workspace_level` takes its `tool_access` from it, whatever `tool_access` says, and is sent with
it, `write` as `full`, so an older peer reads it. A task at the level `none` isn't verified.
Orbit saves it with the session and its tasks, and the tasks it queues in a role carry the
role's. An agent runs with it as `--effort`, or with its role's effort when it's `null`, and with
the CLI's default when both are.

## UpdateSettings

`UpdateSettings(settings, role)` replaces the session's settings for the conversational role
`role`, which apply from its next turn: it publishes `SettingsChanged(settings, model_choices,
role, model_ids)` and saves the session. The session keeps settings for each conversational role
(see `SendMessage` under [Conversations](conversations.md)), and a role's turns run with its own;
the planner's are the ones the `Snapshot`'s `settings` hold, and every role's are in its
`role_settings`. `role` was added to version 2 of both, defaulting to `planner`, so an older
peer's settings are the planner's. It's refused with `unknown` for a role that isn't
conversational here (`Role 'coder' has no settings of its own; the roles with them are planner.`)
and with `not_configured` for a disabled one, as `SendMessage` to it is, but the planner: its
settings can still be set while it's disabled, as new tasks start with them. It's refused with
`invalid` for a model the role's runtime doesn't take, as `AddTask` is (see [Tasks](tasks.md)).

A `SettingsChanged`'s `model_choices` are the aliases of the models its role's runtime takes, in
order (`fable`, `opus`, `sonnet` and `haiku` for Claude, and those the user's `config.toml` adds
in `[runtimes.claude.models]`), and its `model_ids` give the id each resolves to, by alias, as
`{"fast": "claude-haiku-5-5"}`; a `Snapshot`'s are the planner's. A model may also be a full id
its runtime takes, such as `claude-sonnet-5-5` on Claude, which isn't among the choices. The
agent is launched with the id its model resolves to. `model_ids` was added to version 2 of both,
defaulting to none, so an older peer's choices show without their ids.

## SetPlannerDepth

`SetPlannerDepth(depth)` picks the depth the planner asks at for the session, `technical`,
`behaviour`, `product`, `auto` or `autonomous`, or `null` for its role's, the config's; it applies from the planner's
next prompt. It publishes `PlannerDepthChanged(depth, in_effect, default)` to every connection on
the session, `depth` the pick, `in_effect` the depth the planner asks at (the pick, else its
role's, else `behaviour`) and `default` the one it would ask at with none picked (its role's,
else `behaviour`; an older peer's reads as `behaviour`), and saves the session, which keeps the
pick. A change to the depth in effect is told to the planner as a note with its next prompt, once
it has had one; a newer change replaces a note not yet sent, and a change back to the depth it
was last prompted at drops it. A `ResetConversation` of the planner keeps the pick and, as it
reads the planner's role again, publishes `PlannerDepthChanged` after `ConversationReset`. It's
refused where `UpdateSettings` is, and set, like the planner's settings, while the planner is
disabled. Both were added to version 3. `autonomous`, at which the planner asks nothing, applies
its own recommendation to every decision it would have asked and proceeds to propose, is for
orbit's own headless runs; the web app's depth picker leaves it out. `auto`, at which the planner
asks at most for the goal's definition of done and proposes in phases, is offered (see
[The auto depth](../planning/auto-depth.md)).

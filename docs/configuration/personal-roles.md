---
type: concept
title: Your personal roles
description: Roles of your own, defined in your config.toml, that go with you to every repository, and how a project's role of the same name replaces one.
covers:
  - src/orbit/agent/domain/layers.py
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/domain/catalog.py
  - src/orbit/agent/external/user_config.py
---

# Your personal roles

Roles of your own go with you to every repository: a `[roles.<name>]` table in your `config.toml`
naming a role orbit doesn't ship, and setting more than its `model`, `effort` and `runtime`,
defines a **personal role**, available in every workspace orbit opens with that config directory.
It may set every field a role in `.orbit/config.toml` may, and is held to the same rules: like a
role a project adds, it must set `instructions` and gets the same defaults for the rest (the
coder's lane `work`, `worktree` and so on; see [A project's own roles](project-roles.md)), and
your `[roles]` `model`, `effort` and `runtime` apply beneath its own. Its `instructions` naming a
Markdown file are read from the config directory:

```toml
[roles.helper]
instructions = "roles/helper.md"  # the text of roles/helper.md in the config directory
lane = "helper"
workspace = "snapshot"
merge = false
verify = false
```

A personal role is checked with the rest of the workspace's roles, too: one that breaks a rule
across roles that the others keep, such as `workspace = "worktree"` in a lane of its own beside the
coder's, or a task role in the planner's lane, is refused naming your `config.toml`, as an invalid
one of its own is (a missing instructions file names both files and the role). So is one consulting a role that isn't another conversational role, even a name the
project's `.orbit/config.toml` would drop from its own roles' `consults` as unknown. A personal role
naming an MCP server the project doesn't declare is refused (see
[Your machine's MCP servers](../runtimes/user-mcp-servers.md)). The Catalog marks it `personal`,
and the task editor's **Role** picker shows it as `<label> · <lane> · personal`.

A project's `.orbit/config.toml` can always define a role of the same name: the project's replaces
yours entirely, none of your role's fields carrying over (your `[roles]` `model`, `effort` and
`runtime` still apply beneath it, as to any of the project's roles), and the workspace's startup
notices say so: `The project's role helper replaces your personal role of that name.`

The [user layer and config show plan](../plans/00029-feature-user-layer-and-config-show.md)
records the requirements.

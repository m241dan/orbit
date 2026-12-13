---
type: concept
title: Habitat settings
description: The [habitats] table of your config.toml, whose enabled switch, experimental and off by default, will run agents' work in trees made from a mirror of each repository; orbit serve reads it as it starts.
covers:
  - src/orbit/agent/domain/habitats.py
  - src/orbit/agent/external/user_config.py
---

# Habitat settings

The `[habitats]` table of your own `config.toml`, in the config directory (see
[Where orbit keeps things](../storage/where.md)), says whether this machine runs agents' work in
habitats:

```toml
[habitats]
enabled = false   # run agents' work in trees made from a mirror of each repository
```

`enabled` runs agents' work in trees made from a mirror of each repository, the first step
towards running them in containers. It's experimental and off by default, and it's the machine's
choice rather than a project's, so it lives in your own config, not in a workspace's
`.orbit/config.toml`. Nothing acts on it yet: the backend carries it in its user config, for the
code that builds a workspace's agents to read.

`orbit serve` reads it as it starts, so changing it takes a restart of `orbit serve`.
`orbit config show` lists it as `habitats.enabled`, with the layer it came from, and the user
reference config (see [Your own config.toml](../configuration/user-reference.md)) carries it
commented out at its default.

## Invalid settings

An unknown key in `[habitats]`, or an `enabled` that isn't `true` or `false` (such as `"yes"`),
stops `orbit serve` with status 2 and a message naming the file and the key, such as
`habitats.foo`; other tables are ignored here.

The [mirrors and checkouts plan](../plans/00075-feature-mirrors-and-checkouts.md) records why the
switch is the machine's and read at start-up.

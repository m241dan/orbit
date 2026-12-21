---
type: concept
title: The default user config
description: The user reference config orbit serve writes when the config directory has no config.toml.
covers:
  - src/orbit/cli/serve.py
  - src/orbit/agent/external/config_init.py
  - src/orbit/agent/external/reference/user-config.toml
---

# The default user config

When there's no `config.toml` in the config directory it uses (see
[Where orbit keeps things](../storage/where.md)), `orbit serve` writes the user reference
config there, as `orbit init --user` does, and says so before its banner: `Wrote a default user
config to <path>; every setting is commented out at its default, uncomment what you change.` A
file already there, even an empty or invalid one, is left as it is, and a serve refused because
another runs on its state directory writes nothing. If it can't write the file, it warns
`Couldn't write a default user config to <path>: <error>` on stderr and serves with the
defaults. `orbit-tui chat`, local or joining a server, never writes one.

The [default user config plan](../plans/00044-feature-default-user-config.md) records the requirements.

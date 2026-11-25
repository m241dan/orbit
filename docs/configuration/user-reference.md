---
type: concept
title: Your own config.toml
description: The user reference config, every user setting commented out at its default, which orbit init --user writes, updates and replaces, and orbit serve writes when it's missing.
covers:
  - src/orbit/agent/external/user_reference.py
  - src/orbit/agent/external/reference/user-config.toml
  - src/orbit/agent/external/config_init.py
  - src/orbit/cli/init.py
  - src/orbit/cli/serve.py
---

# Your own `config.toml`

`orbit init --user` works on your own `config.toml` in the config directory instead of the
project's (see [Where orbit keeps things](../storage/where.md)): `--config-dir DIR`, else the one
`orbit serve` resolves. It writes orbit's user reference config there, making the directory
readable by you alone if it has to: every user setting, `[storage]`, `[server]`, `[telemetry]` and
`[roles]`, commented out at its default under a line saying what it does (a setting unset by
default as `# clone_dir: unset`), then commented-out examples of a built-in role's model, a
personal role, an alias of a runtime's models, a remote and an MCP server override, as in
[`reference/user-config.toml`](../../src/orbit/agent/external/reference/user-config.toml), the
copy shipped with orbit. It parses as TOML to an empty table, so writing it never changes a
setting, and it's generated from orbit's settings as the project reference is (`uv run python -m
orbit.agent.external.user_reference`). It prints where it wrote it. A file that's already there is
left as it is, and it stops with status 2, naming it.

`--user --update` brings it up to date with the user reference instead, as `--update` does the
project file (see [The reference config](reference-config.md)): it adds the user settings the file
doesn't mention, commented out, each key after its table's last line and each missing table at the
end, under the same dated line, without changing, moving or removing any of its lines; it prints
what it added to which table, or `Nothing to add.`, and without a file it writes the user
reference as `--user` does. A file that isn't valid TOML is left as it is, and it stops with
status 2, naming it.

`--user --force` replaces it after keeping it as the next free `config.toml.bak.N`, as `--force`
does the project file, and can't go with `--update`. `--user` can't go with `--roles`, `--skill`
or `-C`, which work on a project, nor `--config-dir` without `--user`; each stops with status 2
before writing anything.

`orbit serve` writes the same file when the config directory it uses has no `config.toml`, and
says so before its banner (see The default user config under
[Serving the control plane](../../README.md#serving-the-control-plane)); `orbit chat` never writes
one.

The [default user config plan](../plans/00044-feature-default-user-config.md) records the
requirements.

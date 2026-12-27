---
type: concept
title: The reference config
description: Orbit's reference config.toml, generated from its settings, roles and triggers, and orbit init writing it, bringing a file up to date with --update and replacing it with --force.
covers:
  - src/orbit/agent/external/reference_config.py
  - src/orbit/agent/external/reference/config.toml
  - src/orbit/agent/external/config_init.py
  - src/orbit/agent/domain/config_update.py
  - src/orbit/cli/init.py
---

# The reference config

Every setting a project can change, with its default and what it does, is in orbit's reference
config, [`reference/config.toml`](../../src/orbit/agent/external/reference/config.toml), shipped
with orbit and generated from its own settings, roles and triggers, so it keeps up with them: a
test holds the shipped file to what `uv run python -m orbit.agent.external.reference_config`
generates. Each setting's explanation is the comment above it, wrapped onto a second line when
it's too long for the file's 100 columns, then the setting commented out at its default. Its last sections, for a later version of orbit, are commented out, and skipped with a warning
while uncommented (see [Settings Orbit doesn't know](project-config.md#settings-orbit-doesnt-know)). Orbit's own
[`.orbit/config.toml`](../../.orbit/config.toml) is the worked example: the reference with orbit's
six task checks, its Benchmarks and Web benchmarks steps in the `bench` check set and its full-stack test in the `stack` set, each run by its trigger, the `stack-report` trigger reporting a failed run to the `tests-reviewer`, and its setup (`sh tools/setup-worktree.sh`, syncing Python's and the
web app's packages and fetching headless Chromium) and its `[habitat]` (`.orbit/Containerfile`'s
`toolchain` stage, reaching the hosts Chromium and `podman-remote` download from) filled in, and its `[triggers.knowledge-review]`
firing every 30 landings (`every = 30`) and its `[triggers.knowledge-sweep]` every 300 (`every = 300`), under their own comments on why.

## `orbit init`

`orbit init` writes orbit's reference config to the workspace's `.orbit/config.toml` (the current
directory's, or the one `-C PATH` names), making `.orbit/` if it
has to: every setting a project can change, commented out at its default under a line saying what
it does, as in the copy shipped with orbit. Uncomment the settings you change; the others keep
their defaults.

A file that's already there is left as it is, and `orbit init` stops with status 2, naming it.

## Bringing a file up to date

`--update` brings it up to date with the reference instead, adding what it doesn't mention
without changing, moving or removing any of its lines: a table counts as there if it's set or its
header is commented out (`# [roles.coder]`), and a key if it's set or commented out under its
table (`# merge = true`). A key missing from a table that's there is added, commented out under
the line saying what it does, after the table's last line (the limits, being top-level keys,
after the file's opening comments and top-level keys); a whole table missing is appended at the
end, as the reference has it, all under one line
`# Added by orbit init --update on <YYYY-MM-DD>: settings this file didn't mention.`. A table
the reference shows in more than one example, as it does `[[verification.steps]]`, gains each key
any of them describes once, under the first description, and is appended with all its examples
but named once in what it printed. The settings
of a later version of orbit that it appends go last, under the reference's own
`# Coming in a later version of orbit; leave commented out until then.`. It prints what it added
to which table, or `Nothing to add.`, and without a file it writes the reference as `orbit init`
does. A file that isn't valid TOML is left as it is, and `orbit init --update` stops with status 2.

## Replacing a file

`--force` replaces the file with the reference after keeping it beside it as the next free
`config.toml.bak.N`, counting from `config.toml.bak.1`, so each `--force` keeps one more backup
and none is overwritten; it prints where the old file was kept and where the new one is. It can't
go with `--update`, `--roles` or `--skill`.

`--roles` and `--skill` copy orbit's own roles' instructions and skills to edit (see
[Copying roles' instructions and skills](copying-roles-and-skills.md)), and `--user` works on your
own `config.toml` (see [Your own config.toml](user-reference.md)).

Orbit never changes a line of a file it wrote; the
[reference config plan](../plans/00030-feature-reference-config.md) records the requirements.

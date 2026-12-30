---
type: concept
title: Seeing the configuration in effect
description: orbit config show, which prints every setting orbit resolves for a workspace with the layer and file it came from, as text or JSON, whole or under a key.
covers:
  - src/orbit/cli/config.py
  - src/orbit/cli/config_text.py
  - src/orbit/agent/domain/config_report.py
  - src/orbit/agent/external/config_file.py
---

# Seeing the configuration in effect

`orbit config show` prints the configuration orbit resolves for a workspace (the current
directory's, or the one `-C PATH` names) from this machine's
files, each value with the layer it came from: the limits, each role field by field, each trigger
field by field, the verification steps and their sets' tables, the setup, the habitat, the
spec folder (`spec.folder`), the `[[skills]]` entries, each MCP server field by field, every skill file, and your `config.toml`'s `[storage]`,
`[server]`, `[telemetry]`, `[habitats]` and `[images]` (the config directory is `--config-dir`). It
needs no running `orbit serve`, and writes nothing. Each value is a line,
`<key> = <value>   <layer>`, the value as JSON, with the limits, each role, each trigger, each
skill's files and each other section in groups of their own:

```
$ orbit config show roles.reviewer
roles.reviewer.instructions = (reviewer.md, 64 lines)   package
roles.reviewer.model = "sonnet"   project .orbit/config.toml
...
roles.reviewer.effort = "low"   user ~/.config/orbit/config.toml
roles.reviewer.runtime = "claude"   package
...
roles.reviewer.tools.orbit = ["get_task", "complete_task", "report_progress", "give_up", "suggest_task", "dismiss_finding"]   package
roles.reviewer.tools.workspace = "none"   project .orbit/config.toml
roles.reviewer.tools.web = true   package
```

## The layers

The layers, least specific first:

- `default`: orbit's own default, in no file.
- `package`: the roles, triggers and skills shipped with orbit (see [Roles](roles.md),
  [The built-in triggers](../triggers/built-in.md) and [Orbit's skills](../skills/shipped.md)).
- `user <path>`: your `config.toml` in the config directory.
- `project <path>`: the workspace's `.orbit/config.toml`, or a skill file of its `.orbit/skills/`.

A file inside the workspace shows relative to it, and one in your home directory from `~`. How a
field's layer is chosen is in [Your machine's model, effort and runtime](user-layer.md).

## Roles, triggers and MCP servers

A role's instructions and a trigger's prompt show as the file they're in and their length,
`(reviewer.md, 64 lines)` or `(lens-review.md, 9 lines)`, or `(inline, 3 lines)` for text the file
gives itself; `--full` prints their text instead, between lines of `"""`. Each trigger is listed
field by field as `triggers.<name>.<field>`, a field the shipped trigger sets from `package`, one
your `.orbit/config.toml` sets from `project`, and the rest from `default`.

A role's `[roles.<name>.tools]` is listed field by field, `orbit`, `workspace`, `web` and `mcp`,
each with the layer it came from, its MCP servers as a file gives them. Each MCP server is listed
field by field as `mcp.<name>.<field>`, a group each, a field your `config.toml` overrides from
`user`, one the project's `.orbit/config.toml` sets from `project`, and the rest from `default`;
without servers, `mcp = {}   default`.

## Verification steps and skills

The verification steps are numbered from 1, each with its `name`, `command`, `set`
(`verification.steps.1.set`, `null` for a task check) and `narrows`
(`verification.steps.1.narrows`, `false` unless the step sets it), and each set's table field by
field as
`verification.sets.<name>.holds_merges`, `verification.sets.<name>.hidden` and
`verification.sets.<name>.background`, or `verification.sets = {}   default` without any.

The `[[skills]]` entries are numbered from 1, as the verification steps are, `skills.1.paths` and
`skills.1.use` from `.orbit/config.toml`, or `skills = []   default` without any. Then every skill
file is listed, skill by skill in name order and file by file in path order, as
`skill_files.<skill>.<path>`, each skill's files a group of their own. A file's value is its
number of lines, `(1 line)` for one, or with `--full` its text between lines of `"""`, and its
layer is `package` for orbit's own, or `project` with the path of yours in `.orbit/skills/`:

```
skill_files.python.SKILL.md = (84 lines)   package
skill_files.python.tests.md = (42 lines)   project .orbit/skills/python/tests.md
```

## A key, and JSON

A `KEY`, dotted as in the TOML it comes from, shows only the settings at or under it: `roles`
every role's, `roles.reviewer` one role's, `triggers.bugs-review` one trigger's, `server.port` one
value, `verification.steps.1` the first step's, `skills` the `[[skills]]` entries,
`skill_files.python` the python skill's files and `skill_files.python.tests.md` one file, which
only its whole path names: `skill_files.python.tests` names no setting. `--json` prints the same
as one JSON object, nested by the parts of each key, each value an object
`{"value": …, "layer": …, "file": …}` of its value, its layer's name (`default`, `package`, `user`
or `project`) and that layer's file, its whole path, or `null` for `default` and `package`. Skill
files nest by skill only, each keyed by its whole path,
`{"skill_files": {"python": {"tests.md": {…}, "SKILL.md": {…}}}}`. A `KEY` that names no setting
stops it with status 2 naming the key, and an invalid configuration with status 2 and the message
naming each problem by its key (see [Reading it](project-config.md#reading-it)).

## Settings Orbit doesn't know

A setting, role, trigger or skill the workspace's `.orbit/config.toml` has and this Orbit doesn't
know is skipped (see [Settings Orbit doesn't know](project-config.md#settings-orbit-doesnt-know)),
and `orbit config show` prints each one's warning, the same text the workspace shows, on stderr,
with or without a `KEY`, `--json` or `--skills`. The report on stdout is unchanged, so `--json`
still parses, and the status stays 0; a known setting with a bad value still stops it with
status 2.

## The skill map

`--skills` prints which agents get each skill instead (see [The skill map](skill-map.md)). The
[user layer and config show plan](../plans/00029-feature-user-layer-and-config-show.md) records
the requirements.

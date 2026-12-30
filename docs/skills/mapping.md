---
type: concept
title: Mapping paths to skills
description: The [[skills]] entries in .orbit/config.toml that give every agent the skills for the code under some paths, and how they're checked.
covers:
  - src/orbit/agent/domain/skills.py
  - src/orbit/agent/domain/known_skills.py
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/external/config_file.py
  - src/orbit/agent/external/reference_config.py
  - .orbit/config.toml
---

# Mapping paths to skills

A project maps paths in it to the skills for the code there with `[[skills]]` entries in its
`.orbit/config.toml`, and only there: your user config refuses them, as mappings would differ by
machine. Each entry's `paths` are files or folders in the project, relative to its root, and its
`use` the skills that apply there, by name, orbit's or the project's own; each needs at least one.
Every agent is given every entry's skills along with its role's and its task's (see
[Delivering skills](delivery.md)), and its instructions say where each entry's skills apply:

```toml
[[skills]]
paths = ["src", "noxfile.py"]
use = ["application", "python"]

[[skills]]
paths = ["native"]
use = ["cpp"]
```

Orbit's own [`.orbit/config.toml`](../../.orbit/config.toml) maps `src`, `tests`, `skills` and
`tools` to `application`, `python` and its own three skills in [`.orbit/skills/`](../../.orbit/skills/),
`layers`, `orbit` and `lessons`, and `web` to `application`, `orbit` and `lessons`. `lessons`
asks, for each kind of mistake Orbit's reviewers keep finding, the question an agent settles
before writing the tests and checks the whole diff against before the final check run.

The entries' `paths` also decide what counts as code for the `code-changed` guard, and which files
a super review samples (see [Guards](../triggers/guards.md) and
[Super reviews](../reviews/super-reviews.md)). The reference config shows a commented-out entry
after the roles and the shipped triggers, before the MCP examples, and `orbit config show` lists the entries as `skills.1.paths`, `skills.1.use`
and so on (see [Seeing the configuration in effect](../configuration/config-show.md)).

## How they're checked

The entries are checked as the workspace opens. Every entry's paths come first, entry by entry
and path by path, and the first problem stops it from opening with a configuration error naming
`.orbit/config.toml` and the entry, counted from 1 as the file has them: a path that's empty,
holds a NUL byte, is absolute or leaves the project through `..` or a link to somewhere outside it
(`skills.1.paths: paths are relative to the project root and stay inside it.`; `src/../src`, `.`
and a link to elsewhere in the project are fine), or one that isn't a file or folder in the
project (`skills.2.paths names src/orbt, which isn't in the project.`).

Then a skill name that isn't one, a misspelling or a skill a newer orbit ships, is dropped from
its entry with a warning among the workspace's startup notes, after those for the settings orbit
doesn't know, the entry still counted as written:
`.orbit/config.toml: Orbit doesn't know "made-up" in skills.2.use, so it's skipped. Check the spelling, or update Orbit if a newer version added it.`
An entry left with no skill is dropped, and the rest apply (see
[Settings Orbit doesn't know](../configuration/project-config.md#settings-orbit-doesnt-know)).

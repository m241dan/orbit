---
type: concept
title: Skills
description: What a skill is, a folder opening with a SKILL.md whose front matter names and describes it, and what stops one from loading.
covers:
  - src/orbit/agent/domain/skills.py
  - src/orbit/agent/external/skill_files.py
---

# Skills

A **skill** teaches agents how you build software: a folder holding a `SKILL.md` and any resource
files it reads, Markdown or otherwise, in subfolders too. `SKILL.md` opens with front matter
between `---` lines giving the skill's `name`, the folder's own, and its `description`, as Claude
Code's skills do:

```markdown
---
name: python
description: Python conventions and tools. Use when writing or reviewing Python code.
---

# Python
```

As in Claude Code's YAML, a value may be in quotes, as one holding `: ` needs to be, or a `>` or
`|` block scalar, the indented lines below its key, folded into one line or kept as they are; other
keys are ignored, so Claude Code's skill folders load as they are. As Claude Code requires, a
skill's name is at most 64 lowercase letters, digits and hyphens, and its description 1 to 1,024
characters.

Skills come from two layers: orbit's own, in the package (see [Orbit's skills](shipped.md)), and
the project's, in `.orbit/skills/` (see [A project's skills](project-skills.md)). Both are read
with the configuration as a workspace opens, from your checkout with any uncommitted edits, so an
edit takes effect when the workspace opens again.

## What's read, and what's refused

Hidden files and folders, whose names start with a dot, are left out, in the package and in
`.orbit/skills/` alike, and so is Python's bytecode cache, `__pycache__`, which an install that
compiles bytecode (pip's default, or orbit's container image) writes beside a skill's scripts; so
are files directly in `.orbit/skills/`, outside any folder, so you can keep notes there. Every
other file of a skill's folder, at any depth, is read as UTF-8 text.

A file that can't be read or isn't UTF-8 text, a folder that can't be listed or has no `SKILL.md`,
or a `SKILL.md` whose front matter is missing or wrong stops the workspace from opening with a
configuration error naming the file or folder, such as
`…/.orbit/skills/python/SKILL.md: its name is pyton but its folder is python.` or
`…/.orbit/skills/python/tests.md: couldn't be read: No such file or directory.` The others read
`…/.orbit/skills/foo: a skill needs a SKILL.md.`, `…/SKILL.md: needs front matter between ---
lines, with name and description.`, `…/SKILL.md: a skill's name is at most 64 lowercase letters,
digits and hyphens.`, `…/SKILL.md: a skill's description is 1 to 1,024 characters.` and
`…/tests.md: isn't UTF-8 text.`

The [skills as configuration plan](../plans/00035-feature-skills-as-configuration.md) records the
requirements.

---
type: concept
title: A project's skills
description: Overriding orbit's skills file by file and adding skills of your own in .orbit/skills/, and seeing where each file came from.
covers:
  - src/orbit/agent/domain/skills.py
  - src/orbit/agent/external/skill_files.py
  - src/orbit/agent/external/config_init.py
---

# A project's skills

A project overrides and adds to orbit's skills in `.orbit/skills/`, a folder for each skill. A file
at the same path as a shipped one, under the folder of the skill's name, replaces it whole: the
skill gets your file in its place, the rest of its files staying orbit's, and your file stops
getting orbit's updates to it. A file at a new path is added to the skill, and a folder of a new
name is a skill of your own, which needs a `SKILL.md` of its own. A `SKILL.md` you put in a shipped
skill's folder is checked as the skill's, its `name` still the folder's; without one, the shipped
one stays.

```
.orbit/skills/
  python/
    tests.md        replaces orbit's python/tests.md
    extra.md        added to the python skill
  house-rules/
    SKILL.md        a skill of your own
```

Skills have no layer in your own `config.toml`, as they'd differ by machine. Hidden files, and
files directly in `.orbit/skills/`, outside any folder, are left out (see [Skills](skills.md)).

`orbit init --skill python` copies a shipped skill's files into `.orbit/skills/python/` for you to
start from (see
[Copying roles' instructions and skills](../configuration/copying-roles-and-skills.md)).
`orbit config show skill_files` lists every skill's files with the layer each came from, orbit's
or yours, and `orbit config show --skills` which agents get each skill and from where (see
[Seeing the configuration in effect](../configuration/config-show.md) and
[The skill map](../configuration/skill-map.md)).

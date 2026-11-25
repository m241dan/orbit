---
type: concept
title: Copying roles' instructions and skills
description: orbit init --roles, which copies the built-in roles' instructions to edit with the lines that switch to them, and --skill, which copies one of orbit's skills.
covers:
  - src/orbit/agent/external/config_init.py
  - src/orbit/agent/domain/config_update.py
  - src/orbit/cli/init.py
---

# Copying roles' instructions and skills

## `--roles`

`orbit init --roles` copies each built-in role's instructions to `.orbit/roles/<name>.md` for you
to edit, leaving a file already there as it is and saying so (`Kept your
.orbit/roles/coder.md.`), and adds to the file, commented out, the line that switches each role
to its copy: `# instructions = "roles/<name>.md"`, after the last line of the role's table (set,
or with its header commented out) unless the table already sets `instructions` or has it
commented out with a value (the reference's `# instructions: orbit's own coder.md` is a note, so
it doesn't count). A role whose table the file lacks gets it appended at the end, as the reference
has it with that line after its last, under the same dated line `--update` uses (see
[The reference config](reference-config.md)).

A role set only inline or by dotted keys (`coder = { model = "opus" }` under `[roles]`) has no
lines of its own to add one after, so it gets none, and is named for you to set it in its inline
table or dotted keys (`[roles.coder] is set inline or by dotted keys, so it has no table for a
line: if it's an inline table, put instructions = "roles/coder.md" inside it; if it's set by
dotted keys, add coder.instructions = "roles/coder.md" beside them (roles.coder.instructions at
the top level).`).

Like `--update`, it never changes, moves or removes a line, and it works on an existing file by
itself; without a file it writes the reference first. It prints the files it copied or kept, the
lines it added and what uncommenting them does. Each role keeps orbit's own instructions until you
uncomment its line, and, where the role's header is commented out (`# [roles.coder]`, as in the
reference and every table it appends), the header too: the line alone would belong to whatever
table is set above it. The roles that need their header uncommented are named apart from those
that don't. With `--update` too, the file is brought up to date first, so the role tables it
appends get their lines. How a role's `instructions` are read is in
[Role instructions](instructions.md).

## `--skill`

`--skill <name>` copies the files of one of orbit's skills (see [Orbit's skills](../skills/shipped.md))
to `.orbit/skills/<name>/` for you to edit, every file at any depth but hidden ones, making the
folders it needs and leaving a file already there as it is. Repeat it for more skills
(`--skill python --skill cpp`); it prints, skill by skill in the order given, that it copied the
skill's files, if it copied any (`Copied python's files to .orbit/skills/python/.`), then each file
it kept (`Kept your .orbit/skills/python/tests.md.`). A copied file replaces orbit's, so it no
longer gets orbit's updates to it; delete the copies you don't change to keep getting them. A name
that isn't one of orbit's skills stops it with status 2 before it copies anything, naming them all
(`No skill named pyton; orbit's skills are application, code-style, …`). It doesn't touch
`.orbit/config.toml`, and writes no reference config by itself; with `--update` or `--roles`,
those run first.

Neither can go with `--force` or `--user`. The
[reference config plan](../plans/00030-feature-reference-config.md) records the requirements.

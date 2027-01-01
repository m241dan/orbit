---
type: concept
title: Role instructions
description: What a role's agents are told about their job, shipped as Markdown beside roles.toml and replaced by a project with instructions, and what an agent granted run_command is told after them.
covers:
  - src/orbit/agent/external/built_in_roles.py
  - src/orbit/agent/external/role_instructions.py
  - src/orbit/agent/external/instructions/*.md
  - src/orbit/agent/external/instructions/roles.toml
---

# Role instructions

The built-in roles are data shipped with the package in
[`src/orbit/agent/external/instructions/`](../../src/orbit/agent/external/instructions/) and read
when orbit starts: `roles.toml` has a `[roles.<name>]` table for each, with the fields of
[A role's fields](role-fields.md), and its `instructions` name the Markdown file beside it that
the role is told (for example `coder.md`).

A project can still replace a role's instructions with `instructions` in `.orbit/config.toml`:
one line ending in `.md` is the path of a Markdown file under `.orbit/` whose text the role is
told (`instructions = "roles/coder.md"` reads `.orbit/roles/coder.md`), and anything else is the
text itself. Only a file a role's `instructions` names is read, so a `.orbit/roles/reviewer.md`
that none names changes nothing; one that's missing or can't be read is refused, naming the file
and the role. `orbit init --roles` copies the built-in instructions there for you to start from
(see [Copying roles' instructions and skills](copying-roles-and-skills.md)).

A personal role's `instructions` naming a Markdown file are read from the config directory instead
(see [Your personal roles](personal-roles.md)).

## Working with `run_command`

An agent whose launch grants `run_command`, as every `shell`-level task's does in a workspace
`[habitats] pod_commands` lists (see
[What a role's agents may use](../runtimes/role-tools.md#running-commands-in-a-forge-pod)), is
told `run-command.md`, shipped beside `roles.toml`, after its role's instructions and skills,
whatever its role, a project's own included: run the tests, the project's tools and git with
`run_command`, gather many reads, searches (`grep -rn`, or `rg` where the image has it) and
listings into one command, make the same change in many places as one scripted edit followed
by a look at the diff, keep its own tools for a single careful edit, a file it will edit and a
single quick lookup, start a server and use it in the same command, keep only the project folder
and `/tmp` between commands, and, with `needs_habitat`, expect its call to wait for the forge smith and
leave the recipe's files it writes as they are. No other agent is told it (`AgentDesk._instructions`,
`read_run_command_advice`). The shipped instructions and skills word each step that runs
something so it holds with a shell of the agent's own or with `run_command`: every role finds
concepts with its own search tool, not `rg`.

A built-in role's instructions change only through the configuration, never by a file's name
alone, so a stray file never silently changes an agent; the
[roles as data plan](../plans/00027-feature-roles-as-data.md) records the requirements.

# Configuration

- [Roles](roles.md): the kind of agent each task names, and the roles orbit ships.
- [A role's fields](role-fields.md): every field of a role's table, with the smaller ones in full.
- [Role instructions](instructions.md): what a role is told, and replacing it with a file.
- [Lanes](lanes.md): which lane runs a role's agents, and when each lane starts its tasks.
- [Where a role works](role-workspaces.md): the coder's checkout, a read-only or writable
  checkout of the base, or an empty workroom.
- [Conversational roles](conversational-roles.md): roles you talk to, each with its own seat and
  tab.
- [Disabling a role](enabled.md): what a disabled role takes out.
- [Effort](effort.md): how hard a role's agents think, and picking it per task and conversation.
- [A role's runtime](runtime.md): what a role's agents run on, and what each runtime can do.
- [Models and their aliases](models.md): the names each runtime's models go by, and adding your
  own.
- [Rules across a role's fields](role-rules.md): the fields that must go together, and when a role
  merges.
- [A project's own roles](project-roles.md): changing built-in roles, adding roles, and naming
  them.
- [`.orbit/config.toml`](project-config.md): the project's file, what it changes, and how an
  invalid one is refused.
- [Your machine's model, effort and runtime](user-layer.md): your own `config.toml`'s roles, and
  how the layers resolve.
- [Your personal roles](personal-roles.md): roles of your own in every repository.
- [The reference config](reference-config.md): every setting at its default, and `orbit init`
  with `--update` and `--force`.
- [Copying roles' instructions and skills](copying-roles-and-skills.md): `orbit init --roles` and
  `--skill`.
- [Your own `config.toml`](user-reference.md): the user reference config and `orbit init --user`.
- [Seeing the configuration in effect](config-show.md): `orbit config show` and the layer of
  every setting.
- [The skill map](skill-map.md): `orbit config show --skills`, which agents get each skill.

---
type: concept
title: A project's own roles
description: How a project's .orbit/config.toml changes a built-in role field by field or adds a role, the defaults a new role gets, and how roles are named.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/config.py
  - src/orbit/agent/external/config_file.py
---

# A project's own roles

A project changes roles in its `.orbit/config.toml` (see [`.orbit/config.toml`](project-config.md)).
A role it names that's built in keeps the fields it doesn't set; any other name adds a role, which
must set `instructions` and otherwise gets `get_task`, `complete_task`, `report_progress` and
`give_up` as its orbit tools, the workspace level `read` with web access, the default model, its
claims verified, no time limit, the coder's lane `work`, `worktree`, no conversation and enabled,
no effort, the runtime `claude` and no skills. Every other field is optional (see
[A role's fields](role-fields.md)), and whether it merges follows from its other fields (see
[Rules across a role's fields](role-rules.md)).

A role's name is a plain name of letters, digits, `-` and `_`, as a lane's is, since
`orbit config show` keys a role's settings by it between dots (`roles.qa-lead.model`): one that
isn't, such as `[roles."qa.lead"]`, is refused, naming its key and the file (`roles.qa.lead: a
role's name is a plain name: letters, digits, - and _`).

A project's role of the same name as one of your personal roles replaces yours entirely (see
[Your personal roles](personal-roles.md)).

## A role Orbit doesn't know

A `[roles.<name>]` table naming neither one of Orbit's roles nor one of your personal ones, and
without `instructions`, is taken for a role another version of Orbit ships, since a project's own
role must have instructions: it's skipped whole, with one warning naming its key (see
[Settings Orbit doesn't know](project-config.md#settings-orbit-doesnt-know)):
`.orbit/config.toml: Orbit doesn't know roles.made-up, so it's skipped. Check the spelling, or update Orbit if a newer version added it.`
A key Orbit doesn't know inside it gives no warning of its own, and a grant inside it holds no
server. With `instructions`, it's the project's own role, as above; a table for a personal role
without them is refused, as it replaces yours entirely. A role a project role consults, or a
trigger names, that isn't Orbit's, a personal one or the project's own left after skipping is
dropped with a warning (see [A role's fields](role-fields.md) and
[Changing and adding triggers](../triggers/configuring.md#roles-orbit-doesnt-know)).

A new role's defaults are the coder's, so a role that leaves fields out still lands its work; the
[roles as data plan](../plans/00027-feature-roles-as-data.md) records the requirements.

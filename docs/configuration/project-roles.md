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

A new role's defaults are the coder's, so a role that leaves fields out still lands its work; the
[roles as data plan](../plans/00027-feature-roles-as-data.md) records the requirements.

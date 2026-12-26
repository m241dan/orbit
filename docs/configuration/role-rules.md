---
type: concept
title: Rules across a role's fields
description: The fields that must go together in a role, and the rules across roles for the worktree's lane and conversational lanes.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/role_lanes.py
---

# Rules across a role's fields

A role whose fields don't go together is refused, naming the role and the rule:

- `merge = true` needs `workspace = "worktree"` and `verify = true`.
- `verify = true` needs `merge = true`, as checked work that doesn't merge would vanish once put
  aside.
- `workspace = "checkout"` can't have the workspace level `write` or `shell` in its
  `tools.workspace`, as its checkout of the base commit is mounted read-only, so an agent there
  can't edit files (`workspace = "checkout" can't have the workspace level "shell"`).
- `conversation = true` needs `get_task` left out of its `tools.orbit`, `merge = false`,
  `verify = false` and a workspace other than `worktree`; and no enabled role that isn't
  conversational may share an enabled conversational role's lane, the lane its tasks run in,
  which for the `prover` is the review lane while another review role is enabled. A disabled
  role clashes with none, as it takes no turns and runs no tasks.
- A role that isn't conversational needs `get_task` in its `tools.orbit` to fetch its task.

There's one worktree, so every enabled role with `workspace = "worktree"` must share one lane, or
the config is refused, naming the roles and their lanes. The enabled review roles share one lane
too, all but the `prover`, which runs in whichever lane the others share and so may sit in any
lane (see [Lanes](lanes.md#the-review-lane)).

## Merging

A role that doesn't set `merge` merges if it can, being verified and in a worktree, and a built-in
role whose `verify` or `workspace` the file changes without setting `merge` follows the same rule,
so `[roles.coder] verify = false` alone stops the coder merging. One in another workspace must set
`verify = false`, and one with `verify = false` doesn't merge, and can't be made to.

A personal role is held to these rules with the rest of the workspace's roles (see
[Your personal roles](personal-roles.md)). The
[roles as data plan](../plans/00027-feature-roles-as-data.md) and the
[lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) record the requirements.

---
type: concept
title: Effort
description: How hard a role's agents think, low to max, set by the project or your machine, per task and per conversational role, and passed to the CLI as --effort.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/tui/settings_pickers.py
  - src/orbit/tui/view/task_editor.py
---

# Effort

A role's `effort` is how hard its agents think: `low`, `medium`, `high`, `xhigh` or `max`, the
levels `claude --help` lists; any other value is refused, listing those. Left out, the effort your
`config.toml`'s `[roles.<name>]` or `[roles]` sets, if it sets one (see
[Your machine's model, effort and runtime](user-layer.md)), else the CLI's default.

Like its model, workspace level and web access, it's the default for tasks orbit queues in the
role, and what the task editor fills in when you pick the role, and is saved with them and the
session. An agent runs with its task's effort, or for a conversational role its session's, and
otherwise with its role's, passed to the CLI as `--effort`; with none, no flag is passed and the
CLI's default applies. A model on Kiro may ignore it, which the conversation notes (see
[Kiro's models and effort](../runtimes/kiro-models.md)). `CLAUDE_CODE_EFFORT_LEVEL` is
removed from every Claude Code agent's environment, so one set where orbit runs never overrides orbit's
setting or the CLI's default.

## Picking it

In the TUI, the task editor's **Role** field picks a task's role among the roles enabled in the
session's workspace that aren't conversational, each shown with its lane (`Coder · work`) and a
personal role marked `personal` (`helper · helper · personal`), and fills in the role's model,
workspace level, web access and effort as that workspace configures them; its **Effort** field
sets the task's own effort, or leaves it unset for the role's (see
[The task editor](../tasks/task-editor.md)). `ctrl+y` picks the effort of the conversational role
whose tab is shown, or the planner's elsewhere, as `ctrl+o` and `ctrl+l` pick its model and
workspace level.

A role asking for an effort its runtime doesn't take is refused as the configuration loads (see
[A role's runtime](runtime.md)). The [roles as data plan](../plans/00027-feature-roles-as-data.md)
and the [lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) record the
requirements.

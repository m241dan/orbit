# Orbit's documentation

The Open Knowledge Format bundle of what orbit is and how it works, with the plans that shaped it.

## Areas

- [Workspaces](workspaces/index.md): the projects orbit works on, and picking, adding and
  removing them.
- [Sessions](sessions/index.md): the work in progress orbit keeps, picking and switching sessions,
  and the usage panel.
- [Tasks](tasks/index.md): the task list and its editor, how agents run tasks, pauses, taking
  turns, and where tasks run and how their work lands.
- [Verification](verification/index.md): the verification steps, fixes, the startup check, check
  sets and merge holds, and setting up verification.
- [The TUI](tui/index.md): the conversation window, the task list, the prompt and the sidebar.
- [Storage](storage/index.md): where orbit keeps things, the SQLite store, backing it up and
  forgetting a workspace, and storage failures.
- [Planning](planning/index.md): the planner, how deep it asks, its drafts and plan records,
  consultants and reports.
- [Reviews](reviews/index.md): lens reviews, the merge pass, findings and where their fixes go,
  batches and super reviews.
- [Configuration](configuration/index.md): roles and their fields, `.orbit/config.toml`, your own
  `config.toml` and personal roles, the reference config and `orbit init`, and
  `orbit config show`.
- [Runtimes](runtimes/index.md): what a role's agents may use, its workspace level and web access,
  and the MCP servers orbit proxies to them.
- [Triggers](triggers/index.md): the events that start agents and check runs, the built-in
  triggers, their fields, guards and variables, and schedules.
- [Skills](skills/index.md): what a skill is, orbit's and the project's, mapping paths to skills,
  and how agents get and read them.
- [Plans](plans/index.md): the requirements records, newest first.

## Concepts

- [The orbit protocol](protocol.md): how a frontend talks to orbit's backend by sending commands
  and reading events.
- [Telemetry](telemetry.md): the spans, metrics and live gauges orbit records once telemetry is
  turned on.

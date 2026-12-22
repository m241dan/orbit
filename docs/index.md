# Orbit's documentation

Orbit is a backend, with a web app and command-line frontends over its protocol, that runs coding agents through its own MCP server, in each
repository's habitat, a container built for it, and verifies their work there. This bundle, in the Open Knowledge Format, says what orbit is
and how it works now. It's laid out in areas, a directory each with an `index.md` listing its
concepts, one topic per file with front matter naming the code it covers; [plans](plans/index.md)
keeps the plans that shaped it, as history; and [the log](log.md) says what changed in the bundle,
day by day.

## Areas

- [Workspaces](workspaces/index.md): the projects orbit works on, picking, adding and removing
  them, and which orbit owns a repository.
- [Sessions](sessions/index.md): the work in progress orbit keeps, picking and switching sessions,
  and the usage panel.
- [Tasks](tasks/index.md): the task list and its editor, how agents run tasks, pauses, taking
  turns, and where tasks run and how their work lands.
- [Verification](verification/index.md): the verification steps, fixes, check sets and merge
  holds, and setting up verification.
- [Batches](batches/index.md): batch files, which run one staged goal across many repositories,
  and checking them with `orbit batch`.
- [Planning](planning/index.md): the planner, how deep it asks, its drafts and plan records,
  consultants and reports.
- [Reviews](reviews/index.md): lens reviews, the merge pass, findings and where their fixes go,
  batches and super reviews.
- [Configuration](configuration/index.md): roles and their fields, `.orbit/config.toml`, your own
  `config.toml` and personal roles, the reference config and `orbit init`, and
  `orbit config show`.
- [Triggers](triggers/index.md): the events that start agents and check runs, the built-in
  triggers, their fields, guards and variables, and schedules.
- [Skills](skills/index.md): what a skill is, orbit's and the project's, mapping paths to skills,
  and how agents get and read them.
- [Runtimes](runtimes/index.md): how agents reach orbit, running them on Claude Code or Kiro, what a
  role's agents may use, its workspace level and web access, and the MCP servers orbit proxies to
  them.
- [Serving](serving/index.md): running the control plane with `orbit serve`, TLS and
  certificates, connecting to it from other machines, and hosting it in a container.
- [Habitats](habitats/index.md): each repository's habitat, the containers every agent and check
  runs in, and `orbit runner`, the one process that talks to Podman.
- [Storage](storage/index.md): where orbit keeps things, the SQLite store, backing it up and
  forgetting a workspace, and storage failures.
- The terminal frontend lives in its own repository, `orbit-tui`: a client of the protocol, started with `orbit-tui chat`, with its own docs.
- [The web app](web/index.md): the browser app `orbit web` serves, connecting it to the control
  plane, reconnecting and its modals.
- [The orbit protocol](protocol/index.md): how a frontend talks to orbit's backend by sending
  commands and reading events: envelopes, the handshake, sessions and workspaces, every command
  and event, the wire format, the transport and the codes.
- [Telemetry](telemetry/index.md): turning it on, the exporters, the spans orbit records and how
  traces connect, its metrics and gauges, and agents' own telemetry.
- [Development](development/index.md): developing orbit itself, its code types and architecture,
  and profiling it.
- [Plans](plans/index.md): the requirements records, newest first.

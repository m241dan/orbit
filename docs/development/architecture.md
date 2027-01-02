---
type: concept
title: Architecture
description: The packages orbit is made of, how a frontend and the backend meet through the protocol, and the composition root that wires them.
covers:
  - src/orbit/protocol/*.py
  - src/orbit/client/*.py
  - src/orbit/web/*.py
  - src/orbit/tracing/*.py
  - src/orbit/wording.py
  - src/orbit/headless/*.py
  - src/orbit/telemetry/*.py
  - src/orbit/cli/*.py
  - pyproject.toml
---

# Architecture

```
a frontend  ──Command──▶  orbit.protocol.Session  ──▶  orbit.agent
(web, CLI)  ◀──Event────                          ◀──  (agentic loop)
```

- `orbit.protocol`: pydantic models (`Command`s in, `Event`s out), the `Session`
  interface, the `Link` a session to a control plane elsewhere reports its state through (in
  `link`, with `NotConnected`), the WebSocket transport's close codes, 401 status, default
  message limit, `bearer_header` and its reader `bearer_token`, and `netloc` and `wrap_host`, which bracket an
  IPv6 host (in `transport`), which the
  control plane, the MCP host and `orbit.client` share. It imports no other orbit package but `orbit.wording`, for `strip_controls` and `word_os_error` in `batches` and `join_in_words` in `habitats`. [The orbit protocol](../protocol/index.md) describes the protocol, its conversation rules and
  codes, and `schema/protocol.schema.json` is its JSON Schema.
- `orbit.client`: the frontends' side of a control plane in another process. `WebSocketSession`
  (in `session`) is a `Session` over a WebSocket (the `websockets` library) that reconnects with
  backoff, but not after a close that would recur (1000 or 1009), sends its last `Hello` again
  with `since`, and reports how the link stands through
  `orbit.protocol`'s `Link`; `read_token` (in `token`) reads the token it shows, and `accepts`
  (in `probe`) asks a control plane whether it takes it; both open the WebSocket through
  `open_connection` (in `upgrade`), which raises `TokenRejected` on a 401. It imports no
  orbit package but `orbit.protocol`, `orbit.execution` and `orbit.wording` (`word_error` in
  `token`, `word_os_error` in `tls`), and only `orbit.cli` and `orbit.web` import it.
- `orbit.web`: the relay carrying the web frontend's WebSocket to the control plane, which
  meets the rest of orbit only through `orbit.cli`. `serve_web` (in `relay`) serves the built
  app from a `WebConfig`'s assets directory, `/healthz` and `/config.json`, answering only a
  `Host` naming loopback or an allowed name, and upgrading `/ws` only from that host's own
  `Origin`; it carries each browser WebSocket to an upstream an `UpstreamOpener` opens, as
  `open_upstream_for` builds over `orbit.client`'s `open_connection`, reading the token file
  afresh for each, and copies text frames both ways untouched. An upstream that can't be opened
  closes the browser with one of `orbit.web.closes`' codes: `TOKEN_REFUSED_CLOSE` (4401),
  `HANDSHAKE_REFUSED_CLOSE` (4403) or `UNREACHABLE_CLOSE` (4502). `orbit.web.rules` holds its
  pure rules: `decide_request`, which parses the request path once and says what a request
  gets (`Forbidden`, `Health`, `Config`, `MethodNotAllowed`, `Asset`, `NotFound` or `Upgrade`,
  which `relay` turns into its answer), `is_host_accepted`, `is_origin_accepted`, `find_asset`,
  `pick_cache_control`, `pick_content_type` (from a fixed table of the suffixes a Vite build
  holds, never the machine's mime tables), `choose_browser_close` (the upstream's close code and
  cut reason, or 4502 when it sent no close frame it can pass on), `choose_refusal_close` (the
  code and cut reason for a `Refusal` — `TokenRefusal`, `HandshakeRefusal` or `Unreachable` —
  that `relay` makes of `orbit.client`'s errors when no upstream opens), both cutting the reason
  with `orbit.wording`'s `cut_to_close_frame`, which keeps the head of it within a close
  frame's 123 bytes (`MAX_CLOSE_REASON_BYTES`) through `keep_head_bytes`; it imports only
  `orbit.web.closes`, which imports nothing, and `orbit.wording`. It uses `orbit.client`, `orbit.execution` and
  websockets, and may use `orbit.protocol`, but neither the backend nor the other frontends.
- `orbit.tracing`: the tracing port, on the standard library and, in `redaction` alone,
  `orbit.wording`. `Telemetry` starts `Span`s, each a child of the current span, which a `ContextVar` keeps (`current_span`), so it follows the
  code across awaits and into the tasks started under it, and linked to any others it's given;
  it carries the current span's trace context in an envelope (`carry`) and finds the remote
  span one carries (`carried`), knowing envelopes only as `Carrier`s. `NoTelemetry` records
  and carries nothing but still nests spans. `Gauges` reports live values, each gauge a
  callback read as metrics are collected; `NoGauges` reports nothing. It imports no orbit package but `orbit.wording`, and neither
  `orbit.protocol` nor the backend's domain imports it, but for `agent_errors`, which cleans any
  untrusted error an agent reports, such as Kiro's MCP error or a planner's failure, with
  `orbit.tracing.redaction`'s rules. Trace context crosses the wire in the
  envelopes' `traceparent` and `tracestate`, which `orbit.protocol`'s `trace_carrier` and
  `with_trace_carrier` read and set.
  Beside the port, `orbit.tracing.redaction` holds pure Domain rules for what telemetry text may
  carry: `redact_text` replaces secrets, `redact_bare_bearer` a `Bearer <x>` without its header,
  `cut_text` cuts long text to its head and tail, and
  `prepare_body` does both through nested values. Its cut and marker
  (`… N KB cut by orbit's <setting> …`) are `orbit.wording`'s, shared with the stored events'
  cut in `orbit.agent.domain.storage`.
  `orbit.tracing.names` writes telemetry's vocabulary once: span, record and event names,
  attribute keys and command outcomes, which every module that records telemetry, in the
  backend and `orbit.telemetry`, and in a frontend that traces what its user does, as `orbit-tui`
  does, takes from it and `orbit.telemetry.metrics` reads; a
  contract in `tests/test_contracts.py` fails on an `orbit.` name spelled anywhere else.
- `orbit.wording`: wording the backend's domain and the frontend's view share, standard library
  only, such as: `join_in_words` joins words as `a, b and c`; `join_capped` and `list_capped`
  cap a list at a limit and count the rest, inline as `a, b and 3 more` or as lines ending
  `and 3 more`, each worded by `word_unlisted`, for skipped findings, stray processes, landed
  commits, a review's capped lists, skipped reviews and the round scripts; `noun` and `counted` make a noun
  plural unless its count is one (`commit`, `2 commits`); `word_unpassed`, `word_unfixed` and
  `word_undone` say which sets haven't passed and which lenses' findings aren't fixed;
  `shorten_commit` gives a commit's short form; `strip_controls` drops control characters
  before text reaches a terminal; `keep_head` and `keep_tail` cut text to a number of
  characters from its start or end, a marker counted inside them, such as `CUT_MARK`, a
  habitat's last failure's `TAIL_CUT_MARK` or a review's `DIFF_CUT_MARK` and
  `MESSAGES_CUT_MARK`, every one built from `ELLIPSIS`; `keep_head_and_tail` keeps a
  number of characters from each end around a marker, as a failed check's output is cut around
  `OUTPUT_CUT_MARK`; `keep_head_bytes` cuts text
  to a number of UTF-8 bytes from its start, never splitting a character, as a peer message,
  a certificate's common name and a close frame's reason are cut; and `keep_ends` cuts text to
  its first and last half of a number of UTF-8 bytes around the marker `join_ends` writes. The
  marker's size wording, in whole bytes, KB or MB of 1024 bytes to the KB as the `*_kb`
  settings it names count them, is private. `word_gigabytes` (`1.2 GB`) and
  `word_memory_wait` word sizes in GB of 10**9 bytes (`GIGABYTE`), as memory is worded; an
  attachment's size goes through `orbit.protocol.attachments.word_size`, in KB and MB of 1000
  bytes. It imports no orbit package. A contract in `tests/test_contracts.py` fails on a
  wording picked by hand by whether a count is one (`"x" if n == 1 else "xs"`) unless its
  allow-list names it as also inflecting a verb or pronoun.
- `orbit.telemetry`: the tracing port over the OpenTelemetry SDK, the only package that imports
  `opentelemetry`, and only `orbit.cli` imports it, but for `orbit.agent.external.user_reference`,
  which reads `TelemetrySettings` (in `settings`, plain pydantic) to describe `[telemetry]`. `TelemetrySettings` is the user config's
  `[telemetry]`; `start_telemetry` gives `Off`, importing nothing of OpenTelemetry, or an
  `OtelTelemetry` (in `otel`), whose spans nest under `orbit.tracing`'s current span and are
  batched to an OTLP, console or `OtlpJsonFileExporter` (in `file_exporter`) exporter, whose
  `MetricsFromSpans` (in `metrics`) records metrics from those spans as they end, exported every
  `metrics_interval_s` by the matching OTLP, console or `OtlpJsonMetricsFileExporter` exporter
  with the observable gauges its `OtelGauges` (in `gauges`) registers, and which carries trace
  context into and out of envelopes with the W3C propagator; each gives the CLI the `Gauges` it
  hands the control plane. It knows neither the
  backend nor the frontends.
- `orbit.agent`: the backend, described in [The backend's code](backend.md).
- `orbit.execution`: how work runs, described in [Execution](execution.md).
- `orbit.headless`: the frontends without a user interface, which run a job through a control
  plane from the command line, speaking only the protocol. `overview_progress`
  is Domain: from each event, link state or Ctrl+C, what `orbit overview` sends, the line it
  prints and how it ends, with its exit code. `overview_policy` is Domain too: whether
  `orbit overview`'s options conflict, how it bootstraps the docs bundle given whether the project
  has one, and which hand-offs to a running orbit it refuses, with their wording; the CLI only
  gathers the files git tracks, or outside git looks for `docs/index.md` on disk, asks
  `orbit.protocol`'s `has_bundle`, and exits. `overview_run` is Application: `write_overview`
  carries those decisions out over a `Connection` port, a session's `send` and `events`, which
  the CLI gives it and the tests fake. It imports neither the backend, the CLI nor
  `orbit.client`. The same package runs `orbit batch`: `batch_status` is Domain, what `orbit
  batch status` says of the batches; `batch_progress` is Domain too, what `orbit batch` makes of
  the control plane's answers while it greets it and starts, stops, resumes or deletes a batch,
  reads the batches or follows one; and `batch_run` is Application, carrying those out over the
  same `Connection` port. `orbit overview`'s bootstrapping of the docs bundle has its own Domain
  rules too: `bundle_progress`, how `orbit overview` bootstraps the docs bundle, and
  `task_landing`, when a task `orbit overview` follows has settled. `orbit habitat` is built
  the same way: `habitat_progress` is Domain, what it shows of each habitat and makes of a
  build's events, and its confirmation rules (`make_confirmation`, `pick_confirmation`,
  `word_confirming`); and `habitat_run` is Application, reading the habitats, building one and
  confirming one (sending `ConfirmHabitat`) and reading each role's memory use (sending
  `ReadMemoryUse`) over the `Connection` port (see [The habitat commands](../habitats/commands.md)).
  `orbit status` too: `status_progress` is Domain, what it makes of each answer, refusal of its
  own commands, error and link change, giving up on a reconnect; `status_report` is Domain, what
  it reports and how it prints it; and `status_run` is Application, `read_status`, greeting,
  watching the control-plane stream and folding the answers into the report (see [Checking on a
  server](../serving/status.md)).
  The driving-orbit skill's driver, outside the package, keeps its rules in one too:
  `drive_progress` is Domain, how it words sessions, tasks and events, which sessions work and
  what waits for the owner, and its exit codes (see [Driving orbit from an
  assistant](../serving/driving-skill.md)).
  `orbit batch`, `orbit habitat`, `orbit status` and `orbit overview` share one exchange with a running orbit serve: `exchange` is
  Application, holding the `Connection` port, `pump_events`,
  `send_command`, which sends a command in its envelope under its id, `Say` with `say_lines`,
  which says each of a sequence of lines, `Channel`, the bundle of a job's connection, its link (or
  none) and its `Greeting`, which every job takes, and `exchange` and `wait_for`; `listen`, which watches the link, pumps the events and runs any extra item
  sources beside them (`Source`, such as `orbit overview`'s Ctrl+C), hands the workflow every
  item they put, turns a lost link into `Failed` and stops the pump and the sources however it
  ends; and `converse`, built on `listen`, which greets with its `Channel`'s `Greeting` (the client
  and the command's own `Hello` id), then hands
  the workflow every event and link change after the hello, the greeting's own answers included,
  as `orbit status` needs the `Welcome`; `exchange` is built on it, and waits for the catalog, failing
  without asking the workflow when the hello is refused or the link fails or closes first, then
  hands the workflow the catalog and the events and link changes after it, turns a lost link into
  `Failed` and stops the pump however it ends. Both pass on any extra sources to `listen`; an
  item a source puts before the catalog ends `exchange` as that item, as `wait_for` ends with
  any such item put before the event it picks. The events ending fail `wait_for` and `exchange`
  with the closed wording they're given, `exchange`'s from its `Greeting`, the shared `CLOSED` by default. `write_overview` runs its
  state machine in `exchange` on the `Channel` it's given, its `OverviewRun` holding the rest, with
  its Ctrl+C as a source, and the CLI greets with its own closed line: `begin` takes
  the catalog and attaches, and `settle_outcome` makes the overview's `Outcome` of a Ctrl+C
  before it; `exchange_progress` is Domain, what those make of the catalog (`pick_catalog`, given the
  hello id), a command's answer (`pick_answer`, accepted with its id or `pick_refusal`), a refusal, the link failing or the events ending, with the one `Failed` that
  `overview_progress` uses too, whose `Item` adds its `Interrupt` to the exchange's, and the interrupted exit code 130. On the CLI's side,
  `orbit.cli.finding` finds a control plane: the serve running here
  (`find_local_control_plane`, given the client files and what a refused token says, or the
  default files, as `join` and `orbit overview` use), the one `--connect` or `--remote` names
  (`find_named_control_plane`), or either (`find_control_plane`, as a `Seeking` says, refusing
  `--state-dir` beside the named one, for `orbit status` and `orbit web`), and words finding none
  once (`word_no_serve`, given the command and whether `--connect` and `--remote` apply).
  `orbit.cli.joined` joins what was found (`join_found`, which `join`, saying the command's own
  `NO_SERVE`, `orbit status` and `orbit overview` use), closes the client after
  (`close_after`, which `orbit overview` closes its connection through, in process too), fails with status 1 (`fail`) and detaches on Ctrl+C with status 130
  (`follow_detaching`), for `orbit batch`, `orbit habitat`, `orbit status` and `orbit overview`
  alike. Each of
  their commands asks in one step: `ask_joined` joins as an `Asking` says, runs the workflow on a
  `Channel` of the joined client, as connection and link, and the `Asking`'s greeting, built once
  per module from its client and its `HELLO_ID`, closes the client and fails on `Failed`, and
  `follow_joined` does the same for a command that follows, detaching on Ctrl+C.
- `orbit.cli`: the composition root, and the only place the two sides are wired together: it
  plugs the external adapters into a `WorkspaceHost` and builds a `ControlPlane` around it.
  `orbit serve` hands the `ControlPlane` to `ControlPlaneServer`, on the main thread's event
  loop. `orbit overview`, when no `orbit serve` runs here, builds one in-process (`open_backend`
  and `run_in_process` in `backend`) and runs it on its own thread and event loop through
  `ThreadedSession` (from `orbit.execution.threads`), so neither side's work stalls the other;
  `orbit-tui chat --local`, in the `orbit-tui` repository, builds its in-process backend with
  the same helpers. A frontend joining a control plane builds no backend: it holds an
  `orbit.client.WebSocketSession`, as `orbit status`, `orbit web`'s relay and `orbit-tui chat
  --connect` do.
  It's a module per command (`web` for `orbit web` through `web.start_web`, `runner` for `orbit runner` through
  `runner.start_runner`, `egress` for `orbit egress` through `egress.start_egress`, `serve`,
  `status`, `overview`, `init`, `certs`, `config` for `orbit config show`, `batch` for the `orbit
  batch` subcommands `init`, `check`, `start`, `status`, `stop`, `resume` and `delete`,
  `habitat` for the `orbit habitat` subcommands `status`, `build` and `confirm`, and
  `maintenance` for `version`, `db` and `token`), with `backend` wiring the adapters for serve
  and an in-process backend alike, `config_text` how
  `orbit config show` prints the configuration and the skill map, `options` the options they share and `errors` how
  they exit; `finding` which control plane a frontend joins, the one it was asked to join or
  the one `find_local_control_plane` finds running here; `joining` how it connects to it, with
  the token or client certificate it shows it (`resolve_client_files`), and the token and TLS
  context it reads for a URL (`read_credentials`, TLS for a `wss://` URL alone), which finding's
  probe uses too; `served` the workspaces `orbit serve` serves, added with `--add` or cloned while
  it's served; `telemetry` starting the telemetry the user config asks for and stopping it on
  exit; and `runtimes` the runtimes agents run on, by name, and the launchers a workspace's
  enabled roles need, once each executable is found on `PATH` and recent enough; its `__init__` registers the commands on the app. `orbit status` joins a control
  plane through an `orbit.client.WebSocketSession`, on an event
  loop of its own. `orbit overview` hands `orbit.headless`'s workflow the session of the `orbit
  serve` that `find_local_control_plane` finds, or else of the backend it builds in-process, on
  its own thread through `ThreadedSession`.

These rules are enforced by `lint-imports` (see `[tool.importlinter]` in `pyproject.toml`, and
[Code types](code-types.md)).

The protocol names configured things, not built-in roles: `SendMessage`, `FireTrigger` and
`ResetConversation` name the agent or trigger they're for, lane and task-origin names
(`BusyLane`, `TaskOrigin`) are plain strings, and the names orbit fixes, such as `WORK_LANE` and
`SUPER_REVIEW`, are constants in `orbit.protocol` that every frontend and the backend use; the
backend refuses a name it doesn't know, naming the valid ones. So new roles and triggers don't
grow the protocol. The [generic commands plan](../plans/00001-refactor-generic-commands.md)
records why.

---
type: concept
title: The backend's code
description: The three layers of orbit.agent, the external adapters, the application's workflows and the domain's rules.
covers:
  - src/orbit/agent/**/*.py
---

# The backend's code

`orbit.agent` is the backend, with no UI imports. It has three layers, `external`,
`application` and `domain`, each importing only the ones below it, as the import contracts hold
(see [Code types](code-types.md)). The CLI wires its adapters in (see
[Architecture](architecture.md)), taking the names it needs from `orbit.agent.api`, which
gathers them from the three layers. That module is the CLI's only door into `orbit.agent`: an
import-linter contract fails if a module of `orbit.cli` imports `orbit.agent.domain`,
`orbit.agent.application` or `orbit.agent.external` directly, so a name the CLI newly needs is
added to `orbit.agent.api`; the tests import names from their defining modules, and
ruff's `TID251` (banned-api) fails if one imports `orbit.agent.api`. The package
itself imports nothing, so importing a module of the domain loads the domain and the protocol
alone: about 0.3 s, where it took 1.3 s while the package gathered the names and loaded every
layer with them.

## External

Adapters that reach outside the backend. `ClaudeCliRunner` launches agents as
`claude -p --output-format stream-json` runs connected to orbit (`run_agent`, and `converse`
for the planner, which resumes its Claude session turn after turn); every agent's process,
Claude Code's and Kiro's (`KiroAcpRunner`), starts through the `Spawner` port in the
`ContainerPlace` its launch names (a container and its directory), by way of `cli_turns`' `started`, the spawner reaching each runner in its
`RunnerWiring` (each runner requires one, with no default), carrying the launch's
`process_tag`, which the desk's `new_process_tag` always draws, as the `SpawnOptions`' `process_tag`
(a step, launched by no desk, gives none); the CLI builds one spawner once, `ContainerSpawner`
(in `container_spawner`) over the habitat runtime, starting every command in its container
through the runner, as there's no host path;
verification steps start through the same spawner, by way of the step runner
`build_step_runner` (in `checks`) builds over it, in the place each caller passes: the habitat
proof runs `setup` and the task checks in a `ContainerPlace` (see
[Building a habitat](../habitats/building.md)), as do a task's verification (`verifier`'s),
`run_check`, the recheck and named sets
([In the habitat](../verification/steps.md#in-the-habitat)), and an agent's turn runs in a
`ContainerPlace` of its own ([How a turn runs in a container](../habitats/runs.md));
`McpHost` is orbit's
MCP server, whose middleware lists each agent's own tools and passes its calls to proxied
ones on; `StdioConnector` (in `mcp_stdio`) starts an external MCP server's command as a child
process and speaks MCP with it, and `EnvironmentCredentials` (in `environment_credentials`)
fills its variables in from orbit's environment, and `CredentialsFile` (in `credentials_file`)
from `credentials.toml` in the config directory; `CheckoutCoderTree` (in `checkout_tree`) is the coder's tree, a checkout of the workspace's mirror, reading your repository's history through a `GitCoderTree` (in `git_tree`), with which it shares `git_tree`'s functions for work in a tree; `git_patches` holds the flags that pin `git show`'s patches whatever the repository's config and reads them into the domain's `FilePatch` values, paths unquoted; `repository` finds the
git repository a workspace is in, fingerprints it, and places orbit's directory in it
(`orbit_dir`: `.git/orbit`, or `.orbit` outside git); `config_file` reads
`.orbit/config.toml`, keeping the known skills its roles and `[[skills]]` entries name with
`known_skills`, refusing a personal or shipped role's unknown skill naming the file that named
it, and checking that its `[[skills]]` paths are in the workspace, and for
`orbit config show` what the configuration is resolved from
(`read_config_sources`), and the checks it sets again when a landing changes it
(`read_checks`), or as a coder's work writes it (`load_checks`, which opens no file in the checkout, leaving instructions and prompts as written and reading no skill, but refuses by stat alone a named file or skill path that's missing, escapes the checkout or, for a file, isn't a regular one), and `role_instructions` the instructions files its roles and your
personal roles name (`resolve_instructions`);
`built_in_roles` reads the built-in roles from `instructions/roles.toml` and their
instructions from the Markdown files it names (`read_instruction_files` names them);
`skill_files` reads the skills shipped in `skills/` and the project's in `.orbit/skills/`,
a folder each, file by file (`read_skill_library`), with the shipped skills' names
(`skill_names`) and each file of a skill's folder (`skill_paths`);
`reference_config` generates the reference config from the models and the built-in roles,
every setting a project can change commented out at its default under what it does
(`render_reference()`), and `uv run python -m orbit.agent.external.reference_config` writes
it to `reference/config.toml`, the copy shipped with orbit, which a test keeps in step;
`config_init` writes that copy to a project's `.orbit/config.toml` for `orbit init`
(`init_config`), keeping a file it replaces as the next free numbered backup, and for
`orbit init --update` adds to the file what it doesn't mention (`update_config`), and for
`orbit init --roles` copies the built-in roles' instructions beside it and adds the
commented-out lines that switch the roles to their copies (`add_roles`), and for
`orbit init --skill` copies orbit's skills into the project's `.orbit/skills/`
(`add_skills`), and for `orbit init --user` writes the user reference config,
`reference/user-config.toml`, which `render_user_reference` generates from the user settings'
models (`render_user_reference()`) and `uv run python -m orbit.agent.external.user_reference`
writes, to your own `config.toml` (`init_user_config`), and for `orbit init --user --update`
adds to that file what the user reference has that it doesn't mention (`update_user_config`); `checks`
runs a verification step as a process (`run_step`); `processes` runs a program to completion
without leaving it behind (`spawned` with `GroupStop.ALWAYS` stops the program's process group even once the program has exited); `podman_runner` is the one adapter that runs the Podman CLI (`PodmanRunner`): it starts a runner's containers from specs its rules accept, giving a mapped user the directories the runtime made to mount its binds and writing a spec's home files into its user's home as that user before it returns, and removing the container when either fails, raising `ContainerRefused` with the rules' reason otherwise, as it does for a listing by a refused label, an `exec` its rules refuse (`check_exec`) or a container that isn't the runner's, runs commands in them through a relay that delivers signals to the command in the container, as `podman exec` doesn't, and leaving a command's block, even after the relay was killed, stops the relay's `podman exec` client and then kills the command in the container if it still runs, waiting a moment for a command just started to record its pid, samples a turn container's cgroup memory every 10 seconds while it lives, reads a container's CPU time from its cgroup's `cpu.stat`, stops, lists (the port's `ContainerInfo`) and prunes them, removes a crashed runner's leftovers, removes a workspace's images but those kept, passing over one Podman says is in use, removes a workspace's run network once its gateway is disconnected, keeping one another container is on, and raises `PodmanFailed` with Podman's message, never passing Podman `PODMAN_USERNS` or `CONTAINER_HOST`; `runner_wire` is the runner's wire, closed pydantic models one JSON object a line, carrying the domain's `BindMount` and `RunNetwork` and the port's `ContainerInfo` as fields held to the same strictness, the requests (`start`, `start_pod`, `stop_pod`, `exec`, `stop`, `list`, `processes`, `prune`, `build`, `add_slice`, `configure_registries`, `remove_images`, `remove_network`, `gateway`, `capacity`, `memory_use`, `cpu_use`), an `exec`'s frames from either side, the stdout and stderr chunks of an `exec` or a build, and the runner's outcomes (`started`, `started_pod`, `containers`, `processes`, `done`, `built`, `removed`, `gateway`, `capacity`, `memory_use`, `cpu_use`, `watching`, a watched `exec`'s first, `exited`, `refused`, `failed`), with byte chunks base64 and lines of at most `MAX_LINE_BYTES`, 1 MiB; `runner_server` serves `PodmanRunner` on a Unix socket of mode 0600 (`serve_runner`), having removed its leftovers, answering a `capacity` with what it's given to find it with, by default `meminfo`'s `read_memory_capacity` (the tightest `memory.max` of its cgroup and those above it, else `MemTotal`, parsed by the domain's `runner_memory`), one request a connection, each with exactly one outcome, mapping `ContainerRefused` to `refused` and `PodmanFailed` to `failed`, and relaying an `exec`'s session; `runner_client`'s `RunnerClient` implements `HabitatRuntime` over that socket ([The runner](../habitats/runner.md)); `git_mirror`'s `GitMirror` keeps a workspace's bare mirror in the state directory, and `git_checkouts`' `GitCheckouts` implements the `Checkouts` port with shared checkouts from it ([Mirrors and checkouts](../habitats/mirrors.md)); `workspace`
fingerprints the git working tree; `usage_api` fetches the Claude subscription's usage
limits (`UsageApi`) with the token in `~/.claude/.credentials.json`; `local_zone` is the
machine's local time zone as the C library tells it (`LocalZone`), which the `schedule`
triggers' cron expressions are read in; `sqlite_store` is the
`SessionStore` port's adapter (`SqliteStore`): saved sessions and each repository's super
review count, record moves and schedules' last-fired times in `orbit.db` in the state directory, with `session_locks`' lock files while
an orbit has a session open, `sqlite_schema` creating, migrating and opening the database,
`sqlite_log` holding the events' log's statements, `sqlite_backup` copying it to a backup and `sqlite_errors` telling its errors apart;
`directories` picks the state and config directories (`resolve_state_dir`,
`resolve_config_dir`). `WorkspaceLock`
(in `workspace_lock`) is the lock the orbit owning a repository holds.
`ControlPlaneServer` (in `control_plane`) is the server adapter: it serves `ControlPlane`
over a WebSocket (starlette on uvicorn, through `embedded_server`'s `EmbeddedServer`, which
leaves signals to the program), one `SessionConnection` per frontend that shows the token,
turning frames into commands and events into frames, and traces each WebSocket it accepts
in an `orbit.connection` span until it closes; `TokenFile` (in `token_file`) is the
token it checks, read afresh for each frontend, and rotates it, `tls_warnings` (in `tls`) checks
the server's TLS settings, key and certificate before it listens, with the messages in
`tls_messages`, `RunFile` (in `run_file`) says where it listens, both written through
`whole_files`, and `user_config` reads `[storage]`, `[server]`, `[remotes]`, `[roles]`,
`[habitats]` (`read_habitats`), `[images]` (`read_images`) and the runtimes' model aliases in `[runtimes.<name>.models]`
(`read_user_models`).
`certificates` is orbit's own private CA, the server and client certificates it signs and the
bundles that carry a client's to it, and `CertsDir` (also there) is the `CertificateFiles`
port's adapter, the files in `certs` in the config directory. `worktree_locks` holds one
in-memory lock per repository's shared git directory (`find_worktree_lock`), which
`git_tree.try_worktree` takes around the `git worktree` commands that list or change its
worktrees, for the coder's tree and for `clone_loss` alike, so the sessions one orbit runs
never run two at once.

## Application

`ControlPlane` (in `control_plane`) is what frontends connect to: each
`SessionConnection` (in `connection`) from its `connect()` implements `Session`. It owns
what's shared: the connections, the `Outbox` (in `outbox`), which stamps each event with its
`seq`, the session it belongs to and the trace context of the span current, every stream's
`Handshake`, the `UsageMonitor` and `BackgroundRuns` (in `background_runs`), which runs the
background test rounds of every workspace, each traced as an `orbit.check_set` span by
`RoundTraces` (in `set_trace`); it routes every command to the `WorkspaceHost` of the
workspace it's for, handling each in an `orbit.command` span (`command_span`, in
`command_trace`) and recording a connection's `Hello`, attaching and detaching on its
`orbit.connection` span (in `connection_trace`), and passes each host's events to the
connections; `PlaneGauges` (in `plane_gauges`) registers its live gauges with the `Gauges`
port; frontends add and
remove workspaces through its
`WorkspaceSource` port, which `orbit serve` fills and a local orbit doesn't. `WorkspaceHost` (in `workspace_host`) is one workspace's
backend: its open session, lanes, agents and workspace lock; it takes the commands routed
to it, the `HostCommand` union, asks the domain what follows, drives the ports and publishes its events. Its
`HostParts` name what it's built from: every host has its `agents`, the `store` its sessions
are saved in, the `ledger` its usage is recorded in, the `habitat_runtime` its containers
start with, its `settings`, the `fallback` its events go to while the store can't take
them, its `verification`, `storage` and `habitats` settings, what `recover`s the fallback
files, its `telemetry`, its `schedule_clock`, the `draw_seed` its scenario steps' seeds
come from and the `read_findings_folder` that reads a background set's findings, so its desk, work lane, trigger engine,
event log and run site are always there, and the other parts have defaults. The parts its
lanes, seats, halt, trigger engine, work commands and tracing are built from
(`LaneParts`, `ReviewHooks`, `Lanes`, `SeatHooks`, `HaltHooks`, `TriggerHooks`,
`CommandParts`, `TurnSite` and the four tracing types) are required the same way, as the
host gives every one. Its `Agents` always have what reads the planner's role and
the checks again, lists files, scans a turn's
container, proxies MCP servers and fetches pages; only what a plain directory lacks (the
tree, the mounts, the gateway and the turn containers) is optional there, for the hosts tests
build without them: Entry builds a host only for a git repository, as `open_workspace` in
`orbit.agent.external.served_workspaces` refuses any other directory with `NotARepository`, a
`WorkspaceUnavailable`, before it takes the workspace's lock.
`SessionActivity`, `SessionSnapshots` and `CatalogEntries` (in `host_views`) assemble what
the frontends see of it: what's in progress in its open session, the session's snapshot and
the workspace's entry in the catalog. `Tasks` (in
`tasks`) holds the `TaskBoard`, marks tasks running and finished, and is the one place that
publishes the board, whole, once its callers have changed it; beside it are the
application's default effects, `read_utc_clock` (the time now, in UTC) and `make_id` (a fresh
32-hex uuid4 id), which every workflow that tells the time or makes ids takes as a parameter's
default, so tests pass their own, as the planner does for its turn ids and the desk, through its
`Agents`, for its request ids. `WorkLane` (in `work_lane`) is
the work lane: it runs the board's tasks one at a time, queues a fix after each failed step
and lands work that passes, and `WorkTurns` (in `work_turns`) decides when it runs: when the
user asks (`ctrl+r`), when a review queues work
unless the user held it,
and again by itself once the usage limit
that stopped it resets, timed by a
`LimitPause` (in `limit_pause`), saying meanwhile until when, why and on which runtime it's
paused, which
`SessionStates` (in `session_state`) publishes with the session's state; each coder's task takes one of the control plane's
`CoderSlots` (in `coder_slots`) first, and each is traced as an `orbit.task` span by
`TaskTracing` (in `task_trace`), current while it runs so what runs it records on it, and
linked to the span that started its run, which `WorkTurns` keeps for the run.
`AgentRun` (in `agent_run`) sees one task through one agent, keeping its check window in a `RunWindow` (in `run_window`) of its own, empty at the start of every run and kept in memory for that run only, which it feeds (`see`) the tool calls the agent's stream reports, each start classified by its `orbit_tool`, Orbit's own name for the tool as marked from its launcher's `orbit_tools`, and on which it records (`record`) on each `run_check` start how the step came out (killed every time counts as failed) with the trees written before and after it, the after one written once git ignores the files the step created, and retires (`retire`) the start of a `run_check` that doesn't run its step (refused, cancelled by the agent, cut short by the run's end, or failing as its steps are listed, as when git can't read the base's spec marker), told by the ticket `admit_check` gives each call as it arrives, so no later run of the step attaches to it, even when the stream reports that start only after the call was answered; the `RunWindow` holds its scan as one state, replaced whole, a `TurnScan`, and, once `AgentRun.start_turn(container_id)` says a turn started in a container of its own, scans that container, the turn's launch given, as its `note_own_process`, the note `RunWindow.start_turn` returns, through which the runtime tells that turn of the processes it starts beside the agent, such as Kiro's forwarder, so they and those under them aren't strays, every process in it, taking a baseline against which `find_strays` tells strays, through the `ContainerScan`, which takes no tag, that the desk's `container_scanner` makes (`make_container_scanner` in `container_processes`, over the habitat runtime's `list_processes`, a `RuntimeFailed` read as a `ProcessScanFailed`), its baseline dropped by `start_turn` and taken afresh at the turn's first tool call, as `find_baseline_move` (in `stray_processes`) says: scanned by `see_orbit_call` at a first Orbit tool call, or refused by `see` at a foreign call's start before the baseline lands, and trusted only once `see` has the turn's first start of one of Orbit's tools, that call's own start, before any foreign start, which otherwise refuses it even when landed, as `find_start_move` (in `stray_processes`) says, which `find_reuse` waits for as it does for the claim's start, and, for each claim that the task is done whose verification checks the work, finds with `find_reuse` what verification may count passes from, a `Reuse` of the window once the stream reported that claim's own `complete_task` start, told by the `CompletionTicket` `admit_completion` gives every `complete_task` call Orbit receives, refused ones included (waiting up to `COMPLETION_WAIT`, five seconds, as the stream moves) with no strays, otherwise a `ReuseStop` saying why not (`no_baseline`, naming the foreign tool a turn opened with, kept by `find_opening_tool` (in `stray_processes`), or saying the process scan failed, `completion_not_seen`, or `strays`, listing their commands by `word_strays`), as `find_baseline_stop` and `decide_reuse` (in `check_reuse`) decide, in that order, none for an agent that exited without claiming, which `AgentRun` hands the verifier as the `Claim`'s `reuse`, in the environment of the `StepImage` the verifier's `StepImages` chose as the run started, which it hands in a `StepContext`, with the call's request, as the `Claim`'s `context` and to `run_from`, so its steps run there (see [Verification steps](../verification/steps.md#in-the-habitat)); `AgentDesk` (in `desk`) launches agents and routes their calls by token,
delivering each the skills it's given, in its instructions and through `read_skill`, with
`SkillDelivery` (in `skill_delivery`), tracing each agent's process as an `orbit.agent.process` span and each of its calls as an
`orbit.agent.request` child of it with `AgentTracing` (in `agent_trace`), and passing calls
to MCP servers' tools to a `ToolProxy` (in `tool_proxy`), which owns the workspace's
connections to the servers, lazy, shared or the agent's own, closed when idle, holds the
calls that need the user's approval in the session's `ToolCallApprovals` (in
`tool_call_approvals`), and traces each call as an `orbit.mcp.call` span, filling the
servers' variables from
`LayeredCredentials` (in `credentials`), orbit's environment first, then `credentials.toml`;
`Verifier` (in `verifier`) runs the task checks, asking the desk's agents, their one owner, for
them as each verification starts, after the task's spec steps, which it asks its `SpecSteps` (in
`spec_steps`) for (see [Finding proofs](../reviews/proofs.md#spec-lint-and-spec-tests)) and keeping only that run's progress, each run for an agent's
call timed as an `orbit.verify.step` child of the call's span, and given a `Claim` with its `Reuse`,
marking the leading steps `count_reusable_steps` counts `reused` rather than running them; `Lander` (in `landing`) commits and merges
verified work; every lane of the roles' but the one whose roles merge runs on a `LaneRunner`
(in `lane_runner`), which starts its tasks by itself, one at a time, or for the review lane up
to `review_slots` at once, and for the scenario writer's up to `scenario_slots`
(`count_lane_slots`, in `orbit.agent.domain.role_lanes`), through `SideBySide` (in
`orbit.execution.side_by_side`), unless a halt stops it,
skipping those on the runtime whose pause the work lane waits out, and `Lanes` (also
there) holds the lanes by name; `TriggerEngine` (in `triggers`) fires the triggers on the
events of a task's end, queuing their tasks; `ReviewLane` (in `review_lane`)
finds the reviews due, which the lens triggers queue and it books into batches, queues
the super review and runs them on its lane's runner, beside the work, each traced as
an `orbit.review` span by `ReviewTracing` (in `review_trace`), and the lane's tasks of other
roles as the runner runs any lane's; `SetRuns` (in
`set_runs`) runs the named sets triggers name, each in a checkout of the base's latest
commit made from the mirror, one run at a time with one more queued behind it, each run traced as an
`orbit.check_set` span by `SetTracing` (in `set_trace`); `UsageMonitor`
(in `usage_monitor`) fetches the usage limits on a schedule and after an agent's turn; these
run their work through `Background` (in `lanes`), which reports a crash rather than
losing it, and the work lane's and the planner's turns run through a `TurnSlot` each (also in
`lanes`), which refuses a second turn and shows the lane busy while one runs;
`PlannerChat`
(in `planner`) is the planner's conversation, running each turn and publishing how it ended;
`PlannerSeat` (in `planner_seat`) is the planner's place in the session: it holds the current
`PlannerChat` and its turns, starts, cancels and resets them, and closes the planners a
switch or reset retired once that's done; each turn is traced as an `orbit.planner.turn`
span by `PlannerTracing` (in `planner_trace`), current while it runs so the `PlannerChat`
records on it; `SessionKeeper` (in `keeper`) is the open session:
it saves it after every change once it's used, and opens, renames and deletes saved sessions
through the store, each under its lock; `SessionSwitcher` (in `switcher`) switches the
session between saved ones: it lists, opens, renames and deletes them through the keeper,
opens another or a new one in place of the one open, restoring the auto state from the
`autopilot` its `SwitchParts` require, and holds what the session's agents have
spent, which `UsageAccounting` (in `usage_accounting`) adds each of their turns' cost to, by
role and under the role consulting, and records; `WorkCommands` (in `work_commands`) handles the other commands, the prompts, tasks,
board and agents' work, refusing those that name no such agent, lane or trigger, and
queueing those that start work while the session is read-only; `Takeover` (in `takeover`)
keeps whether the session is read-only, as one closed state (owning, watching the lock, an
offer open), which the other parts read through it, tries a
read-only session's workspace lock, through the `RepositoryLock` port, until the
repository is free, and holds the offer of it until the user answers;
`ReviewCount` (in `review_count`) keeps the repository's super review count apart from
any one session; `Schedules` (in `schedules`) fires the `schedule` triggers once the
workspace opens, or once a read-only orbit takes the repository over, on a `ScheduleClock` the CLI gives the machine's local time zone, and
`FiredTimes` keeps the time each last fired, both saving through a `KeptValue` (in `kept_value`), which saves the value last asked for, one save at a time, and retries it once a storage halt is resumed; `RecordMoves` (in `record_moves`) moves a record a task names whose
number another record took, keeping each move in the store and telling the planner; `SessionSettings` (in `settings`) holds the open session's settings, at
first those given at startup (a session opened brings its saved ones, but for the pinned
ones, which keep the given), and the models they may choose from; `outcome` and
`ReportedOnce` (in `failures`) turn a failing call to the store into its error and report a
failing save once, until a save works again; `Handshake` (in `handshake`) opens every stream:
it refuses commands until `Hello`, answers it with `Welcome` and publishes what the frontend
needs to show the session, then starts the background work. `certificate_issuing` holds the workflows of `orbit certs`:
making the CA and a server certificate (`init_certificates`), renewing the server certificate
(`renew_server`), issuing a client's (`issue_client_certificate`), each setting the old files
aside before it writes the new ones, and listing them (`list_certificate_lines`). `ports` defines what it needs
from outside (`AgentHost`, `AgentLauncher`, `Spawner`, `HabitatRuntime`, `CoderTree`,
`StepRunner`, `ReadChecks`, `UsageSource`, `SessionStore`, `CertificateFiles`).
`Spawner.spawn` yields a `RunningProcess`, what Orbit's callers use of a started process (its
streams, `wait`, `communicate`, `returncode` and `send_signal`), which `asyncio.subprocess.Process`
is; `HabitatRuntime` starts containers, runs commands in them as `RunningProcess`es, and stops
and lists them (`ContainerInfo`), raising `RuntimeFailed` on a refusal, a failure or a runtime
that doesn't answer.

## Domain

The rules, with no I/O: the `TaskBoard` (in `board`: task order, statuses, fix
chains), `task_times` (when a task and its verification started and ended as its status
changes, ending in one of `FINAL_STATUSES`, which, with `CUT_SHORT_STATUSES`,
`ENDED_FOR_GOOD_STATUSES`, `ACTIVE_STATUSES`, `UNSETTLED_STATUSES`, `QUEUED_STATUSES` and
`OPEN_STATUSES` (queued or unsettled) and `STILL_TO_RUN_STATUSES` (unsettled or cut short),
`orbit.protocol` defines once; `board.LEFT_BY_RUN_STATUSES` (those a run leaves alone) and
`batches.ENDED_UNDONE_STATUSES` are derived from them) and what a crash leaves of its tasks (`interrupted`), `endings` (why a task ended
other than completed: a line for the board and the full text), `refusals` (`Refused`, a
command the rules won't carry out, and why, and `ArgumentsRefused`, an agent's tool call refused for its
arguments, which every reader of an MCP tool's arguments that can refuse them returns: `read_task_suggestion`, `read_proposed_skills`, `read_review_suggestion`, `read_dismissal`, `read_finding_report`, `read_habitat_need`, `read_new_report`, `read_report_id`, `read_peer_text`, `read_change_request`, `read_revision` and `read_pair_proposal`, but for `read_habitat_proposal`, which returns its own `ProposalRefused` (in `habitat_proposals`), naming the argument at fault and why; the Application answers each `ArgumentsRefused` with the desk's `refuse_arguments`, an error reply saying its text), `tool_arguments` (the one way the domain reads a tool call's text arguments: `read_text`, an argument as text, empty when it's missing, which the readers that can't refuse, such as `read_task_id`, `read_goal_summary`, `read_consultation`, `read_skill_file_request`, `read_give_up_reason` and `read_progress_note`, build on, as do the bodies, prompts, reasons and finding ids of `read_finding_report`, `read_task_suggestion` and `read_dismissal`; `read_words`, that text on one line, for their titles; `read_optional_text`, `None` when it's missing or null, for `read_draft_move`'s `before`; and `read_string`, `None` for anything but a string, for check reuse's `read_check_step` and `read_summary`; `read_object`, an argument as a mapping, `None` when it's missing or not an object, for `read_pair_proposal`'s contract; and `read_number`, an argument as a number, a default when it's missing or null and NaN when it isn't a number, for `read_background_ask`'s hours. A contract in `tests/test_contracts.py` fails on any other `arguments.get(` in the domain but the reads of values that aren't text it lists, such as `read_page_number`'s page, refused with `NO_PAGE`), `command_targets` (which task, agent, trigger, consultation or tool call a
command targets, and the decision it makes, as its span records them), `verification` (`StepProgress`, each
verification step's status, kept by the `Verifier` and the sets' runs; when a task needs
verifying, how many fixes to try per step, and the fix prompt), `tagged_unions` (`TaggedUnion`, the pydantic metadata that saves a union of frozen dataclasses as `{key: tag, **fields}` from one mapping of tag to type, reading a record by its tag or an instance by its type, a tagless record as its optional default tag and refusing an unknown tag; a review job's kind, tagged by `type`, and a merge hold, tagged by `kind`, defaulting to `set`, are saved through it), `trees` (what writing the working tree as a git tree came to, `Tree`: its id, `GitFailed` when git couldn't tell, or `NotTaken` when none was written, as with no `WriteTree` port wired or a task that can't change files; `PathsChanged`, the paths that changed between two trees or why they can't be told; and `WrittenTree` and `ListedPaths`, what the `WriteTree` and `ChangedPaths` ports return: the tree's id or the paths, or `GitFailed`), `check_reuse` (the check window: an agent's tool calls since its last foreign call, each classified by Orbit's own name for its tool, its `orbit_tool` mark, a foreign one carrying the tool's reported name (`classify_call`), with each `run_check` run attached by `record_check_run` to its own call's start, or held until that start arrives, and `retire_check_call` dropping the start of one that won't run, or owing it until that start arrives, each paired with its start by its `CheckTicket` (the n-th call of a step is the n-th start of that step), and `count_reusable_steps`, a `ReuseOutcome` of how many leading picked steps its runs let verification count as passed, out of how many, and the `ReuseStop` saying why no more were, `stop_reuse` the `ReuseOutcome` of a stop that reuses none of them, its `ReuseReason` and a detail naming the foreign tool or the step, for which the window keeps the tools of the foreign calls in flight, the latest foreign tool since one cleared its entries, and on each entry the tool in flight as it started; counting the `complete_task` starts the stream reported, `completions`, and the calls Orbit received, `claims`, each by its summary, so a claim's `CompletionTicket` (the n-th call with a summary is the n-th start with it) pairs it with its own start, and the start of a call rejected for its arguments before it reached Orbit, which has no string summary, pairs with none (`is_completion_reported`); `Reuse`, a window with the environment verification runs in), `tools` (the names of Orbit's tools, `ORBIT_TOOLS`, which of them an agent is granted, `orbit_tool_grant`, and `OrbitToolNames`, the mapping of each of Orbit's tools as a runtime reports it to Orbit's own name, which `name_orbit_tools` builds from a runtime's naming and by which `mark_orbit_tool` gives a call's `ToolCallStarted` its `orbit_tool`, and `mark_container`, which gives a turn's `TurnStarted` the `AgentContainer` it runs in, if any), `inherited_env` (`inherit_variables`, the variables of orbit's environment an agent's process inherits: the variables a runtime allows, `InheritedVariables.EVERY_VARIABLE` for all of them, less those it drops, such as `PODMAN_DROPPED_VARIABLES`, the `PODMAN_USERNS` and `CONTAINER_HOST` Podman never gets; and `STEP_ENV`, `NO_COLOR=1`, the only variable a step's container gets beside its image's own), `containers` (`ContainerSpec`, what a container the runner starts holds: its image, user, `BindMount`s, each `read-only`, `writable` or `overlay`, variables, network (`none`, or a `RunNetwork`, the workspace's internal run network, named per runner, which reaches only the gateway and that workspace's other runs; see [Network modes and allowed hosts](../habitats/network.md)), memory limit, labels, `identity` (the `Identity` alias): `image`, the default, runs as the spec's user as it is, and `mapped` runs as `1000:1000` with uid and gid maps instead ([Mapped containers](../habitats/runner.md#mapped-containers)), and `home_files`, paths under its user's home and the text written there ([Home files](../habitats/runner.md#home-files)), and `RUNNER_LABEL`, `orbit.runner`, the label carrying the runner's id), `runner_checks` (`RunnerAccepted` or `RunnerRefused` with its reason, the answer each of the runner's checks gives, and `refuse_first`, which refuses for the first reason a check yields, the checks of `runner_rules` and `runner_networks` yielding their refusals in order, so the first problem found is the one named, and `read_removal`, what an image's `rmi` or a network's `network rm` did as a `Removal`: `REMOVED` for success or an exit of `REMOVAL_GONE`, 1, carrying the message it is given for one already gone, `IN_USE` for `REMOVAL_IN_USE`, 2, and `FAILED` for anything else), `runner_rules` (`check_spec`, whether the runner accepts a spec, `RunnerAccepted` or `RunnerRefused` naming the offender: a bind whose source has no known real path, isn't absolute or has a `.` or `..` component, whose real source isn't one of its roots or inside one, by whole components, or any bind with no roots; a target that isn't absolute or has a `.` or `..` component ("isn't an absolute, normal path"), or is `/`, `/proc`, `/sys`, `/dev` or under them; a source, its real path or a target holding `,` or `:`; an image or user that could be read as an option, an empty image, a variable name that isn't `[A-Za-z_][A-Za-z0-9_]*`, the label `orbit.runner`, a label name that is empty or holds `=`, a memory limit that isn't positive, a home file path that is empty, absolute, has a `..` component or a NUL, or ends in a directory, or home files holding more than `MAX_HOME_FILES_BYTES`, 512 KiB, together; `build_home_file_arguments`, the `exec --interactive` writing its stdin to one home file through `WRITE_HOME_FILE`, the `sh` that makes its directories and writes it owner-only under the user's home; `build_owner_arguments`, for a mapped spec with binds, the root `exec` giving the mapped user, through `OWN_BIND_PARENTS`, the root-owned directories the runtime made to mount each bind under a directory of the user's, none for an image spec or one without binds; `check_exec`, whether the runner accepts an `exec` request, `RunnerAccepted` or `RunnerRefused` naming the offender: an empty command, a working directory that isn't absolute or has a `.` or `..` component, or a variable name that isn't `[A-Za-z_][A-Za-z0-9_]*`, worded as `check_spec` words it; `build_start_arguments`, the Podman arguments that start one `StartKind` at a `StartPlace` (the runner's id, for the `orbit.runner` label, and the runner's owner id, `owner_id`, the id owning its roots), each kind carrying only its own inputs: a `ContainerStart`, a spec with its sources' real paths, is a `run --detach --init` idling under `sleep infinity`, each bind mounted from the real path `check_spec` checked, a mapped spec running as `MAPPED_ID`, 1000, with a `--uidmap` and a `--gidmap` for each of `build_id_maps`' maps; a `PodMemberStart`, a spec, its sources' real paths and the pod's id, is that run with `--pod` and no network or maps of its own; and a `PodStart`, the pod's labels and the `Identity` its containers share, is the `pod create --network none` carrying those labels and, for a mapped pod, the maps; `build_pod_start`, the `PodStart` of a pod `check_pod` accepted, from its labels and its specs' one identity; `build_id_maps`, a mapped container's `IdMap`s derived from the owner id, in container id order: `MAPPED_ID` to the owner id, and every other container id up to `LAST_MAPPED_ID`, 65536, in order, to the ids from 1 up to it that aren't the owner id, so no container id maps to the owner twice, no id is mapped twice on either side and none other to the runner's root; `build_exec_arguments`, those for `exec`, built from the container's id, the command, its working directory and its variables, with no spec; `build_wrapped_command`, a command run under `RECORD_PID`, the `sh` that records its pid; `build_signal_slots`, the `exec` delivering a signal to that pid through `DELIVER_SIGNAL`, the `sh` that waits a second at most for the pid file, as `SignalSlots`, the arguments before and after the signal's number, which the relay fills with each signal it forwards, and `build_signal_arguments`, those slots filled with one signal's number, which the adapter's kill uses; `FORWARDED_SIGNALS`, the six signals the relay catches and forwards (HUP, INT, QUIT, USR1, USR2 and TERM), and `check_signal`, which refuses any other, as `runner_wire`'s `signal` frame does; `OwnedKind`, `CONTAINER` or `POD`, what the runner lists, checks and removes as its own, and by it `build_list_arguments`, the `ps --all` of containers or the `pod ps` of pods filtering by the requested labels and the runner's own, `ListAccepted`, or `RunnerRefused` for the first label `check_spec` would refuse, such as `orbit.runner`; `build_own_arguments`, that listing filtered by one id, which the caller compares exactly; `select_own`, the listed containers or pods carrying every wanted label and the runner's; `word_not_own`, the refusal of a container or pod that isn't the runner's; `build_remove_arguments`, the `rm --force --volumes` of containers, taking their anonymous volumes but never a named one, or the `pod rm --force` of pods, which removes its containers' anonymous volumes unasked; `build_image_list_arguments`, the `images` filtering by a workspace's label and the runner's, refusing an empty workspace id, `choose_removable_images`, the `RemovableImage`s of the `ListedImage`s carrying both that are neither kept nor built on, through each image's `ParentId`, by a kept one, children first by how many images are built on each, newest first only breaking ties, each marked `Parents.KEPT` when built on a kept image and `Parents.PRUNED` otherwise, `build_image_remove_arguments`, the `rmi --no-prune` of an image built on a kept one, so its removal never takes the kept one, and the plain `rmi` of any other, which exits `REMOVAL_IN_USE`, 2, for one in use, and `IMAGE_NOT_KNOWN_MESSAGE`, the `image not known` that `read_removal` counts as removed, as another removal leaves an image gone; and `build_processes_arguments`, the `exec` of `/bin/sh` printing a record of every process in a container but itself through `LIST_PROCESSES`: its pid and stat line, read from `/proc` with the shell's builtins, and its command line, turned into one line by `command -p tr`, the one outside program it runs, with `parse_process_stats`, the `ProcessIdentity`s those records give, each with its parent's pid, or `StatsUnreadable` when the lines aren't whole records of three or a record's stat line isn't one of the pid before it, naming the first such line), `stray_processes` (`find_strays`, the agent's tagged processes, each a `ProcessIdentity` of pid, start time, command and parent pid, told apart by pid and start time alone, beyond its baseline, but those Orbit started for the turn and every process whose parent chain within the scan reaches one, or `UNSCANNED` when either scan is, a `ProcessScan` that couldn't be made, for want of a scanner or as it failed, which `is_scanned` tells apart), `usage_limits` (whether an
agent's error says it hit Claude's usage limit, and when a run a runtime's limit or outage
stopped starts again), `agent_errors` (`clean_agent_error`, which cleans any untrusted error
an agent reports of secrets and bearer tokens, makes it one line and cuts it, and Kiro's
`word_mcp_unreachable`, beside the `KIRO_MCP_UNREACHABLE` prefix `kiro_failure` checks),
`AgentTask` (in `agent_task`:
what orbit replies to an agent, and when its work is verified), the `AgentRegistry` (in
`agents`: agent ids and tokens), `roles` (built-in roles, loaded from their `roles.toml` and
given their instructions, which of a role's fields go together, and the tasks orbit queues in
them), `config` (`OrbitConfig`: the
limits, roles, verification steps, setup and skills by path a project file sets over the built-in defaults, and the skills in effect), `skills` (`Skill`, `SkillFile` and `SkillLibrary`, a skill built from its folder's files with its `SKILL.md`'s front matter, `parse_front_matter`, checked as Claude Code checks skills, and the library of the package's skill folders with the project's laid over them file by file, `load_skill_library`; and `SkillMapping`, a `[[skills]]` entry), `known_skills` (`keep_role_skills`, which keeps the skills a role names that the library has, warning of each other one a project's list names and refusing one any other layer names, and `keep_skill_mappings`, which refuses an entry's path that isn't in the project, then drops the skills the library lacks, and an entry left with none, warning of each), `layers` (the layers a setting comes from, the user config's role fields and personal roles, and each role resolved across them field by field), `config_report` (what `orbit config show` reports: each setting in effect by its dotted key with the layer it came from, and a key's settings; and the skill map, `skill_map`, where each role's agents get each skill), `config_update` (what `orbit init --update` adds to a project file from the reference config: the keys a table it has doesn't mention, after the table's last line, and the tables it lacks, at the end, never changing a line of it; and the lines `orbit init --roles` adds, pointing each built-in role at its copy of its instructions; and the checks an accepted proposal writes, in place of a file's steps and setup without changing its other lines, or of the reference config's examples of them) and `config_errors` (`ConfigError`,
what's wrong with an invalid file, and `load_section`, which reads one section of the user config for
every module that has one), `skipped_settings` (the keys of a project file no setting has, `find_unknown_keys`, read from validation's errors, `drop_settings`, which leaves them out, and the warning for each, `word_skipped`; the role and trigger tables meant for roles and triggers another version ships, `skip_unknown_tables`, and the unknown role names a project role consults or a trigger names, `drop_unknown_roles`; and the helpers every dropped name's warning goes through, which `known_skills` uses too: `find_unknown_names`, the unknown names of a list once each in first-seen order, `word_dropped_names`, a warning per name, and `join_skipped`, the warnings of many `Kept` values in order), `server` (`ServerSettings`, the user config's `[server]` with its `TlsSettings`, which files each TLS mode needs, where now falls in a certificate's validity, and which hosts are loopback), `certificate_names` (which names a server certificate holds: those it's made for, then the local names, and with `orbit certs server --keep` those it held), `bundle_target` (where `orbit certs client` writes a client's bundle, from its `--bundle`, `--url` and `--force`, or why it refuses to), `certificate_list` (what `orbit certs list` shows of each certificate: its expiry, days left, fingerprint and marks), `client_bundle` (what `orbit certs client --bundle` puts in a client's bundle: the CA, its certificate and key, and the `[remotes.<name>]` lines naming them where it's unpacked, which connect to a `wss://` URL alone), `remotes` (`RemoteSettings`, a `[remotes.<name>]` table, and which credentials go together), `ownership` (`WorkspaceOwner`, who a workspace lock names, and the read-only note), `checks` (the verification steps, the
setup step that makes a fresh checkout ready, and the checks a config sets as a landing
reloads them),
`catalog()` (in `catalog`, building the protocol's `Catalog` model in `orbit.protocol.events`: the workspace and its sessions, the agents' roles, the triggers and
the lanes), `ReviewPlanner` (in `reviews`: when to review, batches, rounds and caps),
`mapped_paths` (`CODE_EXTENSIONS`, the extensions that make a file code, and which paths
the skill map covers), `path_segments` (`is_path_segment`, whether a name such as a workspace id can be one segment of a path and a git ref), `review_sample` (which code files a super review samples, rotating
through them: `sample_files` and `with_sample`), commit
messages (`commits`), `coder_tree` (how the coder's work is merged into the base branch, how
its checkout catches up with that branch, and the notes on what earlier runs left) and `usage` (parsing the subscription's usage limits, and when to fetch
them again). `sessions` holds the rules of saved sessions: the `SessionRecord` and its format
(versioned, with the oldest version still read, or why a record is unreadable), how the list of
sessions summarizes and orders them, when one may be opened, renamed or deleted, and the
notes and settings a resumed session starts with.

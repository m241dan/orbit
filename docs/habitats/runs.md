---
type: concept
title: How a turn runs in a container
description: Every agent turn runs in a fresh container of its own, from the image its role's run starts from, as the mapped user, with its checkout, the mirror, its runtime's state and its home files, on the workspace's run network, reaching orbit through the gateway with an allow-listed environment, its memory limit held at the gate on containers' limits, a task's turn killed for memory restarted once in a fresh container of the same run and a second kill named in its outcome with its size and setting, the memory each turn used read from the runner as it ends and recorded on its span and in the store, and summarized per role for orbit habitat memory, labelled orbit.started-by with its orbit's id as every run container is, and removed once the turn ends, an agent's command run in a fresh Forge pod of its own sharing the agent's files with a /tmp kept for the run, shown as a shell command, its memory wait labelled a command and its span holding no command text, a restarted orbit serve, or a chat holding its workspace lock, removing those its own previous run left and no other orbit's, a read-only chat's id its own; the agents pane shows the container.
covers:
  - src/orbit/agent/application/turn_containers.py
  - src/orbit/agent/application/turn_memory.py
  - src/orbit/agent/domain/turn_memory.py
  - src/orbit/agent/domain/turn_specs.py
  - src/orbit/agent/application/control_plane.py
  - src/orbit/agent/application/pod_commands.py
  - src/orbit/agent/application/command_answers.py
  - src/orbit/agent/domain/command_places.py
  - src/orbit/agent/domain/command_endings.py
---

# How a turn runs in a container

Every agent turn runs in a fresh container of its own, as habitats are always on (see
[Habitat settings](settings.md)):
a task's run (the coder's, reviewers', the habitat builder's and every other task role's), and
each conversational turn of the planner and of the other conversational roles. A task's run is
one turn, from its agent's launch until its process exits; a conversation has one per message.

`AgentDesk.enter_container` (in `orbit.agent.application.desk`) wraps each launch, and
`enter_turn_container` (in `orbit.agent.application.turn_containers`) does the work, in order:

1. **The image.** `choose_run_start` (in `orbit.agent.domain.run_images`) picks what the turn's
   role starts from with its launch's workspace level and the habitat's record as it stands: for
   a role at the `shell` level, the slice its habitat was last proven on; for the habitat
   builder always, for every role at the `none`, `read` or `write` level, and for the planner
   before a habitat is proven, the bootstrap slice, which `BootstrapSlices` builds the first
   time it's asked for (see [The bootstrap image](bootstrap.md)). Any other role before a proven
   habitat is refused, whatever its level, and the turn fails with `habitat_not_ready`'s
   wording, "This repository has no proven habitat yet; build one first.", starting nothing.
2. **Mounts and state.** The turn's place, made from its role's workspace as
   [A run's mounts](mounts.md) says, gives its checkout's bind, the mirror read-only beside it,
   and, for the planner, the uploads read-only at `/work/.orbit-uploads`. A reviewer of commits
   works in a read-only checkout of the mirror at the last commit it reviews, unless its role's
   `workspace` is `copy`, when it gets a writable copy at that commit, dropped after the run (see
   [Booked reviews](../reviews/booked-reviews.md#the-review-lane)). Then
   `IdentityStates.prepare` readies `orbit-agent`'s login for the role's runtime, and
   `choose_state_binds` binds it under the container's home, `/home/orbit-agent`
   (`AGENT_HOME`). For a conversational role, `IdentityStates.prepare_conversations` readies its
   folder for the workspace, role and runtime, and `choose_conversation_binds` binds it there
   too; for any other role, `IdentityStates.prepare_run_conversation` readies a private folder of
   the run's own, under its agent's id, bound at the same paths, which a second container of the
   run binds again and no other run binds. `choose_turn_binds` puts the place's
   binds, the login's and the conversations' together in that order. All are as
   [An identity's runtime state](identity.md) says, and what they keep from whom as
   [Keeping agent roles apart](separation.md) does.
3. **The gateway.** The desk asks the runtime for the workspace's gateway URL before every
   contained run, so a gateway that went away is started or reconnected, while a ready one,
   already holding the workspace's list, costs one Podman command, listing the gateway, and
   waits on no other workspace's turn (see [The gateway](gateway.md)); the turn's launch reaches orbit there, with its bearer token, in
   place of the host's URL.
4. **Home files.** The launcher of the role's runtime gives the files written fresh into the
   container's home (`AgentLauncher.build_home_files`): Claude Code's empty settings, or the
   agent's Kiro config, which holds not the gateway's URL but that of the forwarder to it the
   Kiro turn starts on the container's loopback, `http://127.0.0.1:47801/mcp` (see
   [Running Kiro over ACP](../runtimes/kiro-acp-runner.md#the-forwarder)), and Kiro's
   `settings/cli.json` turning off its telemetry and updates.
5. **The memory gate.** The turn's memory size is its role's workspace level's, the task's
   `workspace_level` (`choose_turn_memory`, in `orbit.agent.domain.memory`, from the
   `MemorySizes` its `RunSite` carries): `[habitats] reader_memory_mb` at `none` or `read`,
   `agent_memory_mb` at `write` and `memory_mb` at `shell` (see
   [Habitat settings](settings.md)). With a limit, the turn first holds that size at the
   control plane's gate on containers' limits, `ContainerMemory` (in
   `orbit.agent.application.container_memory`), through the `hold_memory` its `TurnSite` is
   given, at the rank its role gets (`choose_turn_rank`: a scenario writer's or an arbiter's turn
   behind coders, every other ahead), as an agent, lending its memory to its own checks: on
   the shared line (`shared`) every turn lends, and once `[habitats] pod_commands` lists a
   workspace (the `pod_room` line) only a `shell`-level turn does (`choose_turn_lending`, through
   `choose_lending`; see
   [Room kept for a Forge pod](../tasks/taking-turns.md#room-kept-for-a-forge-pod)): it waits there, in rank and then first come, first served across the
   workspaces served, while what
   the runner can give less the limits of the containers started and not yet removed is less
   than its own, its session showing the wait as a memory wait, and holds the limit until its
   container is removed (see
   [Taking turns](../tasks/taking-turns.md#containers-memory-limits)).
6. **The container.** `HabitatRuntime.start` starts it from `build_turn_spec`'s spec (in
   `orbit.agent.domain.turn_specs`): the image, `identity = "mapped"`, the binds, `HOME` set to
   the container's home, the variables sending its traffic through the gateway's proxy and
   keeping its runtime quiet (`build_turn_env`; see
   [Network modes](network.md#through-the-proxy)), the workspace's run network alone, the memory limit its level's size sets, the one it holds at
   the gate,
   the home files, and the labels `orbit.workspace`, `orbit.task`, `orbit.role` and
   `orbit.turn` (a task's turn is its agent's id; a conversation's, the turn's own), beside
   `orbit.started-by`, its orbit's id (see
   [A previous orbit's containers](#a-previous-orbits-containers)).
7. **The launch.** The runtime runs with `place = ContainerPlace(container_id, workdir)`, through
   the `ContainerSpawner`, so its output is read as a local process's would be. Its working directory is the
   place's workdir: the checkout's path, bound at the same path, or `/work` without one; Claude
   Code's `--add-dir` and Kiro's session `cwd` name it. The place's `folders` are the uploads and
   the contract bound outside it, each an `--add-dir` of its own.
8. **Check reuse.** A task's run hands its container's id to check reuse, whose per-turn process
   scan lists every process in it (see
   [Reused steps](../verification/steps.md#reused-steps)).
9. **The memory it used.** When the turn ends, however it ends, and before its container is
   removed, the memory it used is read and recorded (see
   [The memory a turn used](#the-memory-a-turn-used)).
10. **Removal.** When the turn ends, however it ends (finished, failed, cancelled, or as orbit
   shuts down), the container is removed with everything it started, so nothing outlives it; a
   removal that fails is recorded on the span and the turn's outcome stands, and the limit it
   held is given back, letting the next in line at the gate try. A turn cancelled while its
   container starts waits for the start and removes what started; one cancelled while it waits
   at the gate leaves the line holding nothing. Once a task's run has ended and its container is
   gone, its run's conversation folder is deleted too, a deletion that fails recorded on the span
   and the run's outcome standing (see
   [Conversation folders](identity.md#conversation-folders)).

## A previous orbit's containers

Every container orbit starts for a run carries the label `orbit.started-by`, its value the id
of the orbit that started it (`label_run`, in `orbit.agent.domain.containers`): a turn's, a
verification or check step's and a habitat proof step's. The runner's gateway doesn't.

An orbit's id is its kind, `serve` for `orbit serve` and `chat` for the backend
`orbit overview` (and orbit-tui's `chat`) runs in-process, and the first 16 hex digits of a
SHA-256, such as `serve-3f2a9c0b1d4e5f60` (`name_orbit`): of its state directory for a serve,
and of its state directory and the path of the workspace lock it holds for a chat
(`name_chat`, in `orbit.cli.backend`), as only one live chat can hold a workspace's lock. A
chat that opens the workspace read-only, another orbit holding the lock, adds a random token
of its own to the digest, so no two such chats share an id, and no chat that holds the lock,
now or later, has it. Each but a read-only chat's is the same each time it starts, and each
is different for a chat of another workspace, a chat beside a serve, or an `orbit serve` with
another `--state-dir`, though they share the machine's one runner. Entry names it and hands
it to the workspace's host, as `HostParts.orbit_id`, and to the control plane; the host puts it
on its one `RunSite`, which its turns', steps' and proofs' containers all start at.

When `orbit serve` starts, its control plane, before it opens any
workspace's session or starts its work, has the runner remove every container labelled with
its own id (`HabitatRuntime.prune`, through `HabitatParts.prune_containers`, which
`ControlPlane.start` runs on a span of its own, marking the span failed rather than stopping
start-up when the runtime fails), so the turns and steps its previous run left running,
as when it crashed, end with it. A chat does the same as it starts, once it holds its
workspace's lock, removing those a chat killed in that workspace left; a chat that opens the
workspace read-only, another orbit holding the lock, removes none, and a chat that takes the
lock while it runs, or after it was killed, never removes its runs. A read-only chat that
takes the lock over keeps its id, so the runs it starts carry its token still and no later
chat removes them; those it leaves, killed, run on until the runner restarts. Another chat's
or a serve's containers carry other ids and run on. The gateway is kept, and runs reach the new orbit
through it.
A prune the runner fails or doesn't answer is recorded on an `orbit.habitat.prune` span and
start-up goes on; runs then fail as the runner does.

Then, still before it opens any session, the control plane deletes its own orbit's run
conversation folders, `<state>/homes/orbit-agent/runs/<orbit-id>/`, through each distinct
workspace host's `IdentityStates` once (`remove_run_conversations(identity, orbit_id)`), so those
a run killed with its previous process left are gone before agent ids, which start again at
`agent-1`, name a folder again; a deletion that fails marks its `orbit.habitat.run_conversations`
span failed and start-up goes on. Every other orbit's folders, under their own ids, are kept, so
a chat starting beside a serve leaves the serve's live runs their conversations. As with the
prune, an orbit that doesn't prune, such as a chat that opens its workspace read-only, deletes
none, and a plane left with the default id, `orbit` (`UNNAMED_ORBIT`), as tests build, deletes
`runs/orbit/`, just as its prune removes the containers labelled `orbit`.

A read-only chat's id is new each time it starts, so no later start has the id of one that was
killed (SIGKILL, a crash, a reboot) mid-run, and its runs' folders would stay for good. Every
orbit's process holds its runs' folders while any of its runs lives, by an exclusive `flock` on
`<state>/homes/orbit-agent/run-holds/<orbit-id>`, taken before the first run's folder is made and
let go when the last run's folder is deleted, or when the process ends, however it ends. So, in
the same span, after deleting its own runs, an orbit that prunes, `orbit serve` or a chat
holding its lock, also deletes every chat's `runs/<orbit-id>/` and hold file that no live process
holds (`remove_dead_run_conversations(identity)`), whichever workspace or chat it was, holding
each hold while it deletes it; `choose_dead_orbits` decides from what was read. A live read-only
chat's runs are held, so they're kept; a serve's are only ever deleted by its own next start,
its id being the same each time, and a chat's, once none of its runs live, by any pruning
start. A read-only chat itself, pruning nothing, deletes none.

## A turn killed for memory

A turn killed for memory says so in its outcome, naming its size and the setting that gave it
(`reader_memory_mb`, `agent_memory_mb` or `memory_mb` under `[habitats]` in Orbit's
`config.toml`). The runner tells a kill for memory from any other exit by the process exiting
with SIGKILL's status, 137, while the container's cgroup `memory.events` `oom_kill` count rose,
so a process of the turn's that failed after another one in its container was killed for memory
still crashes with its own stderr; the launchers' spawns ask the runner to watch the turn's
memory (`memory_watch` `"watched"`), and the runner says so in its `exited` frame's
`ending` (see [The runner](runner.md#a-kill-for-memory)); the runner's process then has the
ending `"killed_for_memory"`, and Claude Code's and Kiro's launchers, in `run_agent` and
`converse` alike, raise `KilledForMemory` in place of `Crashed` when it exits without finishing
its turn. A resumed Claude Code turn killed for memory is no failure to resume.

A task's run (`AgentRun`) starts a turn killed for memory again once, at the same size, in the
same run: the same agent, token, task, conversation, files and checks so far, its role's timeout
still counting, but for its wait in the memory line again, which, like the first turn's, isn't
counted (see [Roles](../configuration/roles.md)). First it stops what the agent was waiting for, so nothing still changes its
files: each `run_check` in flight is stopped, its held call answered `You ran out of memory and
were restarted before the check finished; …` (`CHECK_RESTARTED`), and a claim being verified is
stopped and taken back (`AgentTask.drop_claim`), the task working again so the resumed agent can
claim again, its held call answered with `CLAIM_RESTARTED`; a claim the dead agent made that
wasn't yet being verified is taken back the same way. A claim whose verification has already
failed, the fix asked of it and its attempt counted, isn't taken back: its held call gets the fix
reply, the board still counts the attempt, and the tree the fix was asked of is left untaken, so
the agent's exit is checked again in full. Then the session gets the notice `agent-1
ran out of memory and was restarted, its conversation and files kept.`, a fresh container of the
same run is entered, finding the run's conversation folder, and the launcher's `resume_agent`
carries the conversation on from the session its `run_agent` reported, with the prompt
`RESUME_AFTER_KILL` (in `orbit.agent.domain.agents`): `You ran out of memory and were restarted.
Your conversation and files are kept. The step you were on may have been done in part, so check
it before you go on.` Claude Code resumes with `--resume <session id>`, Kiro with
`session/load`; both forget the agent's session when the desk closes it. The run still has one
`AgentStarted` and one `AgentExited`. `choose_after_memory_kill` (in
`orbit.agent.domain.agent_task`) decides whether to resume or fail from the task's phase and how
many times the run was killed, which the run derives from its turn counter, the one count of its
restarts that also tells stale claims and checks from current ones. Only an unfinished task's
turn is resumed: a turn killed for memory while it lingers after its task finished, its claim
passed, given up, fallen back, or settled waiting on a habitat or an appeal, isn't restarted, so
no agent edits the checkout after it was checked; the kill ends its stream as any other kill does,
and the task keeps the ending it had.

A second kill for memory, and a resume that fails (`ResumeFailed`: no session to resume, or the
runtime refusing it), end the run failed; a fresh conversation never takes the conversation's
place, as it would lose its context without saying so. A run cancelled while it restarts ends
cancelled, as any cancel does, leaving no container, held call or conversation folder behind.

A failed run, like a conversational role's turn (`PlannerChat`) killed for memory, which isn't
restarted, publishes an `ErrorOccurred` with the code `agent_failed`, worded by
`word_memory_kill` (in `orbit.agent.domain.memory`) from the turn's workspace level and its
`RunSite`'s `MemorySizes`, through the desk's `word_memory_kill`: `The agent ran out of its 1024
MB of memory and was stopped. Raise agent_memory_mb under [habitats] in Orbit's config.toml to
give it more.` A failed resume adds why, through `word_resume_failure`: `… to give it more.
Orbit couldn't resume it after it ran out of memory: No conversation found with session ID: …`.
A turn with no limit says `The machine ran out of memory, and the agent was stopped.`, naming no
setting. The run's outcome carries the message as it does a crash's, and the run ends as a
failure; every other crash still reads as before, with no restart.

## The memory a turn used

While a turn runs, the runner samples its container's own cgroup every 10 seconds: the
anonymous memory its processes hold (`anon` in `memory.stat`), the swap in use
(`memory.swap.current`) and how often it hit its limit (`max` in `memory.events`), keeping the
highest of each (see [The runner](runner.md#a-turns-memory-use)). `watch_turn_memory` (in
`orbit.agent.application.turn_memory`), entered inside the container's block, reads the clock its
`TurnSite`'s `TurnMemoryLog` is given as the turn starts, and when the turn ends, finished,
failed, killed or cancelled, asks the runtime for the peaks (`HabitatRuntime.read_memory_use`)
before the container is removed. It records a `TurnMemory` (in
`orbit.agent.domain.turn_memory`): the workspace, the role, when the turn started and how long
it lasted, the size its container held (none for no limit), the peaks, and `killed` when the turn
ended in `KilledForMemory`, else `not_killed`. The values go on the span current as the turn
ends, as `orbit.role` and the `orbit.turn_memory.*` attributes (see
[Spans](../telemetry/spans.md)), and into the store's `turn_memory` table through
`TurnMemoryStore.record_turn_memory` (see [The SQLite store](../storage/sqlite-store.md)). No
prompt, command or output is recorded. A read that fails adds an
`orbit.habitat.turn_memory_unread` event to the span and records nothing; a record that fails
adds `orbit.habitat.turn_memory_unrecorded`; neither changes the turn's outcome. Each turn costs
one runner request and one store insert, and a running turn a sample every 10 seconds.

`orbit habitat memory` reads the turns back (see
[The habitat commands](commands.md#orbit-habitat-memory)): `summarize_turn_memory`, in
`orbit.agent.domain.turn_memory`, makes one `RoleMemory` of each role's turns, sorted by role:
how many, the median and the highest of their highest `anon`, the median of an even count the
mean of its two middle values, the size its latest turn held, and how many were killed for
memory; `show_memory_use` puts them in a `MemoryUse` in whole megabytes.

## A command in a Forge pod

A local Forge pod is a fresh container for each command, sharing the agent's own files; `/tmp` is
kept for the whole run. Processes a command leaves running end with the command. In a workspace
`[habitats] pod_commands` lists, an agent at the `shell` level runs commands only this way, with
the `run_command` tool (see
[What a role's agents may use](../runtimes/role-tools.md#running-commands-in-a-forge-pod)); its
own turn is launched at `write`, starts from the bootstrap slice and holds `agent_memory_mb` as
an `agent` lending nothing, scenario-writers and arbiters included.

`PodCommands` (in `orbit.agent.application.pod_commands`) is made per run, from the run's place,
the check image the run chose and the workspace's `StepImages`: `AgentDesk.enter_commands` makes
one for each run whose agent's commands run in a pod, from the image `AgentRun` chose at its start
(for a run in the coder's tree, the one proven for the work's own recipe, see
[Recipe images](records.md#recipe-images)), holding it while the run lasts, and closes it once the run's checks and commands have stopped. A conversational role's turn at `shell` in a listed workspace has one of its own: `PlannerChat` enters it around the turn's container, from the check image chosen then, and closes it, its commands in flight stopped, however the turn ends, so `/tmp` is kept for a turn rather than the conversation. A habitat proven for the run's held `needs_habitat` call has the run choose its image again from its files, which its next commands run from (`PodCommands.use_image`, see [Habitat needs](needs.md#asking-without-ending-the-run)), the run holding that image too till it ends. Its
`run(command, timeout, on_start)` runs
the command line with `sh -c` in a fresh container, through the same code as a check step
(`StepImages.make_runner` and the run's step runner), as a `VerificationStep` whose `command` is
exactly `("sh", "-c", <the line>)` (`build_command_step`), in a `ContainerPlace` whose
`output_file` is `/tmp/orbit-output-<n>.txt`. The step runner (`build_step_runner`) starts a step
whose place names an output file under `build_redirected_command`, a `sh -c` that runs the step's
command with its output and errors redirected to that file, so the container itself writes them
into the `n`th command's file in `/tmp` and none of it passes through orbit, with the role's own checkout, writable, or read-only for a role whose
checkout is (`choose_command_mode`, in `orbit.agent.domain.command_endings`). The container gets
what a check's container gets, as [A run's mounts](mounts.md#a-commands-forge-pod) says, and
never a login, the agent's token or home folder, the test Podman or a hidden test Orbit keeps
(see [Keeping agent roles apart](separation.md)).

- **`/tmp`.** One folder made with `Checkouts.make_tmp_workroom`, `command-tmp-<run id>` among
  the checkouts, mode 1777, is made on the run's first command and bound at `/tmp` for every
  command of the run, with `XDG_CACHE_HOME=/tmp/.cache` set. `PodCommands.close()`, or the end of
  `enter_pod_commands`' block however it ends, drops it; a drop that fails is published as other
  leftovers are, and a command after the close is unstarted.
- **Memory.** A command holds `memory_mb` as a Forge pod (kind `pod`, lending nothing, ranked
  `choose_work_rank("command")`, asked for by the run's task, through `hold_command_memory`)
  from just before its container starts until it's removed, taking no check slot; `local_pods`
  counts it.
- **The end.** The container is removed when the command's shell exits, however it ends, so
  nothing it started outlives it. The timeout counts from the container's start, not while it
  waits for memory; at the timeout the container is stopped and removed.
- **What it gives back.** A `CommandRun`: its ending, `CommandExited(status, output)`,
  `CommandKilledForMemory(output)`, `CommandTimedOut(output)` or `CommandUnstarted(reason)`; the
  time it waited for memory, took to start and ran (`CommandTimes`); and its `OutputFile`, the
  path of the file in `/tmp`, `orbit-output-<n>.txt` for its `n`th command, holding its whole
  output, uncut, and the file's size. Once the container is removed, orbit reads back only the
  file's two ends, at most 15,000 bytes each (`Checkouts.read_file_ends`, `OUTPUT_END_BYTES`),
  refusing a symlink or anything but a regular file, and the ending's output is those ends
  joined with a line saying how much was cut, or the whole file when it's at most 30,000 bytes
  (`MAX_COMMAND_OUTPUT_BYTES`, `fill_command_output`), so what orbit holds of a command's output
  is bounded however much it prints. A timed-out or memory-killed command's file keeps what it
  printed before it was stopped, and a silent command's is empty. When the file is gone or
  can't be read, the command has no `OutputFile` and its output is whatever its step printed,
  cut the same way.
- **Its call.** `AgentRun` runs each `run_command` under the run's step lock and its checks in
  flight, so commands and checks take turns, and a cancel, an out-of-memory restart and the
  run's end answer a held call as they answer a check. A conversational role's `PlannerChat`
  runs its commands one at a time, and the turn's end answers a held one. Both answer through
  `answer_command`, in `orbit.agent.application.command_answers`. The call answers within
  `RUN_COMMAND_ANSWER_LIMIT`, 28 minutes from the call, waiting for the lock and for memory
  included, stopping the command and saying whether it had started (`on_start` notes it); the
  reply's words are `orbit.agent.domain.command_places`'. Each command it runs is an
  `orbit.pod_command` span under the call's, with its times, ending, exit status and output
  size, never the command or its output (see
  [Agent spans](../telemetry/agent-spans.md#orbitpod_command)).
- **What the session shows.** The call shows in the conversation as a shell command does: the
  web app draws the runtime's `run_command` call as it draws a `Bash` call, `run_command make
  test ✗ exit 1` for a command exiting 1, and the request to orbit on its request line,
  `agent-3 asked orbit run_command make test ✗ exit 1`, the command line's first line in place
  of the reply's, with the exit status the reply opens with as the result (see
  [Conversation](../web/conversation.md#tool-calls-and-requests-to-orbit) and
  [Detail pane](../web/detail-pane.md)). While it waits for memory, its wait is the session's as
  a check's is, on the same path, member and asker, with the `Activity`'s `work` set to
  `command` (`COMMAND_WORK`, which `COMMAND_HOLDING` carries into the `MemoryWait`), so the
  task's row reads `command waiting for memory: 0 GB free, needs 4.3 GB`; the wait is gone once
  its container starts.

## The environment

A contained runtime's environment is allow-listed by `build_agent_env` (in
`orbit.agent.domain.inherited_env`): the variables its launch sets, the token among them, and
`HOME`, the container's home; nothing of orbit's own environment. `PATH` is the image's, with the
agent slice's tools on it. Claude Code gets its token, `ENABLE_TOOL_SEARCH`,
`CLAUDE_CODE_DISABLE_AUTO_MEMORY`, `CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD`,
`MCP_TOOL_TIMEOUT` and its telemetry variables; Kiro, whose token is in its config, gets none but
`HOME`.

## In the agents pane

While a turn runs in a container, the agent's row in the web app's agents pane (see
[The agents pane](../web/agents-pane.md))
names it by the first twelve characters of its id and of its image's digest:
`coder · task 4 · working · container 0123456789ab from sha256:5a1ce0123456`. The turn's
`TurnStarted` carries it as `container`, and a `Snapshot`'s `RunningAgent` too, while the turn
runs; its `TurnFinished` clears it (see
[Turns and agent runs](../protocol/turns-and-agent-runs.md)).

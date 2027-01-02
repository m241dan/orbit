---
type: concept
title: Running Kiro over ACP
description: How KiroAcpRunner runs a Kiro agent's turn as a new or loaded session of kiro-cli acp on the V3 engine, behind a forwarder to orbit's tools on its container's loopback, waiting for orbit's MCP server before prompting, and how the turn ends, is cancelled, fails or crashes.
covers:
  - src/orbit/agent/external/kiro_acp_runner.py
  - src/orbit/agent/external/kiro_forwarding.py
  - src/orbit/agent/domain/kiro_forwarder.py
---

# Running Kiro over ACP

`orbit.agent.external.kiro_acp_runner.KiroAcpRunner` runs Kiro's agents over the Agent Client
Protocol (see the [ACP runtime](../plans/00057-feature-acp-runtime.md)), through the
[ACP client](acp-client.md), translating what Kiro says with
[Kiro's ACP updates](kiro-acp-updates.md). It is the launcher `runtime = "kiro"` builds, with
`KiroAcpRunner.build(wiring)`, which sweeps configs an older orbit left as of the time the
`RunnerWiring`'s clock tells before any agent starts, and ignores its collector, Kiro's agents
sending no telemetry of their own (see [Running agents on Kiro](kiro.md)). It takes the wiring's
telemetry port (required, with no default), on which a turn records a message Kiro sends that
it can't read, as the `orbit.kiro.unexpected_output` log record, before the turn fails with the
message's shape (see [Kiro's ACP updates](kiro-acp-updates.md)).

## A turn

`run_agent(launch)`, and `converse` for a conversation's first turn, each run one turn as a new
Kiro session, which both remember for the agent once its prompt has been sent; `resume_agent` carries a run's session on with
`session/load`, as a later turn of a conversation does, raising `ResumeFailed` when the agent
has none:

1. Yield `TurnStarted`. The agent's V3 config isn't written by the turn: it's a home file of the
   turn's container, from `build_home_files`, which `build_kiro_acp_agent_config` builds (see
   [Kiro's agent configs](kiro-agent-configs.md)), so the turn has nothing to remove when it ends.
2. Start the forwarder to orbit's tools in the turn's container and wait until it accepts a
   connection (see [The forwarder](#the-forwarder)); `kiro-cli` starts only once it does.
3. Start `kiro-cli acp --agent-engine v3` in the launch's directory, without orbit's OTLP headers,
   and send `initialize` with protocol version 1, advertising neither file nor terminal access.
4. Send `session/new` in the launch's directory, with no MCP servers but the config's, naming the
   config in `_meta.kiro.modeId` and the agent's effort, when it has one, in
   `_meta.kiro.effortLevel`.
5. Wait up to 30 s (`MCP_WAIT`) for Kiro to report orbit's MCP server `connected`. If it reports
   it `failed`, the wait runs out, or Kiro's output ends first, no prompt is sent and the turn
   raises `Kiro couldn't connect to orbit's MCP server at <url>`, naming the forwarder's address
   the config gives, spending no credits. The runner only passes the translation's `mcp_error`
   and the agent's token to `orbit.agent.domain.agent_errors`' `word_mcp_unreachable` (see
   [Kiro's limits and errors](kiro-errors.md#when-orbits-tools-cant-be-reached)), which words
   the error: when Kiro gave a reason, it ends `: <reason>`, as in
   `…at http://127.0.0.1:<port>/mcp: fetch failed`. A wait that runs out while Kiro still
   reports `connecting` has no reason.
6. If the agent has an effort and the session's model takes none, give the notice of
   [Kiro's models and effort](kiro-models.md), once per role in each session, naming the
   session's model (`auto` when Kiro names none).
7. Send `session/prompt` with the launch's prompt, giving the events of Kiro's notifications as
   they arrive, each as the agent's. The result ends the turn by Kiro's stop reason, with its
   credits and duration (the prompt's own time when Kiro reports none); an ACP error ends it in
   error with Kiro's message and types. A turn that ends before the result, by a crash, a message
   that can't be read, a failed MCP wait or a cancel, finishes first with a `TurnFinished`
   (`error`, or `cancelled` for a cancel) carrying the credits and duration Kiro reported so far,
   then raises; with none reported, or once the turn has finished, nothing more is given. As for
   Claude's uncounted turns, `finish_uncounted` in `orbit.agent.external.cli_turns` tells the
   launch's `note_incomplete_usage` of the turn first, so its span is marked
   `orbit.turn.usage_incomplete` (see [Agent spans](../telemetry/agent-spans.md#orbitagentturn)).

Every notification throughout the turn goes to the translation, those that arrived before a
request's response first. Once the turn's end is given, the process is stopped with SIGTERM rather
than left to exit, as Kiro takes seconds to once its stdin closes.

## The forwarder

Kiro takes orbit's tools at `http://127.0.0.1:47801/mcp` in its turn's container (see
[How agents reach orbit](reaching-orbit.md)), so each turn first starts, through the same spawner
as `kiro-cli`, `orbit.agent.external.kiro_forwarding.start_forwarder`: busybox's `tcpsvd`, from
the tools image's `/opt/orbit-tools/bin/busybox`, listening on `127.0.0.1` at `KIRO_MCP_PORT` in
the foreground, for up to 64 connections at once, and running busybox's `nc` to the gateway at the
launch's URL for each (`build_forwarder_command` in `orbit.agent.domain.kiro_forwarder`). Neither
sets an idle timeout, so a call streams and is held as long as the gateway holds it.

The forwarder is started through busybox's `sh` (`build_reporting_command`), which first prints
its own process's record on its stdout, as the runner's process listing prints one: its pid, its
`/proc/<pid>/stat` line and an empty command line (`REPORT_OWN_PROCESS`), then `exec`s `tcpsvd`
with its stdout thrown away, so the record names the forwarder's process, pid and start time, as
the container sees it. Once a probe is accepted, the runner waits up to 1 s (`REPORT_WAIT`) for
the report, parses it as untrusted input (`read_own_process`: exactly one process's record, or
nothing), and tells the launch's `note_own_process` of it before starting `kiro-cli`, so neither
the forwarder nor the `nc` it forks per connection counts as a process the agent left running
(see [Reused steps](../verification/steps.md#reused-steps)). A report that doesn't come in time
or can't be read notes nothing, and the turn goes on.

It probes the port with `busybox nc -z` in the container, up to 50 times 100 ms apart
(`PROBE_ATTEMPTS`, `PROBE_INTERVAL` in `orbit.agent.domain.kiro_forwarder`, through the sleep
port, through `orbit.execution`'s `wait_until_ready`), and the turn raises `ForwarderFailed`, starting no `kiro-cli`, when busybox can't start
(`Is busybox in the habitat's tools image ([habitats] tools_image)?`, `MISSING_BUSYBOX`), when the
forwarder exits first (with its stderr, `word_forwarder_exit`), or when no probe is accepted in
time (`word_forwarder_silence`: "accepted no connection within 5 seconds"). The adapter only
spawns and probes; the domain words each failure. The forwarder is
held by the turn's exit stack, so it's stopped, after `kiro-cli`, on every path that ends the turn:
completed, cancelled, failed or killed for memory. A turn resumed in a new container, as after a
memory kill, starts its own.

## Cancelling a turn

When the turn's task is cancelled while its `session/prompt` is in flight, the runner sends
`session/cancel` with the session's id and gives Kiro up to 5 s (`CANCEL_GRACE`) to end the
prompt, shielded so the wait runs to its end however often the task is cancelled meanwhile.
Meanwhile it keeps feeding the notifications Kiro sends to the translation, dropping their events
and passing over any it can't read, until the grace ends or the prompt settles, so the
`turn_completion` summary Kiro answers a cancel with is counted. Then the process is stopped (SIGTERM, then SIGKILL after the process group's grace) and the `CancelledError` re-raised; only the turn's `TurnFinished(reason="cancelled")` with the
credits Kiro reported so far, if it reported any, follows the cancellation. Kiro may thereby
keep the cancelled turn's tail in its session.

Cancelled before the prompt is sent, during `initialize`, opening the session or the MCP wait, the
turn has nothing to cancel in Kiro: the process is stopped at once and the cancellation re-raised.
A conversation still remembers its session after a turn cancelled once its prompt was sent, so its
next turn carries the same Kiro session on.

## Failures

- `kiro-cli` exiting before it answers a request is a crash, raising `Crashed` with its stderr, or
  its exit status when it printed none; one its container's memory killed raises `KilledForMemory`
  instead (see [How a turn runs in a container](../habitats/runs.md#a-turn-killed-for-memory)).
- A permission Kiro asks for, which the client refuses, is recorded on the current span as
  `orbit.agent.permission_rejected` with the tool's title, and the turn carries on.
- `failure(message)` tells Kiro's errors as [Kiro's limits and errors](kiro-errors.md) says, and
  `sweep(now)` removes the configs an older orbit left in `~/.kiro/agents` over a day.

## Carrying a conversation on

`converse` remembers the session's id under the agent once the turn has sent its prompt, on every
path after that, completed, failed, cancelled or crashed. A new session whose turn ends before its
prompt, as when orbit's MCP server can't be reached or the turn is cancelled first, is forgotten,
so the agent's next turn, such as the planner's next message, opens a new session with
`session/new` rather than loading one that never got a prompt; a loaded session stays remembered
however its turn ends, as it had worked before. A later `converse` for that agent carries
the session on in a new process, with a new config and its new token: steps 1 to 3 and 5 to 7 run as
above, but in place of `session/new` it

1. sends `session/load` with the session's id, the launch's directory and no MCP servers, and no
   mode, as Kiro ignores one on load. Kiro replays the conversation's history, which gives no
   events. If it replays none, as when it makes an empty session for an id it has no saved
   conversation for, the turn raises `ResumeFailed` (`Kiro has no saved conversation <id>`)
   before any prompt;
2. sends `session/set_mode` naming the turn's config, which moves Kiro to the config's prompt,
   model and MCP token.

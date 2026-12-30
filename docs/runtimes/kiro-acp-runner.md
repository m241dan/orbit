---
type: concept
title: Running Kiro over ACP
description: How KiroAcpRunner runs a Kiro agent's turn as a new or loaded session of kiro-cli acp on the V3 engine, waiting for orbit's MCP server before prompting, and how the turn ends, is cancelled, fails or crashes.
covers:
  - src/orbit/agent/external/kiro_acp_runner.py
---

# Running Kiro over ACP

`orbit.agent.external.kiro_acp_runner.KiroAcpRunner` runs Kiro's agents over the Agent Client
Protocol (see the [ACP runtime](../plans/00057-feature-acp-runtime.md)), through the
[ACP client](acp-client.md), translating what Kiro says with
[Kiro's ACP updates](kiro-acp-updates.md). It is the launcher `runtime = "kiro"` builds, with
`KiroAcpRunner.build(wiring)`, which sweeps configs an older orbit left as of the time the
`RunnerWiring`'s clock tells before any agent starts, and ignores its collector, Kiro's agents
sending no telemetry of their own (see [Running agents on Kiro](kiro.md)).

## A turn

`run_agent(launch)`, and `converse` for a conversation's first turn, each run one turn as a new
Kiro session, which both remember for the agent; `resume_agent` carries a run's session on with
`session/load`, as a later turn of a conversation does, raising `ResumeFailed` when the agent
has none:

1. Yield `TurnStarted`. The agent's V3 config isn't written by the turn: it's a home file of the
   turn's container, from `build_home_files`, which `build_kiro_acp_agent_config` builds (see
   [Kiro's agent configs](kiro-agent-configs.md)), so the turn has nothing to remove when it ends.
2. Start `kiro-cli acp --agent-engine v3` in the launch's directory, without orbit's OTLP headers,
   and send `initialize` with protocol version 1, advertising neither file nor terminal access.
3. Send `session/new` in the launch's directory, with no MCP servers but the config's, naming the
   config in `_meta.kiro.modeId` and the agent's effort, when it has one, in
   `_meta.kiro.effortLevel`.
4. Wait up to 30 s (`MCP_WAIT`) for Kiro to report orbit's MCP server `connected`. If it reports
   it `failed`, the wait runs out, or Kiro's output ends first, no prompt is sent and the turn
   raises `Kiro couldn't connect to orbit's MCP server at <url>`, spending no credits.
5. If the agent has an effort and the session's model takes none, give the notice of
   [Kiro's models and effort](kiro-models.md), once per role in each session, naming the
   session's model (`auto` when Kiro names none).
6. Send `session/prompt` with the launch's prompt, giving the events of Kiro's notifications as
   they arrive, each as the agent's. The result ends the turn by Kiro's stop reason, with its
   credits and duration (the prompt's own time when Kiro reports none); an ACP error ends it in
   error with Kiro's message and types.

Every notification throughout the turn goes to the translation, those that arrived before a
request's response first. Once the turn's end is given, the process is stopped with SIGTERM rather
than left to exit, as Kiro takes seconds to once its stdin closes.

## Cancelling a turn

When the turn's task is cancelled while its `session/prompt` is in flight, the runner sends
`session/cancel` with the session's id and gives Kiro up to 5 s (`CANCEL_GRACE`) to end the
prompt, shielded so the wait runs to its end however often the task is cancelled meanwhile. Then
the process is stopped (SIGTERM, then SIGKILL after the process group's grace) and the `CancelledError` re-raised; no events follow the cancellation. Kiro may thereby
keep the cancelled turn's tail in its session.

Cancelled before the prompt is sent, during `initialize`, opening the session or the MCP wait, the
turn has nothing to cancel in Kiro: the process is stopped at once and the cancellation re-raised.
A conversation still remembers its session after a cancelled turn, so its next turn carries the
same Kiro session on.

## Failures

- `kiro-cli` exiting before it answers a request is a crash, raising `Crashed` with its stderr, or
  its exit status when it printed none; one its container's memory killed raises `KilledForMemory`
  instead (see [How a turn runs in a container](../habitats/runs.md#a-turn-killed-for-memory)).
- A permission Kiro asks for, which the client refuses, is recorded on the current span as
  `orbit.agent.permission_rejected` with the tool's title, and the turn carries on.
- `failure(message)` tells Kiro's errors as [Kiro's limits and errors](kiro-errors.md) says, and
  `sweep(now)` removes the configs an older orbit left in `~/.kiro/agents` over a day.

## Carrying a conversation on

`converse` remembers the session's id under the agent. A later `converse` for that agent carries
the session on in a new process, with a new config and its new token: steps 1, 2 and 4 to 6 run as
above, but in place of `session/new` it

1. sends `session/load` with the session's id, the launch's directory and no MCP servers, and no
   mode, as Kiro ignores one on load. Kiro replays the conversation's history, which gives no
   events. If it replays none, as when it makes an empty session for an id it has no saved
   conversation for, the turn raises `ResumeFailed` (`Kiro has no saved conversation <id>`)
   before any prompt;
2. sends `session/set_mode` naming the turn's config, which moves Kiro to the config's prompt,
   model and MCP token.

---
type: concept
title: Running Kiro over ACP
description: How KiroAcpRunner runs a Kiro agent's turn as a new session of kiro-cli acp on the V3 engine, waiting for orbit's MCP server before prompting, and how the turn ends, fails or crashes.
covers:
  - src/orbit/agent/external/kiro_acp_runner.py
---

# Running Kiro over ACP

`orbit.agent.external.kiro_acp_runner.KiroAcpRunner` runs Kiro's agents over the Agent Client
Protocol (see the [ACP runtime](../plans/00057-feature-acp-runtime.md)), through the
[ACP client](acp-client.md), translating what Kiro says with
[Kiro's ACP updates](kiro-acp-updates.md). It isn't wired in yet: `runtime = "kiro"` still runs
`KiroCliRunner` (see [Running agents on Kiro](kiro.md)), which takes its capabilities, model ids,
rules and environment from this module.

## A turn

`run_agent(launch)`, and `converse` for a conversation's first turn, each run one turn as a new
Kiro session:

1. Yield `TurnStarted`, and write the agent's V3 config (see
   [Kiro's agent configs](kiro-agent-configs.md)), removed when the turn ends however it ends.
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

## Failures

- `kiro-cli` exiting before it answers a request is a crash, raising `Crashed` with its stderr, or
  its exit status when it printed none.
- A permission Kiro asks for, which the client refuses, is recorded on the current span as
  `orbit.agent.permission_rejected` with the tool's title, and the turn carries on.
- A config that can't be written raises `Couldn't write the agent's Kiro config: …`.
- `failure(message)` tells Kiro's errors as [Kiro's limits and errors](kiro-errors.md) says, and
  `sweep(now)` removes the configs crashed runs left over a day.

`converse` remembers the session's id under the agent. Carrying a conversation on, which resumes
the session, isn't built yet, so a `converse` for an agent with a conversation raises
`NotImplementedError`.

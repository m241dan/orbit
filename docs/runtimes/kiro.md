---
type: concept
title: Running agents on Kiro
description: Putting roles on Kiro, where kiro-cli comes from and how orbit runs each agent's turn over ACP, what it reads from Kiro's updates, and Kiro's credits.
covers:
  - src/orbit/agent/external/kiro_acp_runner.py
  - src/orbit/agent/domain/inherited_env.py
  - src/orbit/agent/external/kiro_acp_updates.py
  - src/orbit/cli/runtimes.py
  - src/orbit/agent/external/runtimes.py
---

# Running agents on Kiro

A role can run on [Kiro](https://kiro.dev) rather than Claude Code. Install the Kiro CLI, which
puts `kiro-cli` on your `PATH`, and log in once with `kiro-cli login`; agents use that login. Then
put roles on Kiro, in `.orbit/config.toml` or your `config.toml` (see
[Your machine's model, effort and runtime](../configuration/user-layer.md)), or every role
that doesn't name its own runtime for a run with `--runtime kiro`:

```toml
[roles.coder]
runtime = "kiro"
model = "sonnet"  # Kiro's claude-sonnet-4.5; left out, Kiro picks with auto
```

`kiro-cli` runs only in the habitat's container of a Kiro agent's turn, which gets it from the
tools image `[habitats] tools_image` names (see [Habitat settings](../habitats/settings.md));
orbit's own machine needs none, and orbit neither looks for it nor asks its version as a
workspace opens. Orbit's ACP engine needs `kiro-cli` 2.32.0 or later, so the tools image must
hold one that recent. A turn whose container has no `kiro-cli` fails as it starts.

## Starting an agent

Each turn of a Kiro agent runs `kiro-cli acp --agent-engine v3` in its workspace, and orbit talks
to it as an [Agent Client Protocol](https://agentclientprotocol.com) client. Kiro's agent engine
is pinned to V3, the one orbit was built and tested against, so a new default engine can't change
how agents run unnoticed. A task's agent, and a conversation's first turn, opens a new session
(`session/new`, naming the agent's config); a conversation's later turns, so conversational roles
such as the planner carry their conversations on, resume its session (`session/load`, then
`session/set_mode` to the turn's new config, with its own token). A conversation whose Kiro
session is gone, as Kiro replays none of its history, starts afresh.

Before the prompt is sent, orbit waits up to 30 s for Kiro to report orbit's MCP server connected.
If it doesn't, no prompt is sent, spending no credits: the agent crashes with `Kiro couldn't
connect to orbit's MCP server at <url>`, followed by `: <reason>` when Kiro gave one (such as
`fetch failed`), with no token in it, which never pauses the run. A new session whose prompt was
never sent isn't kept, so a conversation's next turn, such as the planner's next message, opens a
new session; a resumed session is kept. A permission Kiro asks for,
for a tool the agent wasn't given, is rejected and the turn carries on. Cancelling a turn sends
Kiro `session/cancel` and stops the process if the turn hasn't ended within 5 s. Once the turn
ends, however it ends, the process is stopped rather than left to exit on its own. `kiro-cli`
exiting before the turn ends is a crash, with what it printed on stderr. Kiro's agents don't get
orbit's OTLP headers, which may hold your collector's key.

Each turn's `kiro-cli` runs in a container of its own (see
[How a turn runs in a container](../habitats/runs.md)) through the `ContainerSpawner`, its config
written into the container's home as a home file (`KiroAcpRunner.build_home_files`), its
sessions opened in the container's working directory, reaching orbit through a forwarder to the
gateway on the container's loopback, `http://127.0.0.1:47801/mcp`, as Kiro takes no plain `http`
address but a loopback one (see [How agents reach orbit](reaching-orbit.md)), with none of orbit's environment but
`HOME`, the container's home (`build_kiro_env`), as its token is in its config.

What the agent is told, the MCP servers it reaches and the tools it may use come from the agent
config orbit writes for its run (see [Kiro's agent configs](kiro-agent-configs.md)). The steps of
a turn are in [Running Kiro over ACP](kiro-acp-runner.md).

## Kiro's stream

What the agent does comes from Kiro's ACP updates (see [Kiro's ACP updates](kiro-acp-updates.md)).
Kiro sends the agent's answers, and its thoughts, in chunks, which orbit joins into whole
messages, each given as one message once something else arrives; a tool call starting and
completing are its tool's start and finish, with Kiro's name for the tool and its output. The
credits a turn spent come from Kiro's `turn_completion` summaries. How a turn finished follows
Kiro's stop reason: `end_turn` is completed, `cancelled` cancelled, `max_tokens` and
`max_turn_requests` out of steps, and any other completed. A prompt Kiro answers with an error ends
the turn in error with Kiro's message (see [Kiro's limits and errors](kiro-errors.md)).

The launcher's `read_only_tools`, Kiro's built-in tools that can't write files or start processes,
are its read and search tools by both their 2.x and 3.x names: `read`, `fs_read`, `glob`, `grep`,
`read_file`, `list_directory`, `file_search` and `grep_search`. A call to one between an agent's
last `run_check` and its `complete_task` leaves those checks to be reused (see
[Reused steps](../verification/steps.md#reused-steps)).

## Credits

Kiro charges in credits, not tokens or dollars: a Kiro turn's cost is the credits it reports,
counted apart from dollars and never converted, so a task row shows `0.62 credits` and a total
holding both `$0.84 · 0.62 credits` (see [What tasks spend](../tasks/spending.md)). Spans carry
them as `orbit.cost.credits` and metrics as `orbit.credits` (see [Metrics](../telemetry/metrics.md)).
A turn that crashes, sends a message orbit can't read or is cancelled before it finishes still
counts the credits Kiro reported before then, as Claude's uncounted turns do, its span marked
`orbit.turn.usage_incomplete` (see [Running Kiro over ACP](kiro-acp-runner.md)).

## Attached files

Kiro reads attached text only (`Capabilities.attachments`), until its reading of PDFs and images
is probed: a PDF sent to a planner on Kiro is stored with its text beside it, `<name>.pdf.txt`,
and its turn names both, and an image is refused, `Kiro can't read images.` (see
[Uploads](../planning/uploads.md)).

Kiro's models and effort are in [Kiro's models and effort](kiro-models.md).
[docs/plans/00032-feature-kiro-runtime.md](../plans/00032-feature-kiro-runtime.md) records the
requirements, and the [ACP runtime plan](../plans/00057-feature-acp-runtime.md) the move to ACP.

---
type: concept
title: Running agents on Kiro
description: Putting roles on Kiro, how orbit finds and starts kiro-cli for each agent, how it reads Kiro's stream, and Kiro's credits.
covers:
  - src/orbit/agent/external/kiro_cli.py
  - src/orbit/agent/external/kiro_stream.py
  - src/orbit/cli/runtimes.py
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

Orbit looks for `kiro-cli` only when an enabled role runs on Kiro, and `orbit chat` stops with
status 2 when it's missing (`Roles coder use the runtime kiro, but kiro-cli isn't on PATH. Install
the Kiro CLI and log in, or set those roles' runtime to one you have.`).

## Starting an agent

Each Kiro agent runs `kiro-cli chat --output-format stream-json --agent orbit-<agent id>-<random
hex> --agent-engine v2 --require-mcp-startup` in its workspace, with `--model` and `--effort` when
it has them, `--resume-id <session id>` on a conversation's later turns, so conversational roles
such as the planner carry their conversations on, and the message telling it to fetch its task.
Kiro's agent engine is pinned to V2, the one orbit was built and tested against, so a new default
engine can't change how agents run unnoticed. `--require-mcp-startup` has Kiro exit before the run
starts, spending no credits, when it can't reach orbit's MCP server: the agent crashes with `Kiro
couldn't connect to orbit's MCP server at <url>`, which never pauses the run. A run `kiro-cli`
exits from without saying how it ended is a crash too, with what it printed on stderr. Kiro's
agents don't get orbit's OTLP headers, which may hold your collector's key.

What the agent is told, the MCP servers it reaches and the tools it may use come from the agent
config orbit writes for its run (see [Kiro's agent configs](kiro-agent-configs.md)).

## Kiro's stream

Kiro streams the agent's answers, and its thoughts, in chunks, which orbit joins into whole
messages, each given as one message once something else arrives; a tool call starting and
completing are its tool's start and finish, with Kiro's name for the tool and its output. The
stream's session id is what a conversation's later turns resume. How a run finished follows Kiro's
stop reason: `end_turn` is completed, `cancelled` cancelled, `max_tokens` and `max_turn_requests`
out of steps, and any other completed. A run Kiro reports an error for ends in error with Kiro's
message (see [Kiro's limits and errors](kiro-errors.md)).

## Credits

Kiro charges in credits, not tokens or dollars: a Kiro turn's cost is the credits it reports,
counted apart from dollars and never converted, so a task row shows `0.62 credits` and a total
holding both `$0.84 · 0.62 credits` (see [What tasks spend](../tasks/spending.md)). Spans carry
them as `orbit.cost.credits` and metrics as `orbit.credits` (see [Metrics](../telemetry/metrics.md)).

Kiro's models and effort are in [Kiro's models and effort](kiro-models.md).
[docs/plans/00032-feature-kiro-runtime.md](../plans/00032-feature-kiro-runtime.md) records the
requirements.

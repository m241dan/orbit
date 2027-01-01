---
type: concept
title: Running agents on Claude Code
description: How orbit starts the claude CLI for an agent, with only orbit's MCP server, its role's orbit tools, and the variables it sets and removes.
covers:
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/agent/domain/tools.py
  - src/orbit/agent/domain/inherited_env.py
  - src/orbit/agent/domain/claude_usage.py
---

# Running agents on Claude Code

Every role runs on Claude Code, the `claude` CLI, unless it names another runtime (see
[A role's runtime](../configuration/runtime.md)). Agents are started with `--strict-mcp-config`
(only orbit's server), `--allowedTools` naming the role's orbit tools (allowed at every access
level) and `--disallowedTools` naming orbit's others, `ENABLE_TOOL_SEARCH=false` (orbit's tools are
loaded up front), `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` (your Claude Code auto-memory stays out of agents' context), and without `CLAUDE_CODE_EFFORT_LEVEL`
(an agent's effort is orbit's `--effort`, from its task, session or role as `.orbit/config.toml`
and your `config.toml` set it, or the CLI's default; see [Effort](../configuration/effort.md)).

Claude Code reads every kind of attached file, text, PDFs and images (`Capabilities.attachments`),
so a planner on it reads what a message carries as it's stored (see
[Uploads](../planning/uploads.md)).

The agent's token reaches the CLI in `ORBIT_AGENT_TOKEN`, which the MCP config references (see
[How agents reach orbit](reaching-orbit.md)). An agent that starts without reaching orbit's MCP
server, which it says before any work, is started again after 5 seconds and then after 20
(`RECONNECT_WAITS`), as while orbit itself is just starting; only then does its turn fail with
`The agent couldn't reach orbit's MCP server`. Orbit's entry in `--mcp-config` carries `"timeout": 1800000`, and the
environment `MCP_TOOL_TIMEOUT=1800000`, both from one 30-minute `SILENT_CALL_TIMEOUT`, so a held call such
as `complete_task` waiting for verification or `run_check` on a long suite can last that long:
without the entry's timeout, Claude Code aborts an MCP call that sends nothing for five minutes,
whatever the variable says. Which of Claude Code's built-in tools an agent has,
and the mode it starts in, follow its workspace level and web access (see
[Workspace levels and web access](workspace-levels.md)). With the OTLP exporter, the CLI also sends
its own metrics, logs and beta traces to orbit's collector, with `CLAUDE_CODE_ENABLE_TELEMETRY`,
`CLAUDE_CODE_ENHANCED_TELEMETRY_BETA`, the `OTEL_*` exporter variables and `TRACEPARENT`, so its
spans nest under the agent's `orbit.agent.process`, but never the content opt-ins (see
[Agents' own telemetry](../telemetry/agent-telemetry.md)).

The launcher's `read_only_tools`, Claude Code's built-in tools that can't write files or start
processes, are `Read`, `Grep`, `Glob` and the todo tools `TodoWrite`, `TaskCreate`, `TaskGet`,
`TaskUpdate` and `TaskList`: a call to one between an agent's last `run_check` and its
`complete_task` leaves those checks to be reused (see
[Reused steps](../verification/steps.md#reused-steps)).

In a workspace `[habitats] pod_commands` lists, a `shell`-level agent, such as the coder, is
launched at `write`: `--permission-mode acceptEdits` under `--restricted`, `Bash`, `PowerShell`
and `Monitor` disallowed, and `mcp__orbit__run_command` allowed, with which it runs commands in
a Forge pod (see [What a role's agents may use](role-tools.md#running-commands-in-a-forge-pod)).
An unlisted workspace's launch is as it was, but for `mcp__orbit__run_command` among the
disallowed tools, as every orbit tool an agent isn't granted is.

Each turn's CLI runs in a container of its own (see
[How a turn runs in a container](../habitats/runs.md)) through the `ContainerSpawner`: its MCP URL
is the gateway's; at the workspace levels `read` and `write` (`RESTRICTED_LEVELS`) it passes
`--restricted` with an `--add-dir` naming the container's working directory and one for each
folder handed to the run beside it, the planner's uploads and a pair's contract
(`find_handed_folders`), as `--restricted` refuses to read anywhere else, and at `none` and
`shell` neither (see [Workspace levels](workspace-levels.md)); and its environment is
only the variables orbit sets for it, the token among them, and `HOME`, the container's home, none
of orbit's own (`agent_env`, through `build_agent_env`). Its home files are
the empty `.claude/settings.json` (`ClaudeCliRunner.build_home_files`).

A conversational role's later turns pass `--resume <session id>`, the session its last turn
reported, and so does `resume_agent`, carrying on the session a task's `run_agent` reported (it
raises `ResumeFailed` when there's none; see
[How a turn runs in a container](../habitats/runs.md#a-turn-killed-for-memory)). A turn Claude Code never starts, which it reports as an error result after no turns that
gives no reason, as when the conversation it was to resume is gone, counts as the CLI exiting
before the turn began, with its stderr as the reason (`No conversation found with session ID: …`);
a resuming one goes to a fresh conversation instead (see [The planner](../planning/planner.md)).
Claude Code's stderr is drained while a turn runs, keeping only its last 64 KiB, so a CLI that
writes megabytes of it never grows orbit's memory; a crash reports that tail, decoded and stripped,
or the CLI's exit status when it wrote none. A CLI its container's memory killed raises
`KilledForMemory` instead, never a failure to resume (see
[How a turn runs in a container](../habitats/runs.md#a-turn-killed-for-memory)).

Each assistant message's content blocks become events in their order: text that isn't empty an
`AssistantMessage`, a tool use a `ToolCallStarted`, and thinking whose text isn't blank a
`ReasoningMessage`, kept in the session log and sent to telemetry but not shown (see
[Conversations](../protocol/conversations.md)). Blank thinking, redacted thinking and other
blocks make none.

Each result message finishes the turn with what it cost, counted once. A result's `total_cost_usd`
and its `modelUsage`, whose tokens of each kind are summed over every model, subagents' included,
are running totals for the Claude session (`read_claude_total`); a result without `modelUsage` gives
its `usage` tokens instead. Its `TurnFinished` carries what the session spent since the last total
orbit saw, field by field and never below zero (`find_usage_since`), with the result's `num_turns`
and `duration_ms` as they are; so a run that emits two results counts the second's cost beyond the
first, and a resumed turn its cost beyond the turns before it. A fresh conversation and an agent's
run start from nothing; a resumed turn from the total its agent's last turn ended at. The total a
turn counts from is its baseline, one of three variants: `FreshTotal` (nothing spent yet),
`KnownTotal` (the session's last total) or `UnknownTotal` (a resumed session whose total orbit
never saw). The runner keeps each agent's session id and baseline as one record, a
`ClaudeSession`, replaced whole when a turn ends (`find_next_session`): the same session takes the
turn's new total, a session a turn moved to has only the total that turn reported, or an unknown
one, and a turn reporting no session leaves the record as it was. `set_conversation` to another
handle starts a record with an unknown baseline, and clearing
it drops the record (`choose_session`); the desk clears it in every runtime when an agent's run
ends (`AgentDesk.close`), so a closed planner or consultant chat leaves no record behind. Kiro's runner shares only the session bookkeeping
(`Conversations`). A resumed turn whose earlier total orbit doesn't know, as the first after a restart,
counts its result's own `usage` tokens and no cost, and the turns after it count from its total.
Only a started result carrying a total replaces the total the turn reports for its session
(`find_reported_total`), and each result counts from that total, or from the turn's starting
baseline until one is reported (`choose_turn_baseline`): a result saying
the CLI never started the turn, as a failed resume's does, and a result with no tokens or cost
keep it, so the next result counts from the total before them. These rules, and which total a turn
starts from (`choose_baseline`) and what record follows a turn, are Domain functions in `orbit.agent.domain.claude_usage`; the
runner only applies them.

A turn's CLI may end without a result: killed for memory, crashed, stopped by its role's time
limit, cancelled, or stopped after the 10-second exit grace once its task is done, before its
result came. So the runner keeps a running count as the stream goes, from each assistant message's
`message.usage`: its input, output, cache-write and cache-read tokens, each API message counted once
by its id, its latest usage kept, as the CLI prints each of an API message's content blocks as a
message of its own carrying that message's usage (`count_assistant_usage`). A turn that ends
without a result finishes with a `TurnFinished` carrying that count (`sum_running_count`), `error`
when the CLI failed and `cancelled` when it was stopped, before the failure is raised or the
cancellation goes on; with no count, it finishes none, as before. Before it, the runner tells the
launch's `note_incomplete_usage` of the turn, through `finish_uncounted` in
`orbit.agent.external.cli_turns`, which the Kiro runner shares, so its `orbit.agent.turn` span is
marked `orbit.turn.usage_incomplete` (see [Agent spans](../telemetry/agent-spans.md#orbitagentturn)). Its cost is `0`: orbit keeps no
model prices, and `Usage` has no unknown cost. A started result replaces the count with its own totals
and starts it afresh, so a turn stopped after its result reports nothing more. An unstarted one,
which brings no totals, keeps the count, so a CLI that fails after it still finishes with what its
messages reported (`find_next_running_count`, which the runner applies to each message). The count isn't a
total of the session's, so it leaves the session's baseline as it was: a run killed for memory
before any result is resumed from a fresh baseline, and the resumed CLI's result counts in full,
beside what the killed process's messages reported.

What Claude's outages look like is under [API outages](../tasks/api-outages.md), and its model
aliases under [Models and their aliases](../configuration/models.md).

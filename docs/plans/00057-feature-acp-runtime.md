---
type: plan
title: ACP runtime requirements
status: in-progress
date: 2026-11-28
---

# ACP runtime requirements

The decisions and plan for running Kiro's agents over the Agent Client Protocol (ACP), through a shared ACP client in orbit, on Kiro's V3 engine. The facts come from probes of kiro-cli 2.32.0.

## Goal

Orbit gets a general ACP runtime, and Kiro is the first agent on it. Each Kiro agent still behaves as orbit's Claude agents do: it gets its own config and token per run, reaches only orbit's MCP server, has its tools pre-trusted by its workspace level and web access, starts one process per turn, carries conversations on across turns, shows its cost in credits, and pauses the run on outages and usage limits instead of failing it.

## Shape

1. Claude stays on `claude_cli.py`, outside the ACP runtime. Over the ACP adapter (`@agentclientprotocol/claude-agent-acp`): a third-party npm dependency, and orbit's CLI controls would have to be re-proven through it. Over offering both: two Claude paths to maintain.
2. A shared ACP client in code, with one small adapter per agent; Kiro is the first. Over user-defined ACP agents in config: no pre-trust, so `tool_access = off` only. Over both: more surface.
3. One `kiro-cli acp` process per turn, resuming with `session/load`. Over a process per conversation: it needs a token that lives for the whole conversation and idle reaping, a larger refactor than the agent interface.
4. V3 engine only, passed explicitly as `--agent-engine v3`. Over V2: already legacy since Kiro 3.0. Over both: double the configs, permission ids and credit parsing.
5. The headless runner is replaced. `runtime = "kiro"` keeps its name, and `kiro-cli chat`, its stream parser and the V2 fixtures are removed. Over keeping it beside ACP: two paths to maintain.
6. The ACP client is hand-written JSON-RPC over stdio, with no new dependency. Over the `agent-client-protocol` SDK: pre-1.0, and its typed models may drop Kiro's extension notifications, which orbit needs.

## Behaviour

7. A permission request for a tool the agent wasn't given is rejected, and the turn carries on; the span records it. Over a Notice: noisy. Over cancelling the turn: one stray call ends a task.
8. The prompt waits until Kiro reports orbit's MCP server `connected`, for up to 30 s. On `failed` or a timeout, no prompt is sent and the turn crashes with `Kiro couldn't connect to orbit's MCP server at <url>`. No credits are spent and the run never pauses. Over prompting at once: it spends credits. Over pausing: an unreachable orbit server is orbit's fault, not Kiro's.
9. Cancelling a turn sends `session/cancel`, then stops the process if the turn hasn't ended within 5 s. Over killing at once: the session may lose the cancelled turn's tail.
10. Kiro CLI below 2.32.0 is refused at start-up: `Roles coder use the runtime kiro, which needs kiro-cli 2.32.0 or later; you have 2.20.1. Update the Kiro CLI, or set those roles' runtime to one you have.` If the version can't be parsed, orbit carries on. Over no check: a confusing failure at the first turn.
11. Errors: an ACP error with `retryErrorType: SERVER_ERROR` pauses the run as an outage. Otherwise the existing wording rules apply (limit, quota or credit means a usage limit, retried hourly), and anything else fails the task with Kiro's message. Over wording only: the probe's outage ("Kiro could not load the available models") would fail tasks. Over `CLIENT_ERROR` always failing: a usage limit labelled that way would fail tasks.

## Edge cases

12. When Kiro sends a request orbit doesn't handle (`fs/*`, `terminal/*`), orbit answers with a JSON-RPC "method not found" error. Orbit advertises neither capability.
13. A stdout line that isn't valid JSON is ignored.
14. A turn whose updates carry no credits summary counts zero credits.
15. Leftover `orbit-*.json` configs, V2-format ones included, are removed by the existing one-day sweep.
16. Once a turn's stop reason has arrived, orbit stops the process with SIGTERM without waiting for it to exit on its own, since Kiro takes 5.5 s and exits 1 when stdin closes. The turn's outcome stands.
17. When `kiro-cli` exits mid-turn with no response to `session/prompt`, that's a crash with its stderr, as today.
18. When `session/load` replays no history (the session is gone, so Kiro made an empty one under the same id), the turn raises `ResumeFailed` before prompting, so the conversation starts afresh. This also covers conversations saved with V2 session ids.
19. A model id Kiro doesn't know fails the task with Kiro's message (`The model 'x' is not available…`), as today.
20. When the session's model has `hasEffort: false` and the agent was given an effort, the same Notice appears as today, once per role per session: `kiro's model <m> ignores effort; <role> runs without it.`
21. `agent_thought_chunk` updates are still joined into messages. Updates Kiro marks as replayed (`_meta.kiro.replay: true`) are never turned into events.
22. Kiro 3.x is accepted; orbit still passes `--agent-engine v3`, so a later default can't change it unnoticed.

## Fixtures

23. A coder rewrites the capture script for ACP and runs it once in its own worktree, where `kiro-cli` is installed and logged in. Over the user running it: a manual step. Over fixtures hand-built from probe transcripts: orbit's real MCP host and token stay unproven against Kiro.

## Decided by the planner

24. Resuming is `session/load` with no mode, then `session/set_mode` to the turn's new config. Kiro ignores `modeId` on load, and `set_mode` is what moves MCP to the new token, so the per-run token rule stays as it is. New sessions pass `_meta.kiro.modeId` on `session/new`.
25. The model goes in the config's `model` field. The effort goes in `_meta.kiro.effortLevel` on `session/new`. The capture checks that a resumed turn picks up its new config's model.
26. V3 configs by workspace level. Orbit's granted tools are listed as `@orbit/<tool>`, with one `mcp` allow rule matching exactly `orbit/<tool>` for each.
    - `read`: adds the `read` selector and an `fs_read` allow rule.
    - `write`: adds `write` and `fs_write`.
    - `shell` without web: `@builtin` with a `builtin` allow rule, plus deny rules for `web_fetch` and `web_search`.
    - `shell` with web: `@builtin` and `builtin`, with no denies.
    - Web access at `none`, `read` and `write`: adds `web`, with `web_fetch` and `web_search` allow rules (Kiro treats them separately).
    - `includeMcpJson` stays false.
27. A permission reply picks the option whose `kind` is `reject_once`, then `reject_always`, else answers `cancelled`. This works whatever ids Kiro uses.
28. An ACP error's message becomes `<Kiro's message> (<errorType>, <retryErrorType>)` when Kiro gives those types, e.g. `Kiro could not load the available models. Please try again. (ModelRegistryUnavailableError, SERVER_ERROR)`. That way the launcher's `failure(message)` keeps its signature and the label survives being stored. `kiro_failure` treats `SERVER_ERROR` as an outage before the wording rules apply.
29. Credits are the sum of `promptTurnSummaries[].usage` in `credit` units, from `session_info_update` notifications of kind `turn_completion`. The duration is Kiro's if a summary gives one, otherwise the time from `session/prompt` to its response.
30. Fixtures live in `tests/fixtures/kiro/acp/<name>.jsonl`, each line `{"direction": "in" | "out", "message": {…}}`: `in` is what the client sent Kiro, `out` what Kiro sent. A generic stand-in, `tests/fake_acp.py`, replays a transcript and replaces `tests/fake_kiro.py`.

## How it will be built

1. Write this record.
2. Capture Kiro's ACP transcripts for the normal turns. A new `scripts/capture_kiro_acp_fixtures.py` saves `tests/fixtures/kiro/acp/{plain,orbit-tools,resume-first,resume-second}.jsonl`.
3. Capture Kiro's ACP transcripts for the failures: `permission-rejected`, `cancel`, `outage`, `bad-model`, `mcp-unreachable` and `unknown-session`.
4. Add the ACP stand-in: `tests/fake_acp.py`.
5. Add the ACP client's requests and notifications: `orbit.agent.external.acp_client` with `AcpConnection` (`request`, `notify`, `messages`), `AcpError` and `AcpClosed`.
6. Answer Kiro's requests to the client: permission rejections and "method not found".
7. Cancel ACP turns with a grace period: `AcpConnection.cancel`.
8. Translate Kiro's replies and tool calls: `orbit.agent.external.kiro_acp_updates.KiroAcpTranslation` (`feed`, `finish`).
9. Translate Kiro's errors and status: `KiroAcpTranslation.fail`, `mcp_state`, `replayed`, `note_session` and `ignores_effort`, plus `SERVER_ERROR` in `kiro_failure`.
10. Build V3 agent configs: `kiro_agents.kiro_acp_agent_config`.
11. Run a new Kiro session over ACP: `orbit.agent.external.kiro_acp_runner.KiroAcpRunner`, covering `run_agent` and a conversation's first turn.
12. Carry Kiro conversations on: `session/load` then `session/set_mode`, with `ResumeFailed` when nothing replays.
13. Cancel Kiro turns gracefully.
14. Switch `kiro` to ACP: `RUNTIMES` uses `KiroAcpRunner`, and the V2 runner, stream, configs, fixtures, capture script and `fake_kiro.py` are deleted. The Kiro concepts are updated.
15. Require kiro-cli 2.32.0: the version check at start-up. This record's status becomes done.

## Out of scope

- A long-lived ACP process per conversation (decision 3).
- Running Claude, or user-defined agents, through ACP (decisions 1 and 2).
- The V2 engine.

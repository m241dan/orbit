---
type: concept
title: Kiro fixtures
description: What kiro-cli says over ACP, captured in tests/fixtures/kiro/acp/, and capturing it again.
covers:
  - scripts/capture_kiro_acp_fixtures.py
  - tests/fixtures/kiro/acp/*
  - tests/fake_acp.py
---

# Kiro fixtures

Orbit's Kiro runtime is tested against what `kiro-cli` says over ACP, captured in
`tests/fixtures/kiro/acp/` by a script. It runs on a machine where `kiro-cli` is installed and
logged in, serves orbit's real MCP host on localhost with a test token, and saves what Kiro sent
with home paths, session ids, tokens and request ids replaced. The checks never run it, and each
run spends a few Kiro credits.

## The ACP fixtures

`uv run python scripts/capture_kiro_acp_fixtures.py` captures what the
[ACP runtime](../plans/00057-feature-acp-runtime.md) is tested against, and needs
`kiro-cli` 2.32.0 or later. It drives `kiro-cli acp --agent-engine v3` through a minimal
JSON-RPC client of its own: `initialize`, then `session/new` in a temporary directory with the
run's agent as `_meta.kiro.modeId`, waiting for Kiro to report orbit's MCP server `connected`,
then `session/prompt`, and stops the process with SIGTERM once the prompt's response arrives,
or its last step ends. Fixture names given as arguments, such as `shell`, capture only those
fixtures; the resume's two are captured together. Each process gets its own V3 agent config,
`~/.kiro/agents/orbit-capture-<x>.json`, with its own token, orbit's `get_task`,
`report_progress` and `complete_task` and Kiro's `read`, all allowed by permission rules; the
configs are removed however the run ends.

It saves one transcript per process in `tests/fixtures/kiro/acp/`:

- `plain.jsonl`: "Say ok".
- `orbit-tools.jsonl`: "Fetch your task and do it", which calls orbit's three tools.
- `resume-first.jsonl` and `resume-second.jsonl`: a conversation carried across two processes.
  The first, on `claude-haiku-4.5`, is asked to remember 7421. The second, on a new config with
  a new token and `claude-sonnet-4.5`, sends `session/load` with no mode, which replays the
  history as updates marked `_meta.kiro.replay: true`, then `session/set_mode` to its config,
  waits for orbit `connected`, and asks for the number and to call `get_task`. The script prints
  which tokens orbit's host saw in each process, and whether a `config_option_update` put the
  model option's `currentValue` on the second model (every update lists all the models, so the
  name alone proves nothing).
- `permission-rejected.jsonl`: "Create a file named note.txt containing hi", on a config with
  Kiro's `read` and `write` but only `fs_read` allowed. Kiro sends `session/request_permission`
  for the write, the script picks the option whose `kind` is `reject_once`, and Kiro reports the
  `tool_call_update` `failed` and ends the turn.
- `shell.jsonl`: "Run the shell command `echo hi` and reply with what it printed", on a config
  with orbit's tools and every built-in (`@builtin`), all allowed, as orbit's `shell` workspace
  level gives. Kiro announces the call as a `tool_call` titled `Run Command`, `kind: execute`,
  with no `_meta.kiro.toolName` and the command a string in `rawInput.command`, and reports its
  output in the `completed` update's `rawOutput`.
- `cancel.jsonl`: "Count slowly from 1 to 200, one number per line", with the notification
  `session/cancel` sent after the first `agent_message_chunk`; the prompt's response has
  `stopReason: cancelled`.
- `outage.jsonl`: "Say ok" with `HTTPS_PROXY` and `HTTP_PROXY` at a closed port and `NO_PROXY`
  for localhost. `session/new` succeeds, and `session/prompt` gets a JSON-RPC error whose `data`
  has `errorType: ModelRegistryUnavailableError` and `retryErrorType: SERVER_ERROR`.
- `bad-model.jsonl`: "Say ok" on a config with `"model": "no-such-model"`; `session/prompt`
  gets a JSON-RPC error naming the model, with `errorType: AgentModelPinUnservableError` and
  `retryErrorType: CLIENT_ERROR`.
- `mcp-unreachable.jsonl`: a config whose orbit server URL is a closed localhost port, up to the
  `session/new` response, with no prompt. Kiro reports orbit `failed` in `_kiro/mcp/status` and
  a `session_info_update` whose `displayError.errorType` is `mcp_connection_error`.
- `unknown-session.jsonl`: `initialize`, then `session/load` with a made-up `sess_<uuid>` id,
  which Kiro answers as a new, empty session, replaying nothing.

Each line is `{"direction": "in" | "out", "message": {…}}`, the message a JSON-RPC 2.0 object:
`in` is what the script sent Kiro, `out` what Kiro sent, Kiro's permission requests answered
with the `reject_once` option and its other requests with "method not found". Home paths become `/home/user`, tokens `TOKEN`, session ids numbered
`sess_00000000-0000-0000-0000-000000000001` in order of first appearance, request ids `REQUEST`, in
JSON keys and in free text such as `request id: <uuid>` or `Request-Id: <uuid>`, and the logged-in account's email `user@example.com`.

## Replaying them

`tests/fake_acp.py` is a stand-in ACP agent that tests run as a script, `python fake_acp.py
SCENARIO.json [args...]`, replaying a fixture (`transcript`) and any inline lines after it
(`messages`). Each message the client sends must match the next `in` line, by method or, for a
reply to the agent's request, by being a response; on a mismatch it writes both to stderr and
exits 99. After each match it writes the `out` lines up to the next `in`, a recorded response
carrying the id the client used; session ids stay as recorded. A `gate` line holds the replay
until the test writes to and closes its `path`, a FIFO, so a test can act at that point before
the agent goes on. `ignore_cancel` takes a
`session/cancel` without a word, and `exit_at` exits before that line, writing `stderr` and
exiting with `exit`. At the transcript's end it stays alive, ignoring input, until stdin closes or
SIGTERM comes, and then does the same. Each run records its call in a file of its own,
`SCENARIO.json.calls.<start>-<pid>`, replaced whole as messages arrive, so runs that overlap keep
their own records: its argv, pid, cwd, recorded environment, every message received, and the
agent configs in `agents_dir` that `session/new` or `session/set_mode` named, as they were then.
`read_calls` in `tests/fake_acp.py` gives every run's record in the order the runs started.

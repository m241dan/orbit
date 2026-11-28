---
type: concept
title: Kiro fixtures
description: What kiro-cli prints and says over ACP, captured in tests/fixtures/kiro/, and capturing it again.
covers:
  - scripts/capture_kiro_fixtures.py
  - scripts/capture_kiro_acp_fixtures.py
  - tests/fixtures/kiro/*
  - tests/fixtures/kiro/acp/*
---

# Kiro fixtures

Orbit's Kiro runtime is tested against what `kiro-cli` prints and says, captured in
`tests/fixtures/kiro/` by two scripts. Each runs on a machine where `kiro-cli` is installed and
logged in, serves orbit's real MCP host on localhost with a test token, and saves what Kiro sent
with home paths, session ids, tokens and request ids replaced. The checks never run either, and
each run spends a few Kiro credits.

## The headless runner's fixtures

`uv run python scripts/capture_kiro_fixtures.py` captures the fixtures the current runner, over
`kiro-cli chat`, is tested against: it runs `kiro-cli` on the V2 engine with a temporary
`~/.kiro/agents/orbit-capture.json` (orbit's tools and Kiro's built-in `read`) for a plain
reply, orbit's tools, Kiro's `read` tool, an outage and an unknown model, and saves each run's
stream-json output in `tests/fixtures/kiro/*.jsonl` and its exit code in `exit-codes.json`. It
stays until the runner switches to ACP.

## The ACP fixtures

`uv run python scripts/capture_kiro_acp_fixtures.py` captures what the
[ACP runtime](../plans/00057-feature-acp-runtime.md) will be tested against, and needs
`kiro-cli` 2.32.0 or later. It drives `kiro-cli acp --agent-engine v3` through a minimal
JSON-RPC client of its own: `initialize`, then `session/new` in a temporary directory with the
run's agent as `_meta.kiro.modeId`, waiting for Kiro to report orbit's MCP server `connected`,
then `session/prompt`, and stops the process with SIGTERM once the prompt's response arrives.
Each process gets its own V3 agent config, `~/.kiro/agents/orbit-capture-<x>.json`, with its own
token, orbit's `get_task`, `report_progress` and `complete_task` and Kiro's `read`, all allowed
by permission rules; the configs are removed however the run ends.

It saves one transcript per process in `tests/fixtures/kiro/acp/`:

- `plain.jsonl`: "Say ok".
- `orbit-tools.jsonl`: "Fetch your task and do it", which calls orbit's three tools.
- `resume-first.jsonl` and `resume-second.jsonl`: a conversation carried across two processes.
  The first, on `claude-haiku-4.5`, is asked to remember 7421. The second, on a new config with
  a new token and `claude-sonnet-4.5`, sends `session/load` with no mode, which replays the
  history as updates marked `_meta.kiro.replay: true`, then `session/set_mode` to its config,
  waits for orbit `connected`, and asks for the number and to call `get_task`. The script prints
  which tokens orbit's host saw in each process, and whether a `config_option_update` showed the
  second model.

Each line is `{"direction": "in" | "out", "message": {…}}`, the message a JSON-RPC 2.0 object:
`in` is what the script sent Kiro, `out` what Kiro sent, Kiro's own requests answered with
"method not found". Home paths become `/home/user`, tokens `TOKEN`, session ids numbered
`sess_00000000-0000-0000-0000-000000000001` in order of first appearance, request ids `REQUEST`
and the logged-in account's email `user@example.com`.

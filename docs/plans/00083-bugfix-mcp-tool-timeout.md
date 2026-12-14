---
type: plan
title: MCP tool timeout requirements
status: in-progress
date: 2026-12-14
---

# MCP tool timeout requirements

The requirements for fixing a timeout spike S2 found (`docs/plans/00079-spike-s2-mcp-through-gateway.md`), checked against the code.

## Goal

Orbit sets `MCP_TOOL_TIMEOUT=1800000` (30 minutes) for Claude Code, so a held Orbit call (`run_check` on a long suite, `consult` waiting for an answer) can last that long. Spike S2 found that Claude Code 2.1.304, the version Orbit pins, aborts any MCP call that sends nothing for 300 seconds whatever that variable says, unless the server's entry in `--mcp-config` sets `"timeout"` or the tool reports progress. That holds for agents on the host today.

## Definition of done

- Every Claude Code launch's `--mcp-config` entry for Orbit carries `"timeout": 1800000` beside `type`, `url` and `headers`, the same value as `MCP_TOOL_TIMEOUT`, from one constant.
- A test pins it.

## Decisions

1. Set the entry's `timeout` from the same constant as `MCP_TOOL_TIMEOUT`. Over sending progress from every held tool: one setting covers every call, held or not.
2. Kiro is unchanged: its agent config takes no per-server timeout Orbit knows of, and S2 couldn't test Kiro without a login.
3. The `[mcp.<name>]` servers Orbit proxies are reached through Orbit's own server, so they're covered by the same entry.

## How it will be built

1. Write this record.
2. Add the timeout to the `--mcp-config` entry, and mark this record done.

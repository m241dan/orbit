---
type: concept
title: Fetching the usage limits
description: The Session and Week usage limits orbit reports to frontends, where they're fetched from, and how often.
covers:
  - src/orbit/agent/domain/usage.py
  - src/orbit/agent/application/usage_monitor.py
  - src/orbit/agent/external/usage_api.py
---

# Fetching the usage limits

Orbit reports your Claude subscription's usage limits to every frontend, as `UsageChanged`:
**Session** (the 5-hour window) and **Week** (all models), each with the percent used and when it
resets. The web app shows them as meters in its `Usage` panel, green below 75%, amber from 75% and
red from 90%, once a report has come (see [The web app's panels](../web/panels.md#usage)).

Orbit fetches them from the same undocumented endpoint Claude Code's `/usage` uses, with your
Claude login's OAuth token from `~/.claude/.credentials.json` (Linux), sent only to
`api.anthropic.com`. It fetches at startup, every 5 minutes, and after an agent's turn ends (at most
once a minute). When it can't get them (no Claude login or an API-key login, an expired login, rate
limiting, network errors), it reports the last good numbers with why, which a frontend shows
dimmed under a status line
(`usage: rate limited, retrying …` or `usage unavailable: …`). The latest usage it fetched also
decides when a run stopped at the usage limit
starts again (see [Usage limits](../tasks/usage-limits.md)).

`--no-usage` turns it off, and orbit then never reads the token.

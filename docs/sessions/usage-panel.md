---
type: concept
title: The usage panel
description: The Session and Week usage limits the right column shows, where they're fetched from, and how often.
covers:
  - src/orbit/agent/domain/usage.py
  - src/orbit/agent/application/usage_monitor.py
  - src/orbit/agent/external/usage_api.py
  - src/orbit/tui/panels.py
  - src/orbit/tui/view/panels.py
---

# The usage panel

The Usage panel in the right column, between the verification panel and the agents pane, shows
**Session** (the 5-hour window) and **Week** (all models): for each, a header with the percent used
and when it resets, in local time (`3:40pm` for today, `Mon 9:00am` for another day), and a bar
that is green below 75%, yellow from 75% and red from 90%. It stays hidden until a usage report
arrives, and when there are no limits it says `no usage limits reported`. It's display only: it
can't be focused, and `h`/`j`/`k`/`l` skip it.

Orbit fetches them from the same undocumented endpoint Claude Code's `/usage` uses, with your
Claude login's OAuth token from `~/.claude/.credentials.json` (Linux), sent only to
`api.anthropic.com`. It fetches at startup, every 5 minutes, and after an agent's turn ends (at most
once a minute). When it can't get them (no Claude login or an API-key login, an expired login, rate
limiting, network errors), the panel dims the last good numbers and adds a status line saying why
(`usage: rate limited, retrying …` or `usage unavailable: …`). The panel itself is
display only, but the latest usage it fetched also decides when a run stopped at the usage limit
starts again (see **Usage limits** under [Tasks](../../README.md#tasks)).

`--no-usage` turns it off, and orbit then never reads the token.

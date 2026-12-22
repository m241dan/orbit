---
type: concept
title: Usage limits
description: How a run stops when an agent hits its runtime's usage limit, and when it starts again by itself.
covers:
  - src/orbit/agent/domain/usage_limits.py
  - src/orbit/agent/application/limit_pause.py
  - src/orbit/agent/application/work_turns.py
---

# Usage limits

When an agent's error says it hit its runtime's usage limit, as that runtime tells it (for Claude,
its session or weekly limit: `You've hit your session limit · resets 6pm (UTC)`, or `Claude AI
usage limit reached`, matched case-insensitively), the run stops there rather than failing every
task after it, and starts again by itself:

- when the error says the limit resets, if it says and that's still ahead;
- else, for a runtime that reports usage, a minute after the reset time the usage monitor last
  fetched for that runtime's limits used up (Claude's usage, for Claude's limit, never another
  runtime's; see [Fetching the usage limits](../sessions/usage-panel.md));
- or, without one (as with `--no-usage`, before the usage caught up, or on a runtime that reports
  none), after the retry its runtime declares, 15 minutes on Claude and an hour on Kiro, whose
  limits reset monthly, when a limit still reached stops it again at once.

The conversation says when (`Claude's usage limit is reached, so the run stopped. It starts again
by itself at Wed 21 Oct 18:01 UTC; ctrl+r starts it now and ctrl+s cancels that.`) and again as it
starts. The task that hit the limit runs again first, afresh, as any rerun does: what its agent
changed is put aside like any rerun's, and a fix carries on from the coder's tree, as fixes do. This
holds whether or not the agent had changed anything: an agent stopped by the limit after fetching
its task isn't taken to have finished, so its work is never verified or merged by that stop.

While the run waits, `ctrl+r` starts it at once; `ctrl+s` cancels the wait (`The run won't start
again by itself.`), and switching sessions or quitting drops it. A review's work doesn't start it
early, and a wait ending while the session's storage is halted starts nothing. Which runtime's
work the pause stops, and the line that shows it, are in [Pauses](pauses.md); what Kiro's limits
look like is under [Kiro's limits and errors](../runtimes/kiro-errors.md).

The [fix chains and usage limits plan](../plans/00016-bugfix-fix-chains-and-usage-limits.md)
records the requirements.

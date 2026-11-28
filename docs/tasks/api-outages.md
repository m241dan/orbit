---
type: concept
title: API outages
description: How a run stops when its runtime's API isn't answering, the backoff it starts again on, and what planner turns do meanwhile.
covers:
  - src/orbit/agent/domain/usage_limits.py
  - src/orbit/agent/application/limit_pause.py
  - src/orbit/agent/application/planner.py
---

# API outages

When an agent's error says Claude's API isn't answering (`API Error: 500`, `502`, `503`, `504` or
`529`, `overloaded_error`, `API Error (Connection error.)` or `Request timed out`, matched
case-insensitively; not a client error such as `400` or `401`), the run stops there in the same way
as at a [usage limit](usage-limits.md), and starts again by itself after a backoff: 2 minutes, then
5, 10, 20, and every 30 minutes from then on, with no limit, unless the error says when the API
answers again.

Each runtime has one backoff, which every lane shares: an outage in the work lane after one in a
review on the same runtime waits longer, and the other way round, while an outage on another
runtime counts on that runtime's own backoff, from 2 minutes. The backoff starts over as soon as an
agent on that runtime, in any lane, finishes its run without such an error, however its task ends,
or hits its usage limit, or a planner turn you prompted, or one carrying on, completes on it; an
agent on another runtime finishing doesn't.

The conversation says when (`Claude's API isn't answering (API Error: 529 Overloaded), so the run
stopped. It starts again by itself at Fri 23 Oct 14:20 UTC; ctrl+r starts it now and ctrl+s cancels
that.`) and again as it starts (`Starting the run again now Claude's API may be answering.`). The
task it stopped at runs first, and a fix carries on from the coder's tree, as at the usage limit;
`ctrl+r`, `ctrl+s`, switching sessions and quitting work on the wait as they do there.

Planner turns don't pause: a planner turn, or any conversational role's, ends in error saying so,
with its role and its role's runtime, in place of the API's own text (`Claude's API isn't
answering, so the planner couldn't reply; send your message again later.`), and nothing is sent
again by itself, except at the planner's `auto` depth, where a planner turn you prompted waits
on the runs' backoff and carries on (see [The auto depth](../planning/auto-depth.md)). A task in
any lane, a review's included, pauses its runtime (see
[Pauses](pauses.md)); what Kiro's outages look like is under
[Kiro's limits and errors](../runtimes/kiro-errors.md).

The [pause runs when Claude is down plan](../plans/00023-bugfix-pause-runs-when-claude-is-down.md)
records the requirements.
